
import React, { useCallback, useEffect, useMemo, useState } from "react";
import { supabase, supabaseConfigured } from "./lib/supabase";
import {
  Activity, AlertCircle, ArrowRight, Check, CheckCircle2, ChevronDown, ChevronRight,
  CircleHelp, Code2, Download, FileArchive, FileCheck2, FileCode2, FileText, GitBranch,
  LayoutDashboard, Loader2, LogOut, Menu, Plus, RefreshCw, Search, Settings2,
  ShieldCheck, Sparkles, Terminal, UploadCloud, UserRound, X, Play, LockKeyhole,
  FolderKanban, ListChecks, BarChart3
} from "lucide-react";
import { api, download, getToken, setToken, setRefreshToken } from "./lib/api";
import ReactFlow, { Background, Controls, MiniMap } from "reactflow";
import "reactflow/dist/style.css";

const NAV = [
  { id:"dashboard", label:"Dashboard", icon:LayoutDashboard },
  { id:"projects", label:"Projects", icon:FolderKanban },
  { id:"requirements", label:"Requirements", icon:ListChecks },
  { id:"repository", label:"Repository", icon:FileArchive },
  { id:"traceability", label:"Traceability", icon:GitBranch },
  { id:"tests", label:"Test execution", icon:Terminal },
  { id:"reports", label:"Reports", icon:BarChart3 },
];
const STATUSES = ["satisfied","partial","missing","unverified"];
const statusLabel = s => (s || "unverified").replaceAll("_"," ");
const statusTone = s => ({satisfied:"success",partial:"warning",missing:"danger",unverified:"muted"})[s] || "muted";
const pct = n => `${Number(n || 0).toFixed(1)}%`;
const date = value => value ? new Date(value).toLocaleString() : "—";

function IconButton({children, onClick, title, disabled=false}) {
  return <button className="icon-button" title={title} onClick={onClick} disabled={disabled}>{children}</button>;
}
function Button({children, onClick, kind="primary", disabled=false, type="button", loading=false}) {
  return <button type={type} className={`btn ${kind}`} onClick={onClick} disabled={disabled || loading}>{loading && <Loader2 className="spin" size={15}/>}{children}</button>;
}
function Badge({value}) { return <span className={`badge ${statusTone(value)}`}>{statusLabel(value)}</span>; }
function Card({title,subtitle,action,children,className=""}) {
  return <section className={`card ${className}`}><div className="card-head"><div>{title && <h2>{title}</h2>}{subtitle && <p>{subtitle}</p>}</div>{action}</div>{children}</section>;
}
function Empty({icon:Icon=CircleHelp,title,description,action}) {
  return <div className="empty-state"><div className="empty-icon"><Icon size={22}/></div><b>{title}</b><p>{description}</p>{action}</div>;
}
function Metric({label,value,sub,icon:Icon,tone=""}) {
  return <div className="metric"><div className="metric-top"><span>{label}</span><span className={`metric-icon ${tone}`}><Icon size={17}/></span></div><strong>{value ?? "—"}</strong><small>{sub}</small></div>;
}
function Field({label,children,hint}) {
  return <label className="field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>;
}

function Brand() {
  return <div className="brand" aria-label="IntentLock">
    <img className="brand-logo brand-logo-light" src="/intentlock-logo.png" alt="IntentLock" />
    <img className="brand-logo brand-logo-dark" src="/intentlock-logo-dark.png" alt="" aria-hidden="true" />
    <span className="brand-caption">ENGINEERING ASSURANCE</span>
  </div>;
}

function GoogleMark() {
  return <svg aria-hidden="true" viewBox="0 0 48 48" width="18" height="18"><path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5Z"/><path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.76 7.18l7.73 6C44.42 37.95 46.98 31.85 46.98 24.55Z"/><path fill="#FBBC05" d="M10.53 28.59a14.4 14.4 0 0 1 0-9.18l-7.98-6.19a24 24 0 0 0 0 21.56l7.98-6.19Z"/><path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.91-5.8l-7.73-6c-2.14 1.44-4.88 2.3-8.18 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48Z"/></svg>;
}

function AuthScreen({onAuthenticated,onClose}) {
  const [mode,setMode] = useState("login");
  const [email,setEmail] = useState("");
  const [password,setPassword] = useState("");
  const [name,setName] = useState("");
  const [busy,setBusy] = useState(false);
  const [googleBusy,setGoogleBusy] = useState(false);
  const [error,setError] = useState("");

  async function submit(e) {
    e.preventDefault(); setError(""); setBusy(true);
    try {
      const data = await api(`/api/auth/${mode}`, { method:"POST", body:{email,password,...(mode==="register"?{name}: {})} });
      if (!data.token || !data.refresh_token) throw new Error("Supabase did not create a session. Turn off Confirm email in Supabase Authentication settings and try again.");
      setToken(data.token); setRefreshToken(data.refresh_token); onAuthenticated(data.user);
    } catch(err) { setError(err.message || "Authentication failed. Please try again."); }
    finally { setBusy(false); }
  }

  
async function continueWithGoogle() {
  setError("");

  if (!supabaseConfigured) {
    setError("Google sign-in is not configured. Check your Supabase environment variables.");
    return;
  }

  setGoogleBusy(true);

  try {
    const { error: oauthError } =
      await supabase.auth.signInWithOAuth({
        provider: "google",
        options: {
          redirectTo: `${window.location.origin}/dashboard`,
          queryParams: {
            prompt: "select_account",
          },
        },
      });

    if (oauthError) throw oauthError;
  } catch (err) {
    setError(err.message || "Could not start Google sign-in.");
    setGoogleBusy(false);
  }
}


  return <div className="auth-overlay" role="dialog" aria-modal="true" aria-labelledby="auth-title" onMouseDown={e=>{if(e.target===e.currentTarget)onClose?.();}}>
    <div className="auth-panel">
      <button className="auth-close" onClick={onClose} aria-label="Close sign in">×</button>
      <Brand/>
      <div className="auth-intro"><span className="eyebrow">YOUR ENGINEERING WORKSPACE</span><h2 id="auth-title">{mode==="login"?"Welcome back":"Create your account"}</h2><p>Sign in to review requirements, implementation evidence and verification results.</p></div>
      <button className="google-button" onClick={continueWithGoogle} disabled={googleBusy || busy}><GoogleMark/>{googleBusy?"Connecting to Google…":"Continue with Google"}</button>
      <div className="auth-divider"><span>or continue with email</span></div>
      <form onSubmit={submit} className="stack">
        {mode==="register" && <Field label="Name"><input value={name} onChange={e=>setName(e.target.value)} placeholder="Your name" maxLength={120} autoComplete="name" required/></Field>}
        <Field label="Email address"><input type="email" required autoComplete="email" value={email} onChange={e=>setEmail(e.target.value)} placeholder="you@example.com"/></Field>
        <Field label="Password" hint={mode==="register"?"Use at least 8 characters.":null}><input type="password" required minLength={mode==="register"?8:1} autoComplete={mode==="login"?"current-password":"new-password"} value={password} onChange={e=>setPassword(e.target.value)} placeholder="Enter your password"/></Field>
        {error && <div className="auth-error" role="alert">{error}</div>}
        <Button type="submit" loading={busy}>{mode==="login"?"Sign in":"Create account"}<ArrowRight size={15}/></Button>
      </form>
      <p className="auth-switch">{mode==="login"?"New to IntentLock?":"Already have an account?"} <button type="button" onClick={()=>{setMode(mode==="login"?"register":"login");setError("");}}>{mode==="login"?"Create an account":"Sign in"}</button></p>
      <p className="auth-privacy">Your workspaces remain private to your account.</p>
    </div>
  </div>;
}

