import os, subprocess, pathlib, shlex

def run_pytest_in_docker(repo_root: str, selected_files: list[str]):
    if os.getenv("ENABLE_DOCKER_TESTS", "false").lower() != "true":
        return {"status":"disabled","message":"Docker test execution is disabled. Set ENABLE_DOCKER_TESTS=true to enable."}
    root = pathlib.Path(repo_root).resolve()
    safe = []
    for f in selected_files:
        p = pathlib.PurePosixPath(f)
        if p.is_absolute() or ".." in p.parts or not f.endswith(".py"):
            return {"status":"rejected","message":f"Invalid test path: {f}"}
        candidate = (root / str(p)).resolve()
        if root not in candidate.parents and candidate != root:
            return {"status":"rejected","message":"Test path escapes repository."}
        if not candidate.is_file():
            return {"status":"rejected","message":f"Test file not found: {f}"}
        safe.append(str(p))
    if not safe:
        return {"status":"rejected","message":"No valid test files selected."}
    image = os.getenv("DOCKER_IMAGE", "intentlock-test-runner:local")
    command = [
        "docker","run","--rm","--network=none","--read-only",
        "--memory=512m","--cpus=1","--pids-limit=128",
        "--cap-drop=ALL","--security-opt=no-new-privileges","--user=65534:65534",
        "--tmpfs","/tmp:rw,noexec,nosuid,size=128m",
        "-v",f"{root}:/workspace:ro","-w","/workspace",
        image,"python","-m","pytest","-q","-p","no:cacheprovider",*safe
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=90)
        return {"status":"passed" if result.returncode == 0 else "failed",
                "return_code":result.returncode,
                "stdout":result.stdout[-12000:],"stderr":result.stderr[-6000:]}
    except FileNotFoundError:
        return {"status":"unavailable","message":"Docker executable not found."}
    except subprocess.TimeoutExpired:
        return {"status":"timeout","message":"Test execution exceeded 90 seconds."}
