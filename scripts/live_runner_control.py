from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False

    if os.name == "nt":
        proc = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}"],
            capture_output=True,
            text=True,
            check=False,
        )
        return str(pid) in ((proc.stdout or "") + (proc.stderr or ""))

    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _start(args: argparse.Namespace) -> int:
    pid_file = Path(args.pid_file)
    current = _read_json(pid_file)
    current_pid = int(current.get("pid", 0) or 0)
    if current_pid and _is_pid_running(current_pid):
        print(json.dumps({"status": "already_running", "pid": current_pid}))
        return 0

    cmd = [
        sys.executable,
        "-m",
        "pg_ai_agent.live_runner",
        "--config",
        args.config,
        "--workload-log",
        args.workload_log,
        "--report-dir",
        args.report_dir,
        "--analysis-every",
        str(args.analysis_every),
        "--requests-per-cycle",
        str(args.requests_per_cycle),
        "--sleep-sec",
        str(args.sleep_sec),
        "--inject-deadlock-every",
        str(args.inject_deadlock_every),
    ]

    if args.profile:
        cmd.extend(["--profile", args.profile])

    if args.cycles > 0:
        cmd.extend(["--cycles", str(args.cycles)])
    else:
        cmd.extend(["--cycles", "0"])

    if args.inject_errors:
        cmd.append("--inject-errors")
    if args.apply_safe_actions:
        cmd.append("--apply-safe-actions")
    if args.no_dry_run:
        cmd.append("--no-dry-run")

    env = os.environ.copy()
    env["PYTHONPATH"] = "src"
    if args.dsn:
        env["PG_DSN"] = args.dsn

    log_path = Path(args.service_log)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    if os.name == "nt":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        creationflags = 0

    with log_path.open("a", encoding="utf-8") as sink:
        sink.write(f"\n[{_now()}] starting live runner\n")
        sink.write("command: " + " ".join(cmd) + "\n")
        proc = subprocess.Popen(
            cmd,
            stdout=sink,
            stderr=sink,
            cwd=str(Path(__file__).resolve().parent.parent),
            env=env,
            creationflags=creationflags,
        )

    payload = {
        "pid": proc.pid,
        "status": "running",
        "started_at": _now(),
        "config": args.config,
        "profile": args.profile,
        "workload_log": args.workload_log,
        "report_dir": args.report_dir,
        "service_log": args.service_log,
    }
    _write_json(pid_file, payload)
    print(json.dumps(payload))
    return 0


def _stop(args: argparse.Namespace) -> int:
    pid_file = Path(args.pid_file)
    current = _read_json(pid_file)
    pid = int(current.get("pid", 0) or 0)
    if not pid:
        print(json.dumps({"status": "not_running", "reason": "pid_file_missing_or_empty"}))
        return 0

    if _is_pid_running(pid):
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, text=True, check=False)
        else:
            os.kill(pid, signal.SIGTERM)

    stopped = {
        "pid": pid,
        "status": "stopped",
        "stopped_at": _now(),
    }
    _write_json(pid_file, stopped)
    print(json.dumps(stopped))
    return 0


def _status(args: argparse.Namespace) -> int:
    pid_file = Path(args.pid_file)
    current = _read_json(pid_file)
    pid = int(current.get("pid", 0) or 0)
    alive = _is_pid_running(pid) if pid else False

    out = {
        "pid": pid,
        "alive": alive,
        "pid_file": str(pid_file),
        "state": "running" if alive else "stopped",
        "meta": current,
    }
    print(json.dumps(out))
    return 0


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Start/stop/status manager for pg_ai_agent.live_runner")
    p.add_argument("command", choices=["start", "stop", "status"])
    p.add_argument("--pid-file", default="reports/live/runner_pid.json")
    p.add_argument("--service-log", default="reports/live/runner_service.log")
    p.add_argument("--config", default="agent_config.yaml")
    p.add_argument("--profile", default="")
    p.add_argument("--dsn", default="")
    p.add_argument("--cycles", type=int, default=0)
    p.add_argument("--analysis-every", type=int, default=5)
    p.add_argument("--requests-per-cycle", type=int, default=6)
    p.add_argument("--sleep-sec", type=float, default=1.0)
    p.add_argument("--inject-errors", action="store_true")
    p.add_argument("--inject-deadlock-every", type=int, default=5)
    p.add_argument("--apply-safe-actions", action="store_true")
    p.add_argument("--no-dry-run", action="store_true")
    p.add_argument("--workload-log", default="reports/live/live_workload.log")
    p.add_argument("--report-dir", default="reports/live")
    return p


def main() -> None:
    args = _parser().parse_args()
    if args.command == "start":
        raise SystemExit(_start(args))
    if args.command == "stop":
        raise SystemExit(_stop(args))
    raise SystemExit(_status(args))


if __name__ == "__main__":
    main()
