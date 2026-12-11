#!/usr/bin/env python3
"""Launcher for VM & Docker Manager.

  python run.py                 start agent + dashboard (waits until BOTH are healthy)
  python run.py agent           agent only
  python run.py dashboard       dashboard only (requires a healthy agent)
  python run.py stop            stop services started by this launcher
  python run.py show-key        print the local API key
  python run.py show-guest-token  print the token guest agents use
  python run.py docker-check    step-by-step Docker connectivity self-check
  python run.py check           environment self-check
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from agent.config import get_paths, load_secrets, load_settings  # noqa: E402
from agent.utils.platform import port_in_use  # noqa: E402

if sys.version_info < (3, 10):
    sys.exit("Python 3.10 or newer is required.")


def health(host: str, port: int, timeout: float = 1.5):
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/health", timeout=timeout) as r:
            d = json.loads(r.read().decode())
            return d if d.get("app") == "vm-docker-manager" else None
    except (urllib.error.URLError, OSError, ValueError):
        return None


def streamlit_ok(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/_stcore/health", timeout=1.5) as r:
            return r.read().decode().strip() == "ok"
    except (urllib.error.URLError, OSError):
        return False


CHILDREN: list = []  # every spawned service, tracked from the moment it exists so shutdown can never orphan one


def tail(path: Path, n: int = 15) -> str:
    try:
        return "\n".join(path.read_text(errors="replace").splitlines()[-n:])
    except OSError:
        return "(no log output)"


def write_pid(paths, name: str, pid: int) -> None:
    (paths.run_dir / f"{name}.pid").write_text(str(pid))


def kill_tree(proc: subprocess.Popen) -> None:
    import psutil
    try:
        parent = psutil.Process(proc.pid)
    except psutil.NoSuchProcess:
        return
    kids = parent.children(recursive=True)
    for p in [parent] + kids:
        try:
            p.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs([parent] + kids, timeout=8)
    for p in alive:
        try:
            p.kill()
        except psutil.Error:
            pass


def start_agent(paths, settings):
    existing = health(settings.host, settings.port)
    if existing:
        print(f"[agent] already running and healthy on {settings.host}:{settings.port} (v{existing['version']}) - reusing it.")
        return None
    if port_in_use(settings.host, settings.port):
        sys.exit(f"ERROR: port {settings.port} is in use by something that is not this agent.\n"
                 f"       Free it, or set VMDM_PORT to another port (e.g. VMDM_PORT=8766).")
    out = paths.logs / "agent.out"
    fh = open(out, "w")
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONUNBUFFERED="1")
    proc = subprocess.Popen([sys.executable, "-m", "agent.main"], cwd=str(ROOT), stdout=fh, stderr=subprocess.STDOUT, env=env)
    CHILDREN.append(proc)
    write_pid(paths, "agent", proc.pid)
    print(f"[agent] starting (pid {proc.pid}) ...", flush=True)
    deadline = time.time() + 40
    while time.time() < deadline:
        if proc.poll() is not None:
            sys.exit(f"ERROR: agent exited immediately (code {proc.returncode}). Last log lines:\n{tail(out)}")
        if health(settings.host, settings.port):
            print(f"[agent] healthy: http://{settings.host}:{settings.port}/health")
            return proc
        time.sleep(0.4)
    kill_tree(proc)
    sys.exit(f"ERROR: agent did not become healthy within 40s. Last log lines:\n{tail(out)}")


def start_dashboard(paths, settings, secrets):
    if not health(settings.host, settings.port):
        sys.exit("ERROR: the agent is not healthy - refusing to start a dashboard that would show errors. Run `python run.py agent` first.")
    if streamlit_ok(settings.dashboard_port):
        print(f"[dashboard] already running on port {settings.dashboard_port} - reusing it.")
        return None
    if port_in_use("127.0.0.1", settings.dashboard_port):
        sys.exit(f"ERROR: dashboard port {settings.dashboard_port} is in use by something else. Set VMDM_DASHBOARD_PORT.")
    out = paths.logs / "dashboard.out"
    env = dict(os.environ, PYTHONPATH=str(ROOT), VMDM_API_URL=f"http://{settings.host}:{settings.port}", VMDM_API_KEY=secrets.api_key,
               VMDM_HOME=str(paths.home), STREAMLIT_BROWSER_GATHER_USAGE_STATS="false")
    cmd = [sys.executable, "-m", "streamlit", "run", str(ROOT / "dashboard" / "app.py"), "--server.port", str(settings.dashboard_port),
           "--server.address", "127.0.0.1", "--server.headless", "true", "--browser.gatherUsageStats", "false"]
    proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=open(out, "w"), stderr=subprocess.STDOUT, env=env)
    CHILDREN.append(proc)
    write_pid(paths, "dashboard", proc.pid)
    print(f"[dashboard] starting (pid {proc.pid}) ...", flush=True)
    deadline = time.time() + 60
    while time.time() < deadline:
        if proc.poll() is not None:
            sys.exit(f"ERROR: dashboard exited (code {proc.returncode}). Last log lines:\n{tail(out)}")
        if streamlit_ok(settings.dashboard_port):
            print(f"[dashboard] ready: http://127.0.0.1:{settings.dashboard_port}")
            return proc
        time.sleep(0.5)
    kill_tree(proc)
    sys.exit(f"ERROR: dashboard did not start within 60s. Last log lines:\n{tail(out)}")


def cmd_stop() -> int:
    from scripts.stop_services import stop_all
    return stop_all()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", default="all", choices=["all", "agent", "dashboard", "stop", "show-key", "show-guest-token", "check", "docker-check"])
    ap.add_argument("--open", action="store_true", help="open the dashboard in your browser")
    a = ap.parse_args()
    paths = get_paths().ensure()
    if a.command == "stop":
        return cmd_stop()
    settings = load_settings(paths)
    secrets = load_secrets(paths)
    if secrets.generated:
        print(f"[setup] first run: generated a secure API key and guest token in {paths.secrets} (not stored in source code).")
        print("[setup] `python run.py show-key` prints the API key; the dashboard receives it automatically.")
    if a.command == "show-key":
        print(secrets.api_key)
        return 0
    if a.command == "docker-check":
        from agent.collectors.docker_diagnose import diagnose, format_report
        rep = diagnose(settings)
        print(format_report(rep))
        return 0 if rep["working"] else 1
    if a.command == "show-guest-token":
        print(secrets.guest_token)
        return 0
    if a.command == "check":
        import platform
        print(f"python {platform.python_version()} | host {settings.host}:{settings.port} | dashboard :{settings.dashboard_port}")
        for mod in ("fastapi", "uvicorn", "pydantic", "psutil", "docker", "streamlit", "requests"):
            try:
                __import__(mod); print(f"  ok      {mod}")
            except ImportError:
                print(f"  MISSING {mod}  -> pip install -r requirements.txt")
        return 0
    procs = []

    def _stop(*_):
        raise KeyboardInterrupt()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, _stop)  # installed BEFORE anything is started: a stop signal at any moment cleans up
    try:
        if a.command in ("all", "agent"):
            p = start_agent(paths, settings)
            procs.append(p) if p else None
        if a.command in ("all", "dashboard"):
            p = start_dashboard(paths, settings, secrets)
            procs.append(p) if p else None
            if a.open:
                webbrowser.open(f"http://127.0.0.1:{settings.dashboard_port}")
        if not procs:
            return 0
        print("\nRunning. Press Ctrl+C to stop everything cleanly.")
        while True:
            for p in procs:
                if p.poll() is not None:
                    print(f"A service exited unexpectedly (code {p.returncode}). Check logs/agent.out and logs/dashboard.out. Shutting down.")
                    return 1
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nShutting down ...")
        return 0
    finally:
        for p in list(CHILDREN):
            kill_tree(p)
        for n in ("agent", "dashboard"):
            (paths.run_dir / f"{n}.pid").unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
