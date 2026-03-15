from __future__ import annotations

import json
import importlib
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml


def _read_json(path: str) -> dict:
    file = Path(path)
    if not file.exists():
        return {}
    try:
        return json.loads(file.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _tail(path: str, lines: int = 40) -> str:
    file = Path(path)
    if not file.exists():
        return ""
    content = file.read_text(encoding="utf-8", errors="ignore").splitlines()
    return "\n".join(content[-lines:])


def _run_command(cmd: list[str]) -> tuple[int, str]:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    return proc.returncode, out.strip()


def _run_command_with_env(cmd: list[str], env_patch: dict[str, str]) -> tuple[int, str]:
    env = os.environ.copy()
    env.update({k: v for k, v in env_patch.items() if v})
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    return proc.returncode, out.strip()


def _list_files(pattern: str) -> list[Path]:
    return sorted(Path(".").glob(pattern), key=lambda p: p.stat().st_mtime)


def _load_yaml(path: str) -> dict:
    file = Path(path)
    if not file.exists():
        return {}
    try:
        data = yaml.safe_load(file.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _save_dsn_to_config(config_path: str, dsn: str) -> tuple[bool, str]:
    try:
        file = Path(config_path)
        data = _load_yaml(config_path)
        db = data.get("database") if isinstance(data.get("database"), dict) else {}
        db["dsn"] = dsn
        db["enabled"] = True
        db.setdefault("dsn_env", "PG_DSN")
        data["database"] = db
        file.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return True, f"DSN saved to {config_path}"
    except Exception as exc:
        return False, f"Could not save DSN: {exc}"


def _parse_workload_log(path: str, max_rows: int = 120) -> tuple[dict, list[dict], list[str]]:
    file = Path(path)
    if not file.exists():
        return {"lines": 0, "statements": 0, "errors": 0, "deadlock_mentions": 0}, [], []

    lines = file.read_text(encoding="utf-8", errors="ignore").splitlines()
    statement_rows: list[dict] = []
    errors: list[str] = []
    deadlock_mentions = 0

    stmt_re = re.compile(r"^(.+?) UTC \[(\d+)\] LOG:\s+duration:\s+([0-9.]+) ms\s+statement:\s+(.+)$")
    for line in lines:
        if "deadlock" in line.lower():
            deadlock_mentions += 1
        m = stmt_re.match(line)
        if m:
            statement_rows.append(
                {
                    "timestamp": m.group(1),
                    "pid": m.group(2),
                    "duration_ms": float(m.group(3)),
                    "sql": m.group(4),
                }
            )
        elif " ERROR: " in line:
            errors.append(line)

    stats = {
        "lines": len(lines),
        "statements": len(statement_rows),
        "errors": len(errors),
        "deadlock_mentions": deadlock_mentions,
    }
    return stats, statement_rows[-max_rows:], errors[-max_rows:]


def _pick_latest_analysis_json() -> str:
    cycle_files = _list_files("reports/live/analysis_cycle_*.json")
    if cycle_files:
        return str(cycle_files[-1])
    return "reports/analysis.json"


def _safe_json_parse(text: str) -> dict:
    try:
        return json.loads(text)
    except Exception:
        return {}


def main() -> None:
    try:
        st = importlib.import_module("streamlit")
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "Streamlit is not installed. Install UI extras: pip install -e .[ui]"
        ) from exc

    st.set_page_config(page_title="PG AI Agent Dashboard", layout="wide")
    st.title("PostgreSQL AI Agent Dashboard")

    default_config = "agent_config.yaml"
    cfg_data = _load_yaml(default_config)
    db_cfg = cfg_data.get("database") if isinstance(cfg_data.get("database"), dict) else {}
    env_dsn = os.getenv("PG_DSN", "")
    cfg_dsn = str(db_cfg.get("dsn", "") or "")
    effective_dsn = env_dsn or cfg_dsn

    if "ui_dsn" not in st.session_state:
        st.session_state["ui_dsn"] = effective_dsn

    st.sidebar.header("Runtime")
    config_path = st.sidebar.text_input("Config file", value=default_config)
    profile = st.sidebar.selectbox("Profile", options=["", "dev", "stage", "prod"], index=0)
    dsn_input = st.sidebar.text_input("PostgreSQL DSN", value=st.session_state.get("ui_dsn", ""), type="password")
    show_dsn = st.sidebar.checkbox("Show DSN", value=False)
    if show_dsn and dsn_input:
        st.sidebar.code(dsn_input)

    st.session_state["ui_dsn"] = dsn_input

    col_set, col_save = st.sidebar.columns(2)
    with col_set:
        if st.button("Use DSN in panel"):
            if dsn_input.strip():
                os.environ["PG_DSN"] = dsn_input.strip()
                st.success("PG_DSN set for panel commands")
            else:
                st.warning("DSN is empty")
    with col_save:
        if st.button("Embed DSN in config"):
            ok, msg = _save_dsn_to_config(config_path, dsn_input.strip())
            if ok:
                st.success(msg)
            else:
                st.error(msg)

    st.sidebar.caption("Command runner uses active interpreter and PYTHONPATH=src")

    run_env = {
        "PYTHONPATH": "src",
        "PG_DSN": st.session_state.get("ui_dsn", "").strip(),
    }

    tab_control, tab_reports, tab_logs, tab_approvals = st.tabs([
        "Control Panel",
        "Reports",
        "Logs & Requests",
        "Approvals & Audit",
    ])

    with tab_control:
        st.subheader("Quick Actions")
        c1, c2, c3 = st.columns(3)

        with c1:
            if st.button("Run Deep Eval", width="stretch"):
                rc, out = _run_command_with_env([sys.executable, "scripts/run_deep_eval.py"], run_env)
                st.code(out)
                if rc == 0:
                    st.success("Deep eval finished")
                else:
                    st.error("Deep eval failed")

        with c2:
            if st.button("Run Single Analysis", width="stretch"):
                cmd = [
                    sys.executable,
                    "-m",
                    "pg_ai_agent.cli",
                    "--log-file",
                    "reports/live/live_workload.log",
                    "--config",
                    config_path,
                    "--output",
                    "reports/analysis.md",
                    "--json-output",
                    "reports/analysis.json",
                ]
                if profile:
                    cmd.extend(["--profile", profile])
                rc, out = _run_command_with_env(cmd, run_env)
                st.code(out)
                if rc == 0:
                    st.success("Single analysis finished")
                else:
                    st.error("Single analysis failed")

        with c3:
            if st.button("Run Live Runner (5 cycles)", width="stretch"):
                cmd = [
                    sys.executable,
                    "-m",
                    "pg_ai_agent.live_runner",
                    "--config",
                    config_path,
                    "--cycles",
                    "5",
                    "--analysis-every",
                    "5",
                    "--requests-per-cycle",
                    "6",
                    "--sleep-sec",
                    "1",
                    "--inject-errors",
                    "--inject-deadlock-every",
                    "5",
                ]
                if profile:
                    cmd.extend(["--profile", profile])
                rc, out = _run_command_with_env(cmd, run_env)
                st.code(out)
                if rc == 0:
                    st.success("Live runner finished")
                else:
                    st.error("Live runner failed")

        hb = _read_json("reports/live/heartbeat.json")
        st.divider()
        st.subheader("Background Live Runner")

        bg1, bg2, bg3, bg4 = st.columns(4)
        with bg1:
            run_forever = st.checkbox("Run forever", value=True)
        with bg2:
            bg_analysis_every = st.number_input("Analysis every", min_value=1, max_value=1000, value=5, step=1)
        with bg3:
            bg_requests = st.number_input("Req/Cycle", min_value=1, max_value=1000, value=6, step=1)
        with bg4:
            bg_sleep = st.number_input("Sleep sec", min_value=0.0, max_value=120.0, value=1.0, step=0.5)

        b1, b2, b3 = st.columns(3)
        with b1:
            if st.button("Start Background Runner", width="stretch"):
                cmd = [
                    sys.executable,
                    "scripts/live_runner_control.py",
                    "start",
                    "--config",
                    config_path,
                    "--analysis-every",
                    str(int(bg_analysis_every)),
                    "--requests-per-cycle",
                    str(int(bg_requests)),
                    "--sleep-sec",
                    str(float(bg_sleep)),
                    "--inject-deadlock-every",
                    "5",
                ]
                if not run_forever:
                    cmd.extend(["--cycles", "30"])
                if profile:
                    cmd.extend(["--profile", profile])
                if run_env.get("PG_DSN"):
                    cmd.extend(["--dsn", run_env["PG_DSN"]])
                rc, out = _run_command_with_env(cmd, run_env)
                payload = _safe_json_parse(out)
                st.code(out)
                if rc == 0:
                    st.success(f"Runner start command sent (pid: {payload.get('pid', 'unknown')})")
                else:
                    st.error("Could not start background runner")

        with b2:
            if st.button("Stop Background Runner", width="stretch"):
                rc, out = _run_command_with_env(
                    [sys.executable, "scripts/live_runner_control.py", "stop"],
                    run_env,
                )
                st.code(out)
                if rc == 0:
                    st.success("Background runner stopped")
                else:
                    st.error("Could not stop background runner")

        with b3:
            if st.button("Refresh Background Status", width="stretch"):
                rc, out = _run_command_with_env(
                    [sys.executable, "scripts/live_runner_control.py", "status"],
                    run_env,
                )
                st.code(out)
                if rc != 0:
                    st.error("Could not read background status")

        status_rc, status_out = _run_command_with_env(
            [sys.executable, "scripts/live_runner_control.py", "status"],
            run_env,
        )
        status_payload = _safe_json_parse(status_out) if status_rc == 0 else {}
        st.caption(
            f"Service state: {status_payload.get('state', 'unknown')} | pid: {status_payload.get('pid', 'n/a')}"
        )
        st.code(_tail("reports/live/runner_service.log", lines=40) or "No runner service log found.")

        st.divider()
        st.subheader("Runtime Snapshot")
        m1, m2, m3 = st.columns(3)
        m1.metric("Heartbeat State", hb.get("state", "n/a") if hb else "n/a")
        m2.metric("Cycle", hb.get("cycle", "n/a") if hb else "n/a")
        m3.metric("Profile", profile or "default")
        st.caption(f"Heartbeat timestamp: {hb.get('ts', '-') if hb else '-'}")

    with tab_reports:
        st.subheader("Analysis Report")
        latest_json_path = _pick_latest_analysis_json()
        report = _read_json(latest_json_path)
        st.caption(f"Loaded: {latest_json_path}")
        if report:
            st.write(report.get("summary", ""))
            findings = report.get("findings", [])
            actions = report.get("action_plans", [])
            f1, f2, f3 = st.columns(3)
            f1.metric("Findings", len(findings))
            f2.metric("Action Plans", len(actions))
            f3.metric("Hazardous Blocked", len(report.get("hazardous_actions_blocked", [])))
            st.subheader("Findings")
            st.dataframe(findings, width="stretch")
            st.subheader("Action Plans")
            st.dataframe(actions, width="stretch")
        else:
            st.info("No analysis report found yet.")

        st.divider()
        st.subheader("Deep Eval")
        deep = _read_json("reports/deep_eval.json")
        if deep:
            d1, d2 = st.columns(2)
            d1.metric("Status", deep.get("evaluation_status", "unknown"))
            d2.metric("Score", f"{deep.get('overall_score', 0)}%")
            st.json(deep)
        else:
            st.info("No deep eval report found yet.")

        st.divider()
        st.subheader("Trend")
        trend = _read_json("reports/live/analysis_trend.json")
        if trend:
            st.dataframe(trend.get("points", []), width="stretch")
        else:
            st.info("No trend report found yet.")

    with tab_logs:
        st.subheader("Workload Log")
        log_path = "reports/live/live_workload.log"
        stats, statements, errors = _parse_workload_log(log_path)

        l1, l2, l3, l4 = st.columns(4)
        l1.metric("Lines", stats["lines"])
        l2.metric("Requests", stats["statements"])
        l3.metric("Errors", stats["errors"])
        l4.metric("Deadlock Mentions", stats["deadlock_mentions"])

        st.subheader("Latest SQL Requests")
        if statements:
            st.dataframe(statements, width="stretch")
        else:
            st.info("No SQL request lines found.")

        st.subheader("Latest Errors")
        if errors:
            st.code("\n".join(errors[-40:]))
        else:
            st.info("No error lines found.")

        st.subheader("Raw Tail")
        st.code(_tail(log_path, lines=80) or "No live workload log found.")

    with tab_approvals:
        st.subheader("Pending Approvals")
        pending = _read_json("reports/approvals/pending_actions_prod.json") or _read_json(
            "reports/approvals/pending_actions.json"
        )
        if pending:
            st.json(pending)
            approval_id = str(pending.get("approval_id", "")).strip()
            st.caption("Approve in terminal with this token:")
            st.code(f"$env:PG_AGENT_APPROVAL_TOKEN='{approval_id}'")
        else:
            st.info("No pending approval file found.")

        st.divider()
        st.subheader("Audit Trail")
        st.code(_tail("reports/audit/action_audit.jsonl", lines=80) or "No action audit log found.")

        st.subheader("Alerts")
        st.code(_tail("reports/live/alerts.jsonl", lines=80) or "No alerts log found.")


if __name__ == "__main__":
    main()