function LandingScreen({onOpenAuth}) {
  useEffect(()=>{
    const nodes=[...document.querySelectorAll(".landing-page [data-reveal]")];
    if (!("IntersectionObserver" in window)) { nodes.forEach(n=>n.classList.add("is-visible")); return; }
    const observer=new IntersectionObserver(entries=>entries.forEach(entry=>entry.target.classList.toggle("is-visible",entry.isIntersecting)),{threshold:0.14});
    nodes.forEach(node=>observer.observe(node));
    return ()=>observer.disconnect();
  },[]);
  return <div className="landing-page">
    <header className="landing-nav"><a className="landing-brand" href="#top"><Brand/></a><nav><a href="#why">Why IntentLock</a><a href="#workflow">How it works</a></nav><button className="landing-nav-cta" onClick={onOpenAuth}>Sign in <ArrowRight size={15}/></button></header>
    <main id="top">
      <section className="landing-hero" data-reveal>
        <div className="landing-hero-copy"><span className="eyebrow">REQUIREMENT-LED SOFTWARE ASSURANCE</span><h1>Know what was built.<br/><em>Know what was proven.</em></h1><p>IntentLock connects the original requirement to implementation evidence and test results, so teams can verify software with clarity instead of guesswork.</p><div className="landing-actions"><button className="landing-primary" onClick={onOpenAuth}>Get started <ArrowRight size={16}/></button><a className="landing-secondary" href="#workflow">Explore the workflow <span>↓</span></a></div><div className="landing-note">A clearer path from intent to evidence.</div></div>
        <div className="landing-visual" aria-label="Illustration of requirement verification"><div className="visual-topline"><span>VERIFICATION RECORD</span><span>01 / 03</span></div><div className="visual-requirement"><small>REQUIREMENT</small><p>“Users can securely access their saved projects.”</p><span className="visual-tag">Original intent</span></div><div className="visual-connector"></div><div className="visual-evidence"><small>IMPLEMENTATION EVIDENCE</small><div className="evidence-line"><span className="evidence-dot"></span><span>Authentication route</span><b>Found</b></div><div className="evidence-line"><span className="evidence-dot"></span><span>Project ownership check</span><b>Found</b></div><div className="evidence-line pending"><span className="evidence-dot"></span><span>Access isolation test</span><b>Review</b></div></div><div className="visual-footer"><span>TRACEABLE BY DESIGN</span><span>INTENT → CODE → TESTS</span></div></div>
      </section>
      <section className="landing-statement" id="why" data-reveal><span className="eyebrow">THE PROBLEM WITH “IT WORKS”</span><h2>Working software is not the same as <em>verified software.</em></h2><p>Requirements get lost between conversations, code and testing. IntentLock keeps those pieces connected, making it easier to see what is satisfied, what is partial and what still needs attention.</p></section>
      <section className="landing-features" data-reveal><article><span className="feature-index">01</span><h3>Start with requirements</h3><p>Turn project expectations into structured, reviewable acceptance criteria.</p></article><article><span className="feature-index">02</span><h3>Connect code to intent</h3><p>Inspect repository structure and trace relevant implementation evidence back to each criterion.</p></article><article><span className="feature-index">03</span><h3>Verify with tests</h3><p>Review test execution and reports to understand what has evidence and what needs review.</p></article></section>
      <section className="landing-workflow" id="workflow" data-reveal><div><span className="eyebrow">A CONNECTED WORKFLOW</span><h2>From the brief to a verifiable result.</h2><p>One workspace for the decisions, implementation and checks that shape software quality.</p></div><div className="workflow-steps"><div><span>01</span><b>Define</b><small>Capture requirements and acceptance criteria.</small></div><div><span>02</span><b>Inspect</b><small>Connect a repository and identify implementation evidence.</small></div><div><span>03</span><b>Validate</b><small>Run available checks and review traceability reports.</small></div></div></section>
      <section className="landing-final" data-reveal><span className="eyebrow">INTENTLOCK</span><h2>Make confidence part of the process.</h2><p>Keep every requirement connected to the evidence that supports it.</p><button className="landing-primary" onClick={onOpenAuth}>Open your workspace <ArrowRight size={16}/></button></section>
    </main>
    <footer className="landing-footer"><Brand/><span>Requirement-led engineering assurance.</span><a href="#top">Back to top ↑</a></footer>
  </div>;
}
function App() {
  const [user,setUser] = useState(null);
  const [authReady,setAuthReady] = useState(false);
  const [authEnabled,setAuthEnabled] = useState(true);
  const [page,setPage] = useState(location.pathname.split("/")[1] || "dashboard");
  const [project,setProject] = useState(null);
  const [projects,setProjects] = useState([]);
  const [busy,setBusy] = useState(false);
  const [notice,setNotice] = useState(null);
  const [error,setError] = useState("");
  const [mobileNav,setMobileNav] = useState(false);
  const [meta,setMeta] = useState(null);
  const [authModal,setAuthModal] = useState(false);

  const navigate = useCallback((next) => {
    const safe = NAV.some(n=>n.id===next) ? next : "dashboard";
    history.pushState({}, "", `/${safe}`);
    setPage(safe); setMobileNav(false); setError("");
  },[]);
  useEffect(()=>{
    const pop=()=>setPage(location.pathname.split("/")[1] || "dashboard");
    addEventListener("popstate",pop); return ()=>removeEventListener("popstate",pop);
  },[]);
  const refreshProjects = useCallback(async (selectId) => {
    const list = await api("/api/projects");
    setProjects(list);
    const target = list.find(p=>p.id===selectId) || list.find(p=>p.id===project?.id) || list[0] || null;
    setProject(target);
    return list;
  },[project?.id]);
  useEffect(()=>{
    (async()=>{
      try {
        // Supabase completes the Google OAuth callback here. The API continues
        // to receive the same Supabase access token as email/password login.
        if (supabaseConfigured) {
          const {data:{session},error:sessionError}=await supabase.auth.getSession();
          if (sessionError) throw sessionError;
          if (session?.access_token) {
  setToken(session.access_token);
  setRefreshToken(session.refresh_token);
}
        }
        const m=await api("/api/meta"); setMeta(m); setAuthEnabled(!!m.features?.auth_enabled);
        if (m.features?.auth_enabled && getToken()) {
          try { const me=await api("/api/auth/me"); setUser(me); await refreshProjects(); }
          catch { setToken(null); if(supabaseConfigured) await supabase.auth.signOut({scope:"local"}).catch(()=>{}); }
        } else if (!m.features?.auth_enabled) { setUser({name:"Local workspace",email:"local@intentlock"}); await refreshProjects(); }
      } catch(err) { setError(`Cannot connect to API: ${err.message}. Start the backend and check VITE_API_URL.`); }
      finally { setAuthReady(true); }
    })();
  },[]);
  async function authenticated(nextUser) {
    setUser(nextUser); setPage("dashboard"); history.replaceState({}, "", "/dashboard"); await refreshProjects();
  }
  async function logout() {
    try { await api("/api/auth/logout",{method:"POST"}); } catch {}
    if (supabaseConfigured) await supabase.auth.signOut({scope:"local"}).catch(()=>{});
    setToken(null); setUser(null); setProject(null); setProjects([]); setPage("dashboard"); history.replaceState({}, "", "/");
  }
  async function createProject(name,description="") {
    const created=await api("/api/projects",{method:"POST",body:{name,description}});
    await refreshProjects(created.id); setNotice("Project created."); navigate("requirements");
  }
  async function withBusy(fn,success) {
    setBusy(true); setError(""); setNotice(null);
    try { const result=await fn(); if(success) setNotice(success); await refreshProjects(project?.id); return result; }
    catch(err) { setError(err.message); throw err; }
    finally { setBusy(false); }
  }

  if (!authReady) return <div className="loading-screen"><Loader2 className="spin" size={26}/> Connecting to IntentLock…</div>;
  if (authEnabled && !user) return <><LandingScreen onOpenAuth={()=>setAuthModal(true)}/>{authModal&&<AuthScreen onAuthenticated={authenticated} onClose={()=>setAuthModal(false)}/>}</>;
  if (error && !meta) return <div className="connection-error"><ShieldCheck size={30}/><h2>IntentLock API unavailable</h2><p>{error}</p><Button onClick={()=>location.reload()}>Retry connection</Button></div>;

  const Page = {
    dashboard: DashboardPage, projects: ProjectsPage, requirements: RequirementsPage,
    repository: RepositoryPage, traceability: TraceabilityPage, tests: TestsPage, reports: ReportsPage
  }[page] || DashboardPage;
  const props={project,projects,selectProject:async p=>{setProject(p);setNotice(`Switched to ${p.name}.`);},createProject,
    refreshProjects,withBusy,api,download,meta,setNotice,setError,navigate};
  return <div className="app-shell">
    <aside className={`sidebar ${mobileNav?"open":""}`}>
      <div className="sidebar-head"><Brand/><IconButton title="Close menu" onClick={()=>setMobileNav(false)}><X size={18}/></IconButton></div>
      <div className="workspace-switch"><span className="overline">ACTIVE PROJECT</span><select value={project?.id||""} onChange={e=>{const p=projects.find(x=>x.id===e.target.value);if(p)setProject(p);}}><option value="">Choose a project</option>{projects.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></div>
      <span className="nav-label">WORKSPACE</span>
      <nav>{NAV.map(item=><button key={item.id} className={`nav-item ${page===item.id?"active":""}`} onClick={()=>navigate(item.id)}><item.icon size={17}/>{item.label}{page===item.id&&<ChevronRight size={14} className="nav-arrow"/>}</button>)}</nav>
      <div className="sidebar-bottom"><div className="api-status"><span className="pulse-dot"/><span>API connected</span><span className="version">v{meta?.version||"1.0"}</span></div><div className="user-row"><div className="user-avatar"><UserRound size={16}/></div><div className="user-meta"><b>{user?.name||"Local workspace"}</b><small>{user?.email||"Local mode"}</small></div>{authEnabled&&<IconButton title="Sign out" onClick={logout}><LogOut size={16}/></IconButton>}</div></div>
    </aside>
    {mobileNav&&<button className="mobile-scrim" onClick={()=>setMobileNav(false)} aria-label="Close navigation"/>}
    <main className="main-area">
      <header className="topbar"><div className="topbar-left"><IconButton title="Open navigation" onClick={()=>setMobileNav(true)}><Menu size={19}/></IconButton><div className="breadcrumbs"><span>IntentLock</span><ChevronRight size={13}/><b>{NAV.find(n=>n.id===page)?.label||"Dashboard"}</b></div></div><div className="topbar-right"><span className="connection-pill"><span className="pulse-dot"/> Connected</span><span className="top-project">{project?.name||"No project selected"}</span></div></header>
      <div className="page-wrap">
        {(error||notice)&&<div className={`toast ${error?"error":"success"}`}><span>{error||notice}</span><button onClick={()=>{setError("");setNotice(null);}}><X size={15}/></button></div>}
        <Page {...props}/>
      </div>
    </main>
    {busy&&<div className="busy-indicator"><Loader2 className="spin" size={17}/> Working…</div>}
  </div>;
}

function PageHeader({eyebrow,title,description,action}) {
  return <div className="page-header"><div><span className="eyebrow">{eyebrow}</span><h1>{title}</h1><p>{description}</p></div>{action}</div>;
}
function NeedProject({navigate}) {
  return <Empty icon={FolderKanban} title="Select a project to continue" description="Create a project workspace before adding requirements or analyzing a repository." action={<Button onClick={()=>navigate("projects")}>Go to projects <ArrowRight size={15}/></Button>}/>;
}

function DashboardPage({project,projects,refreshProjects,navigate,api}) {
  const [data,setData]=useState(null); const [loading,setLoading]=useState(true);
  useEffect(()=>{let live=true;api("/api/dashboard").then(d=>{if(live)setData(d)}).catch(()=>{}).finally(()=>{if(live)setLoading(false)});return()=>{live=false}},[api,projects.length,project?.id]);
  const s=data||{};
  return <>
    <PageHeader eyebrow="ENGINEERING ASSURANCE" title="Verify what the agent actually built." description="A requirement-first view of implementation evidence, test coverage and verification confidence." action={<Button onClick={()=>navigate("projects")}><Plus size={16}/> New project</Button>}/>
    <div className="hero-strip"><div className="hero-symbol"><ShieldCheck size={30}/></div><div><b>From intent to evidence.</b><p>Compile requirements, inspect the repository, map code and tests, then review what is still missing.</p></div><div className="hero-meta"><span>SUPPORTED LANGUAGES</span><b>{(data?.project_list?.length ?? projects.length)} workspaces</b></div></div>
    <div className="metric-grid">
      <Metric label="Projects" value={s.projects??projects.length} sub="Your workspaces" icon={FolderKanban}/>
      <Metric label="Requirements" value={s.requirements??"—"} sub="Natural-language inputs" icon={FileText} tone="blue"/>
      <Metric label="Criteria" value={s.criteria??"—"} sub="Atomic acceptance checks" icon={ListChecks} tone="purple"/>
      <Metric label="Verified" value={pct(s.verification_coverage)} sub={`${s.satisfied??0} satisfied criteria`} icon={ShieldCheck} tone="green"/>
    </div>
    <div className="content-grid">
      <Card title="Verification status" subtitle="Latest criterion outcomes across your projects">
        <div className="status-breakdown">{STATUSES.map(st=><div className="status-line" key={st}><span className={`status-dot ${statusTone(st)}`}/><span>{statusLabel(st)}</span><b>{s[st]??0}</b></div>)}</div>
        <div className="coverage-bar"><span style={{width:`${Math.min(100,s.verification_coverage||0)}%`}}/></div>
        <div className="coverage-caption"><span>Verification coverage</span><b>{pct(s.verification_coverage)}</b></div>
      </Card>
      <Card title="Recent workspaces" subtitle="Pick up where you left off" action={<button className="text-button" onClick={()=>navigate("projects")}>View all <ArrowRight size={14}/></button>}>
        {projects.length?<div className="project-list">{projects.slice(0,5).map(p=><button key={p.id} className="project-row" onClick={()=>navigate("projects")}><span className="project-icon"><Code2 size={17}/></span><span className="project-row-main"><b>{p.name}</b><small>{p.criteria||0} criteria · updated {date(p.updated_at)}</small></span><ChevronRight size={16}/></button>)}</div>:<Empty icon={FolderKanban} title="No projects yet" description="Create your first project to start verifying requirements." action={<Button onClick={()=>navigate("projects")}>Create project</Button>}/>}
      </Card>
    </div>
    <Card title="Recent activity" subtitle="Latest verification and repository events">
      {s.recent_activity?.length?<div className="activity-list">{s.recent_activity.slice(0,8).map((a,i)=><div className="activity-row" key={a.id||i}><span className="activity-icon"><Activity size={15}/></span><div><b>{a.description||a.action||"Project activity"}</b><small>{a.project_name||"Workspace"} · {date(a.created_at)}</small></div></div>)}</div>:<Empty icon={Activity} title="Nothing to show yet" description={loading?"Loading activity…":"Your recent project activity will appear here."}/>}
    </Card>
  </>;
}

function ProjectsPage({projects,project,selectProject,createProject,refreshProjects,api,setNotice,navigate}) {
  const [name,setName]=useState(""); const [description,setDescription]=useState(""); const [busy,setBusy]=useState(false);
  async function submit(e){e.preventDefault();if(!name.trim())return;setBusy(true);try{await createProject(name.trim(),description.trim());setName("");setDescription("");}catch{}finally{setBusy(false)}}
  async function remove(p){if(!confirm(`Delete "${p.name}" and its associated data? This cannot be undone.`))return;try{await api(`/api/projects/${p.id}`,{method:"DELETE"});await refreshProjects(project?.id===p.id?null:project?.id);setNotice("Project deleted.");}catch(e){alert(e.message)}}
  return <>
    <PageHeader eyebrow="WORKSPACE MANAGEMENT" title="Projects" description="Create isolated workspaces for each feature request or coding-agent task."/>
    <div className="content-grid project-layout">
      <Card title="Create a project" subtitle="Start with a clear name and optional context">
        <form className="stack" onSubmit={submit}><Field label="Project name"><input required minLength={2} maxLength={200} value={name} onChange={e=>setName(e.target.value)} placeholder="e.g. Password reset verification"/></Field><Field label="Description"><textarea rows="3" maxLength={2000} value={description} onChange={e=>setDescription(e.target.value)} placeholder="What are you building?"/></Field><Button type="submit" loading={busy}><Plus size={16}/> Create workspace</Button></form>
      </Card>
      <Card title="Your workspaces" subtitle={`${projects.length} project${projects.length===1?"":"s"} available`}>
        {projects.length?<div className="project-list">{projects.map(p=><div className={`project-row project-row-card ${project?.id===p.id?"chosen":""}`} key={p.id}><span className="project-icon"><Code2 size={17}/></span><button className="project-row-main" onClick={()=>{selectProject(p);navigate("requirements")}}><b>{p.name}</b><small>{p.criteria||0} criteria · {p.repository?.file_count||0} repository files</small></button><div className="project-actions"><span className="tiny-pill good">{project?.id===p.id?"Active":"Workspace"}</span><IconButton title="Delete project" onClick={()=>remove(p)}><X size={15}/></IconButton></div></div>)}</div>:<Empty icon={FolderKanban} title="No projects created" description="Use the form to create your first IntentLock workspace."/>}
      </Card>
    </div>
  </>;
}

function RequirementsPage({project,api,withBusy,setNotice,navigate}) {
  const [description,setDescription]=useState(""); const [title,setTitle]=useState("Feature requirement");
  const [requirements,setRequirements]=useState([]); const [criteria,setCriteria]=useState([]); const [editing,setEditing]=useState({});
  const [useLlm,setUseLlm]=useState(false); const [busy,setBusy]=useState(false); const [ambiguities,setAmbiguities]=useState([]);
  const load=useCallback(async()=>{if(!project)return;const [r,c]=await Promise.all([api(`/api/projects/${project.id}/requirements`),api(`/api/projects/${project.id}/criteria`)]);setRequirements(r);setCriteria(c)},[project?.id,api]);
  useEffect(()=>{load().catch(()=>{})},[load]);
  if(!project)return <NeedProject navigate={navigate}/>;
  async function addAndCompile(e){e.preventDefault();setBusy(true);try{const req=await api(`/api/projects/${project.id}/requirements`,{method:"POST",body:{title,description}});const out=await api(`/api/projects/${project.id}/compile`,{method:"POST",body:{requirement_id:req.id,use_llm:useLlm}});setCriteria(out.criteria||[]);setRequirements(await api(`/api/projects/${project.id}/requirements`));setAmbiguities(out.ambiguities||[]);setDescription("");setNotice(`Compiled ${out.criteria?.length||0} acceptance criteria using ${out.compiler||out.mode||"local"} mode.`)}catch(err){alert(err.message)}finally{setBusy(false)}}
  async function save(c){try{const updated=await api(`/api/projects/${project.id}/criteria/${c.id}`,{method:"PATCH",body:{text:editing[c.id]??c.text,priority:c.priority,verification_method:c.verification_method}});setCriteria(old=>old.map(x=>x.id===c.id?updated:x));setEditing(old=>({...old,[c.id]:undefined}));}catch(e){alert(e.message)}}
  async function approveAll(){try{await api(`/api/projects/${project.id}/criteria/approve-all`,{method:"POST"});await load();setNotice("All acceptance criteria approved.")}catch(e){alert(e.message)}}
  async function approve(c){try{await api(`/api/projects/${project.id}/criteria/${c.id}/approve`,{method:"POST"});await load()}catch(e){alert(e.message)}}
  async function deleteCriterion(c){if(!confirm(`Delete ${c.code}?`))return;try{await api(`/api/projects/${project.id}/criteria/${c.id}`,{method:"DELETE"});await load()}catch(e){alert(e.message)}}
  return <>
    <PageHeader eyebrow="INTENT COMPILER" title="Requirements" description="Turn natural-language intent into small, reviewable and testable acceptance criteria."/>
    <div className="content-grid requirements-layout">
      <Card title="Describe the feature" subtitle="Be specific about behavior, constraints and expected outcomes">
        <form className="stack" onSubmit={addAndCompile}><Field label="Requirement title"><input value={title} onChange={e=>setTitle(e.target.value)} maxLength={200}/></Field><Field label="Natural-language requirement"><textarea required minLength={8} maxLength={10000} rows="7" value={description} onChange={e=>setDescription(e.target.value)} placeholder="Implement password reset with email verification, expiring tokens, one-time use and secure password hashing."/></Field><label className="check-row"><input type="checkbox" checked={useLlm} onChange={e=>setUseLlm(e.target.checked)}/> Use configured LLM compiler <span className="hint">Optional; local compiler is deterministic.</span></label><Button type="submit" loading={busy}><Sparkles size={16}/> Compile acceptance criteria</Button></form>
      </Card>
      <Card title="Compilation guide" subtitle="What makes a useful requirement?">
        <div className="guide-list"><div><CheckCircle2/><div><b>One behavior per criterion</b><p>Each item should be independently verifiable.</p></div></div><div><CheckCircle2/><div><b>Observable outcomes</b><p>Prefer concrete behavior over vague goals like “make it robust”.</p></div></div><div><CheckCircle2/><div><b>Preserve the intent</b><p>Review generated criteria and edit them before verification.</p></div></div></div>
        <div className="info-note"><CircleHelp size={16}/> LLM explanations are advisory. Verification status is determined by code and test evidence.</div>
      </Card>
    </div>
    {ambiguities.length>0&&<div className="alert warning"><AlertCircle size={16}/><div><b>Ambiguities to review</b><ul>{ambiguities.map((a,i)=><li key={i}>{typeof a==="string"?a:JSON.stringify(a)}</li>)}</ul></div></div>}
    <Card title="Acceptance criteria" subtitle={`${criteria.length} criteria · edit, approve and verify each one`} action={criteria.length>0&&<Button kind="secondary" onClick={approveAll}><Check size={15}/> Approve all</Button>}>
      {criteria.length?<div className="criteria-list">{criteria.map(c=><article className="criterion-card" key={c.id}><div className="criterion-top"><span className="criterion-code">{c.code}</span><Badge value={c.status}/><span className="priority">{c.priority} priority</span><span className="criterion-spacer"/>{c.approved?<span className="approved"><CheckCircle2 size={14}/> Approved</span>:<button className="text-button" onClick={()=>approve(c)}>Approve</button>}</div><textarea rows="2" value={editing[c.id]??c.text} onChange={e=>setEditing(old=>({...old,[c.id]:e.target.value}))}/><div className="criterion-bottom"><span>{c.verification_method?.replaceAll("_"," + ")} · {c.concepts?.join(", ")||"No concepts tagged"}</span><div>{editing[c.id]!==undefined&&<Button kind="secondary" onClick={()=>save(c)}>Save edit</Button>}<IconButton title="Delete criterion" onClick={()=>deleteCriterion(c)}><X size={15}/></IconButton></div></div>{c.notes&&<p className="muted-note">{c.notes}</p>}</article>)}</div>:<Empty icon={ListChecks} title="No criteria yet" description="Add a requirement and compile it to generate atomic acceptance criteria."/>}
    </Card>
  </>;
}

function RepositoryPage({project,api,setNotice,navigate}) {
  const [repo,setRepo]=useState(null); const [analysis,setAnalysis]=useState(null); const [symbols,setSymbols]=useState([]); const [file,setFile]=useState(null); const [busy,setBusy]=useState(false); const [tab,setTab]=useState("files");
  const load=useCallback(async()=>{if(!project)return;const r=await api(`/api/projects/${project.id}/repository`);setRepo(r);try{setAnalysis(await api(`/api/projects/${project.id}/analysis`));}catch{setAnalysis(null)}},[project?.id,api]);
  useEffect(()=>{load().catch(()=>{})},[load]);
  if(!project)return <NeedProject navigate={navigate}/>;
  async function upload(e){e.preventDefault();if(!file)return;setBusy(true);try{const form=new FormData();form.append("file",file);const result=await api(`/api/projects/${project.id}/repository`,{method:"POST",body:form});setNotice(`Uploaded ${result.file_count} files (version ${result.version_number}).`);setFile(null);await load()}catch(err){alert(err.message)}finally{setBusy(false)}}
  async function analyze(){setBusy(true);try{const result=await api(`/api/projects/${project.id}/analyze`,{method:"POST"});setAnalysis({run:result.run,files:result.files,symbols:{total:result.run.symbol_count,tests:result.run.test_count},languages:result.languages,warnings:result.warnings,errors:result.errors});setNotice(`Analysis complete: ${result.run.symbol_count} symbols and ${result.run.test_count} tests discovered.`); }catch(e){alert(e.message)}finally{setBusy(false)}}
  async function loadSymbols(){try{setSymbols(await api(`/api/projects/${project.id}/analysis/symbols?limit=250`))}catch(e){alert(e.message)}}
  const files=analysis?.files||[];
  return <>
    <PageHeader eyebrow="REPOSITORY INTELLIGENCE" title="Repository" description="Upload a ZIP snapshot, inspect the code inventory and discover executable tests."/>
    <Card title="Upload repository snapshot" subtitle="Upload a .zip archive. Unsafe paths, links and oversized archives are rejected.">
      <form className="upload-form" onSubmit={upload}><label className="dropzone"><UploadCloud size={25}/><b>{file?.name||"Choose a repository ZIP"}</b><span>ZIP archive · maximum size enforced by the backend</span><input type="file" accept=".zip,application/zip" onChange={e=>setFile(e.target.files?.[0]||null)}/></label><Button type="submit" disabled={!file} loading={busy}><UploadCloud size={16}/> Upload repository</Button></form>
      {repo?.uploaded&&<div className="repo-meta"><span className="status-dot success"/><div><b>{repo.name||repo.latest_version?.filename||"Repository uploaded"}</b><small>{repo.file_count||repo.latest_version?.file_count||0} files · {repo.languages?.join(", ")||repo.latest_version?.languages?.join(", ")||"Languages pending"} · latest version {repo.latest_version?.version_number||"—"}</small></div><Button kind="secondary" onClick={analyze} loading={busy}><Activity size={15}/> Analyze repository</Button></div>}
    </Card>
    {analysis&&<><div className="metric-grid three"><Metric label="Files analyzed" value={analysis.run?.file_count??files.length} sub="Repository inventory" icon={FileCode2}/><Metric label="Code symbols" value={analysis.run?.symbol_count??analysis.symbols?.total??0} sub="Functions, classes and routes" icon={Code2} tone="blue"/><Metric label="Discovered tests" value={analysis.run?.test_count??analysis.symbols?.tests??0} sub="Pytest node IDs" icon={FileCheck2} tone="green"/></div>
    <Card title="Analysis inventory" subtitle={`Languages: ${(analysis.languages||[]).join(", ")||"Unknown"}`} action={<div className="segmented"><button className={tab==="files"?"selected":""} onClick={()=>setTab("files")}>Files</button><button className={tab==="symbols"?"selected":""} onClick={()=>{setTab("symbols");loadSymbols()}}>Symbols</button></div>}>
      {tab==="files"?<div className="table-wrap"><table><thead><tr><th>Path</th><th>Language</th><th>Lines</th><th>Parser</th><th>Support</th></tr></thead><tbody>{files.map((f,i)=><tr key={f.path||i}><td className="mono">{f.path}</td><td>{f.language}</td><td>{f.lines}</td><td>{f.parser||"—"}</td><td><span className={`tiny-pill ${f.supported?"good":"warn"}`}>{f.supported?"Supported":"Limited"}</span></td></tr>)}</tbody></table>{!files.length&&<Empty icon={FileArchive} title="No file inventory" description="Run analysis after uploading a repository."/>}</div>:<div className="table-wrap"><table><thead><tr><th>Symbol</th><th>Kind</th><th>File</th><th>Lines</th></tr></thead><tbody>{symbols.map(s=><tr key={s.id}><td><b>{s.qualified_name||s.name}</b><small className="table-sub">{s.signature}</small></td><td>{s.kind}</td><td className="mono">{s.file_path}</td><td>{s.line_start}–{s.line_end}</td></tr>)}</tbody></table>{!symbols.length&&<Empty icon={Code2} title="No symbols found" description="Switch to Symbols to load the indexed code structures."/>}</div>}
      {(analysis.warnings?.length>0||analysis.errors?.length>0)&&<div className="analysis-messages">{[...(analysis.errors||[]).map(x=>`Error: ${x}`),...(analysis.warnings||[]).map(x=>`Warning: ${x}`)].map((x,i)=><p key={i}>{x}</p>)}</div>}
    </Card></>}
  </>;
}

function TraceabilityPage({project,api,setNotice,navigate}) {
  const [report,setReport]=useState(null); const [graph,setGraph]=useState(null); const [busy,setBusy]=useState(false); const [filter,setFilter]=useState("all");
  const load=useCallback(async()=>{if(!project)return;try{setReport(await api(`/api/projects/${project.id}/report`))}catch{setReport(null)}try{setGraph(await api(`/api/projects/${project.id}/graph`))}catch{setGraph(null)}},[project?.id,api]);
  useEffect(()=>{load()},[load]);
  if(!project)return <NeedProject navigate={navigate}/>;
  async function verify(){setBusy(true);try{const v=await api(`/api/projects/${project.id}/verify?use_llm=false`,{method:"POST"});setReport(v.report);setGraph(await api(`/api/projects/${project.id}/graph`));setNotice("Evidence-based verification completed.")}catch(e){alert(e.message)}finally{setBusy(false)}}
  const criteria=report?.criteria||[]; const visible=filter==="all"?criteria:criteria.filter(c=>c.status===filter);
  const nodes=graph?.nodes||[]; const edges=graph?.edges||[];
  const layerRows={};
  const flowNodes=nodes.map(n=>{const layer=Number(n.layer)||0;const row=layerRows[layer]||0;layerRows[layer]=row+1;return {id:n.id,type:"default",position:{x:layer*300,y:row*105+20},data:{kind:n.type,label:<div className={`flow-node ${n.type||"other"}`}><span>{n.type||"node"}</span><b>{n.label||n.name||n.id}</b><small>{n.data?.file_path||n.data?.description||n.data?.symbol_name||""}</small></div>}}});
  return <>
    <PageHeader eyebrow="EVIDENCE GRAPH" title="Traceability" description="Follow each acceptance criterion through code symbols, source files and mapped tests." action={<Button onClick={verify} loading={busy}><RefreshCw size={15}/> Run verification</Button>}/>
    {report?.summary&&<div className="metric-grid four"><Metric label="Satisfied" value={report.summary.satisfied} sub="Evidence supports behavior" icon={CheckCircle2} tone="green"/><Metric label="Partial" value={report.summary.partial} sub="Some evidence found" icon={Activity} tone="blue"/><Metric label="Missing" value={report.summary.missing} sub="Expected evidence absent" icon={AlertCircle} tone="red"/><Metric label="Unverified" value={report.summary.unverified} sub="Insufficient evidence" icon={CircleHelp}/></div>}
    <Card title="Traceability map" subtitle={`${nodes.length} graph nodes · ${edges.length} relationships`}>
      {nodes.length?<div className="graph-legend"><span className="graph-key requirement">Requirement</span><span className="graph-key criterion">Criterion</span><span className="graph-key symbol">Code symbol</span><span className="graph-key test">Test</span></div>:null}
      {nodes.length?<div className="graph-flow"><ReactFlow
        nodes={flowNodes}
        edges={edges.map(e=>({id:e.id,source:e.source,target:e.target,label:e.label||e.kind,animated:e.kind==="evidence",style:{stroke:"#5cc9aa",strokeWidth:1.5},labelStyle:{fill:"#91a7bd",fontSize:9}}))}
        fitView fitViewOptions={{padding:0.18}} nodesDraggable={false} nodesConnectable={false} elementsSelectable>
        <Background color="#26364a" gap={22}/><MiniMap nodeColor={n=>n.data?.kind==="criterion"?"#4bbf9c":n.data?.kind==="requirement"?"#718fd0":n.data?.kind==="test"?"#c99a52":"#8067b1"}/><Controls/>
      </ReactFlow></div>:<Empty icon={GitBranch} title="No traceability graph yet" description="Compile criteria, upload and analyze a repository, then run verification."/>}
      <p className="muted-note">The graph is a structural overview. The criterion evidence below provides the detailed explanation and source locations.</p>
    </Card>
    <Card title="Criterion evidence" subtitle="Evidence records and verification rationale" action={<select className="compact-select" value={filter} onChange={e=>setFilter(e.target.value)}><option value="all">All statuses</option>{STATUSES.map(s=><option key={s} value={s}>{statusLabel(s)}</option>)}</select>}>
      {visible.length?<div className="evidence-criteria">{visible.map(c=><article className="evidence-criterion" key={c.id}><div className="evidence-criterion-head"><div><span className="criterion-code">{c.code}</span><b>{c.text}</b></div><Badge value={c.status}/></div><p>{c.reason||c.explanation||"No rationale was recorded."}</p><div className="evidence-chips">{(c.evidence||[]).map((e,i)=><div className="evidence-chip" key={i}><Code2 size={14}/><span><b>{e.file_path||"AI explanation"}</b><small>{e.symbol_name||e.type} · lines {e.line_start}–{e.line_end}</small></span><em>{e.layer||e.evidence_type}</em></div>)}</div>{!(c.evidence||[]).length&&<small className="muted-note">No linked evidence. This is not proof that the behavior is absent.</small>}</article>)}</div>:<Empty icon={FileCheck2} title="No criteria match this filter" description="Try another status or compile a requirement first."/>}
    </Card>
  </>;
}

function TestsPage({project,api,setNotice,navigate}) {
  const [data,setData]=useState(null); const [selected,setSelected]=useState([]); const [execution,setExecution]=useState(null); const [busy,setBusy]=useState(false); const [history,setHistory]=useState([]);
  const load=useCallback(async()=>{if(!project)return;const [t,h]=await Promise.all([api(`/api/projects/${project.id}/tests`),api(`/api/projects/${project.id}/tests/executions`)]);setData(t);setHistory(h);},[project?.id,api]);
  useEffect(()=>{load().catch(()=>{})},[load]);
  if(!project)return <NeedProject navigate={navigate}/>;
  const tests=data?.tests||[];
  const executable=tests.filter(t=>t.language==="python");
  function toggle(id){setSelected(old=>old.includes(id)?old.filter(x=>x!==id):[...old,id])}
  async function run(){setBusy(true);try{const result=await api(`/api/projects/${project.id}/tests/run`,{method:"POST",body:{node_ids:selected}});setExecution(result.execution);setNotice(`Test execution finished: ${result.execution.status}.`);setSelected([]);await load()}catch(e){alert(e.message)}finally{setBusy(false)}}
  async function showExecution(id){try{setExecution(await api(`/api/projects/${project.id}/tests/executions/${id}`))}catch(e){alert(e.message)}}
  return <>
    <PageHeader eyebrow="CONTROLLED EXECUTION" title="Test execution" description="Discover pytest node IDs, select the tests that matter and run them in the isolated Docker runner."/>
    <div className="runner-banner"><div className="runner-icon"><Terminal size={20}/></div><div><b>Docker test runner</b><p>{data?.runner?.available?"Docker available":"Docker unavailable"} · {data?.runner?.available?"Docker available":"Docker unavailable"} · {data?.runner?.image||"Runner image not configured"}</p></div><span className={`tiny-pill ${data?.runner?.available&&data?.runner?.image_ready?"good":"warn"}`}>{data?.runner?.available&&data?.runner?.image_ready?"Ready":"Setup required"}</span></div>
    <Card title="Discovered tests" subtitle={`${data?.summary?.discovered??tests.length} discovered · ${executable.length} Python-executable`}>
      <div className="test-toolbar"><label className="check-row"><input type="checkbox" checked={selected.length>0&&selected.length===executable.length} onChange={e=>setSelected(e.target.checked?executable.map(t=>t.node_id):[])}/> Select all executable</label><Button onClick={run} disabled={!selected.length||!data?.runner?.available||!data?.runner?.image_ready} loading={busy}><Play size={15}/> Run selected ({selected.length})</Button></div>
      {tests.length?<div className="test-list">{tests.map(t=><label className={`test-row-card ${t.language!=="python"?"disabled":""}`} key={t.id}><input type="checkbox" disabled={t.language!=="python"} checked={selected.includes(t.node_id)} onChange={()=>toggle(t.node_id)}/><span className="test-main"><b>{t.name}</b><small className="mono">{t.node_id}</small><small>{t.criterion_links?.length?`${t.criterion_links.length} mapped criteria`:"No criterion mapping"} · {t.framework}</small></span><span className={`test-outcome ${t.last_outcome}`}>{statusLabel(t.last_outcome)}</span></label>)}</div>:<Empty icon={FileCheck2} title="No tests discovered" description="Upload and analyze a repository containing pytest tests first."/>}
      {(!data?.runner?.available||!data?.runner?.image_ready)&&<div className="info-note"><CircleHelp size={16}/> {data?.runner?.reason||"Enable Docker tests in backend/.env and build the dedicated runner image. See the README for setup."}</div>}
    </Card>
    {execution&&<Card title="Latest execution" subtitle={`Runner: ${execution.runner} · ${execution.duration_ms||0} ms`}><div className="metric-grid four">{Object.entries(execution.summary||{}).filter(([k,v])=>typeof v==="number").slice(0,4).map(([k,v])=><Metric key={k} label={k} value={v} sub="Test result count" icon={Activity}/>)}</div>{execution.error&&<div className="alert warning">{execution.error}</div>}<pre className="log-view">{execution.log||execution.results?.map(r=>`${r.outcome}: ${r.node_id}\n${r.message}`).join("\n\n")||"No execution output."}</pre></Card>}
    <Card title="Execution history" subtitle="Previous selected test runs">{history.length?<div className="table-wrap"><table><thead><tr><th>Started</th><th>Status</th><th>Runner</th><th>Duration</th><th>Tests selected</th><th></th></tr></thead><tbody>{history.map(h=><tr key={h.id}><td>{date(h.started_at)}</td><td><span className={`tiny-pill ${h.status==="completed"?"good":"warn"}`}>{h.status}</span></td><td>{h.runner}</td><td>{h.duration_ms} ms</td><td>{h.selected?.length||0}</td><td><button className="text-button" onClick={()=>showExecution(h.id)}>Details</button></td></tr>)}</tbody></table></div>:<p className="muted-note">No test executions recorded yet.</p>}</Card>
  </>;
}

function ReportsPage({project,api,download,navigate}) {
  const [report,setReport]=useState(null); const [history,setHistory]=useState([]); const [loading,setLoading]=useState(true);
  const load=useCallback(async()=>{if(!project)return;const [r,h]=await Promise.all([api(`/api/projects/${project.id}/report`),api(`/api/projects/${project.id}/reports`)]);setReport(r);setHistory(h)},[project?.id,api]);
  useEffect(()=>{setLoading(true);load().catch(()=>{}).finally(()=>setLoading(false))},[load]);
  if(!project)return <NeedProject navigate={navigate}/>;
  const s=report?.summary||{};
  return <>
    <PageHeader eyebrow="VERIFICATION OUTPUT" title="Reports" description="Review implementation, test and verification coverage, then export an evidence-backed report." action={<div className="button-row"><Button kind="secondary" disabled={!report} onClick={()=>download(`/api/projects/${project.id}/report/export.json`,`${project.name}-report.json`)}><Download size={15}/> JSON</Button><Button disabled={!report} onClick={()=>download(`/api/projects/${project.id}/report/export.pdf`,`${project.name}-report.pdf`)}><Download size={15}/> PDF</Button></div>}/>
    {report?<><div className="metric-grid three"><Metric label="Implementation coverage" value={pct(s.implementation_coverage)} sub="Criteria with implementation evidence" icon={Code2}/><Metric label="Test coverage" value={pct(s.test_coverage)} sub="Criteria linked to test evidence" icon={FileCheck2} tone="blue"/><Metric label="Verification coverage" value={pct(s.verification_coverage)} sub="Criteria marked satisfied" icon={ShieldCheck} tone="green"/></div>
      <Card title="Executive summary" subtitle={`Generated ${date(report.generated_at)}`}><p className="report-summary">{report.executive_summary||"Run verification to generate an executive summary."}</p><div className="status-pills">{STATUSES.map(st=><span key={st} className={`summary-pill ${statusTone(st)}`}>{s[st]??0} {statusLabel(st)}</span>)}</div></Card>
      <Card title="Criterion results" subtitle={`${s.total_criteria??report.criteria?.length??0} acceptance criteria`}>
        <div className="report-results">{(report.criteria||[]).map(c=><article className="report-result" key={c.id}><div className="report-result-top"><span className="criterion-code">{c.code}</span><b>{c.text}</b><Badge value={c.status}/></div><p>{c.reason||c.explanation}</p><div className="report-evidence">{(c.evidence||[]).map((e,i)=><span key={i}><Code2 size={13}/>{e.file_path||e.evidence_type} · {e.line_start}–{e.line_end}</span>)}</div></article>)}</div>
      </Card>
      <Card title="Recommendations" subtitle="Suggested next steps based on the verification results">{report.recommendations?.length?<ul className="recommendations">{report.recommendations.map((r,i)=><li key={i}><b>{r.title||r.priority||"Recommendation"}</b><p>{r.description||r.text||JSON.stringify(r)}</p></li>)}</ul>:<p className="muted-note">No recommendations recorded.</p>}{report.limitations?.length>0&&<><h3 className="subheading">Limitations</h3><ul className="plain-list">{report.limitations.map((l,i)=><li key={i}>{l}</li>)}</ul></>}</Card>
    </>:<Empty icon={FileText} title={loading?"Loading report…":"No report available yet"} description="Run repository analysis and verification to generate the first report."/>}
    <Card title="Report history" subtitle="Saved verification snapshots">{history.length?<div className="table-wrap"><table><thead><tr><th>Generated</th><th>Criteria</th><th>Satisfied</th><th>Partial</th><th>Missing</th></tr></thead><tbody>{history.map(h=><tr key={h.id}><td>{date(h.created_at)}</td><td>{h.summary?.total_criteria??0}</td><td>{h.summary?.satisfied??0}</td><td>{h.summary?.partial??0}</td><td>{h.summary?.missing??0}</td></tr>)}</tbody></table></div>:<p className="muted-note">No saved report snapshots yet.</p>}</Card>
  </>;
}

export default App;
