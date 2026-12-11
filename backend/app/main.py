import os, re, uuid, zipfile, shutil, json, pathlib
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session, selectinload
from dotenv import load_dotenv
from .db import Base, engine, get_db
from .models import Project, Requirement, Criterion, Repository, Evidence, VerificationRun
from .schemas import ProjectCreate, RequirementCreate, TestRequest
from .services.compiler import compile_requirement
from .services.analyzer import analyze_repository
from .services.traceability import build_traceability, apply_test_results
from .services.runner import run_pytest_in_docker

load_dotenv()
UPLOAD_DIR = pathlib.Path(os.getenv("UPLOAD_DIR", "./uploads")).resolve()
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD = int(os.getenv("MAX_UPLOAD_MB", "30")) * 1024 * 1024

@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield

app = FastAPI(title="IntentLock API", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173","http://127.0.0.1:5173"],
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

def get_project(db, project_id):
    p = db.query(Project).filter(Project.id == project_id).first()
    if not p:
        raise HTTPException(404, "Project not found")
    return p

def project_report(db, project):
    reqs = db.query(Requirement).filter_by(project_id=project.id).all()
    criteria_out = []
    for req in reqs:
        for c in db.query(Criterion).filter_by(requirement_id=req.id).all():
            ev = db.query(Evidence).filter_by(criterion_id=c.id).all()
            criteria_out.append({"id":c.id,"code":c.code,"text":c.text,"priority":c.priority,
                "verification_method":c.verification_method,"status":c.status,
                "evidence":[{"file_path":e.file_path,"line_start":e.line_start,"line_end":e.line_end,
                             "type":e.evidence_type,"explanation":e.explanation,"confidence":e.confidence} for e in ev]})
    counts = {s:sum(1 for c in criteria_out if c["status"] == s) for s in ["satisfied","partial","missing","unverified"]}
    total = len(criteria_out)
    coverage = round((counts["satisfied"] + 0.5*counts["partial"]) / total * 100) if total else 0
    return {"project":{"id":project.id,"name":project.name},"summary":{"total":total,**counts,"coverage_score":coverage},
            "criteria":criteria_out}

@app.get("/health")
def health():
    return {"status":"ok","service":"IntentLock API"}

@app.post("/api/projects")
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)):
    p = Project(name=payload.name, description=payload.description)
    db.add(p); db.commit(); db.refresh(p)
    return {"id":p.id,"name":p.name,"description":p.description}

@app.get("/api/projects")
def list_projects(db: Session = Depends(get_db)):
    return [{"id":p.id,"name":p.name,"description":p.description,"created_at":p.created_at.isoformat()} for p in db.query(Project).order_by(Project.created_at.desc()).all()]

@app.post("/api/projects/{project_id}/requirements")
def save_requirement(project_id: str, payload: RequirementCreate, db: Session = Depends(get_db)):
    p = get_project(db, project_id)
    req = Requirement(project_id=p.id, description=payload.description)
    db.add(req); db.commit(); db.refresh(req)
    return {"id":req.id,"description":req.description}

@app.post("/api/projects/{project_id}/compile")
async def compile_project(project_id: str, db: Session = Depends(get_db)):
    p = get_project(db, project_id)
    req = db.query(Requirement).filter_by(project_id=p.id).order_by(Requirement.id.desc()).first()
    if not req:
        raise HTTPException(400, "Add a requirement before compiling.")
    items, source = await compile_requirement(req.description)
    # Replace previous criteria for this requirement.
    db.query(Criterion).filter_by(requirement_id=req.id).delete()
    criteria = []
    for item in items:
        c = Criterion(requirement_id=req.id, code=item["code"], text=item["text"],
                      priority=item.get("priority","medium"),
                      verification_method=item.get("verification_method","static_and_test"))
        db.add(c); criteria.append(c)
    db.commit()
    return {"compiler":source,"criteria":[{"id":c.id,"code":c.code,"text":c.text,"priority":c.priority,
                                           "verification_method":c.verification_method} for c in criteria]}

@app.post("/api/projects/{project_id}/repository")
async def upload_repository(project_id: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    p = get_project(db, project_id)
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(400, "Upload a .zip file.")
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, f"ZIP exceeds {MAX_UPLOAD//(1024*1024)} MB limit.")
    dest = UPLOAD_DIR / p.id
    if dest.exists(): shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    zip_path = dest / "upload.zip"
    zip_path.write_bytes(data)
    extract = dest / "repo"
    extract.mkdir()
    try:
        with zipfile.ZipFile(zip_path) as z:
            total = 0
            for info in z.infolist():
                member = pathlib.PurePosixPath(info.filename)
                if member.is_absolute() or ".." in member.parts or info.is_dir() and ".." in member.parts:
                    raise HTTPException(400, "Unsafe ZIP path detected.")
                total += info.file_size
                if total > 100 * 1024 * 1024:
                    raise HTTPException(413, "Expanded ZIP exceeds 100 MB.")
                target = (extract / str(member)).resolve()
                if extract.resolve() not in target.parents and target != extract.resolve():
                    raise HTTPException(400, "Unsafe ZIP path detected.")
            z.extractall(extract)
    except zipfile.BadZipFile:
        raise HTTPException(400, "Invalid ZIP archive.")
    zip_path.unlink(missing_ok=True)
    # If ZIP has a single top-level directory, use it as repository root.
    children = list(extract.iterdir())
    root = children[0] if len(children)==1 and children[0].is_dir() else extract
    existing = db.query(Repository).filter_by(project_id=p.id).first()
    if existing:
        existing.repo_name=file.filename
        existing.root_path=str(root)
    else:
        db.add(Repository(project_id=p.id, repo_name=file.filename, root_path=str(root)))
    db.commit()
    return {"message":"Repository uploaded","repo_name":file.filename}

@app.post("/api/projects/{project_id}/analyze")
def analyze(project_id: str, db: Session = Depends(get_db)):
    p = get_project(db, project_id)
    repo = db.query(Repository).filter_by(project_id=p.id).first()
    if not repo: raise HTTPException(400, "Upload a repository first.")
    result = analyze_repository(repo.root_path)
    return result

@app.post("/api/projects/{project_id}/verify")
def verify(project_id: str, db: Session = Depends(get_db)):
    p = get_project(db, project_id)
    repo = db.query(Repository).filter_by(project_id=p.id).first()
    if not repo: raise HTTPException(400, "Upload a repository first.")
    reqs = db.query(Requirement).filter_by(project_id=p.id).all()
    criteria = [c for r in reqs for c in db.query(Criterion).filter_by(requirement_id=r.id).all()]
    if not criteria: raise HTTPException(400, "Compile requirements first.")
    inventory = analyze_repository(repo.root_path)
    db.query(Evidence).filter(Evidence.criterion_id.in_([c.id for c in criteria])).delete(synchronize_session=False)
    results = build_traceability(criteria, inventory["symbols"], inventory["files"])
    for item in results:
        c = next(x for x in criteria if x.id == item["criterion_id"])
        c.status = item["status"]
        for ev in item["evidence"]:
            db.add(Evidence(criterion_id=c.id,file_path=ev["file_path"],line_start=ev["line_start"],
                line_end=ev["line_end"],evidence_type=ev["kind"],explanation=ev["explanation"],
                confidence=ev["confidence"]))
    summary = {"files":len(inventory["files"]),"symbols":len(inventory["symbols"]),"errors":inventory["errors"]}
    run = VerificationRun(project_id=p.id,summary_json=json.dumps(summary))
    db.add(run); db.commit()
    return {"analysis":summary,"report":project_report(db,p)}

@app.post("/api/projects/{project_id}/tests")
def run_tests(project_id: str, payload: TestRequest, db: Session = Depends(get_db)):
    p = get_project(db, project_id)
    repo = db.query(Repository).filter_by(project_id=p.id).first()
    if not repo: raise HTTPException(400, "Upload a repository first.")
    result = run_pytest_in_docker(repo.root_path, payload.files)
    return result

@app.get("/api/projects/{project_id}/report")
def get_report(project_id: str, db: Session = Depends(get_db)):
    return project_report(db, get_project(db, project_id))

@app.get("/api/projects/{project_id}/graph")
def get_graph(project_id: str, db: Session = Depends(get_db)):
    report = project_report(db, get_project(db, project_id))
    nodes, edges = [], []
    for c in report["criteria"]:
        nodes.append({"id":c["id"],"type":"criterion","label":c["code"]+" "+c["text"],"status":c["status"]})
        for i,e in enumerate(c["evidence"]):
            eid = c["id"] + "-e" + str(i)
            nodes.append({"id":eid,"type":"evidence","label":e["file_path"]+":"+str(e["line_start"])})
            edges.append({"source":c["id"],"target":eid})
    return {"nodes":nodes,"edges":edges}

@app.get("/api/projects/{project_id}/repository")
def repository_info(project_id: str, db: Session = Depends(get_db)):
    p = get_project(db, project_id)
    repo = db.query(Repository).filter_by(project_id=p.id).first()
    return {"uploaded":bool(repo),"repo_name":repo.repo_name if repo else None}
