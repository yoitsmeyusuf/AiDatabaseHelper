import runpy
import sys
from pathlib import Path


def test_deep_eval_marks_incomplete_when_real_logs_missing(tmp_path: Path, monkeypatch):
    cases = tmp_path / "cases.yaml"
    cases.write_text("cases: []\n", encoding="utf-8")

    report_json = tmp_path / "deep_eval.json"
    report_md = tmp_path / "deep_eval.md"
    missing_real_logs_dir = tmp_path / "real_logs"

    argv = [
        "run_deep_eval.py",
        "--cases",
        str(cases),
        "--json-out",
        str(report_json),
        "--md-out",
        str(report_md),
        "--real-logs-dir",
        str(missing_real_logs_dir),
    ]

    monkeypatch.setattr(sys, "argv", argv)
    runpy.run_path("scripts/run_deep_eval.py", run_name="__main__")

    data = report_json.read_text(encoding="utf-8")
    assert '"evaluation_status": "incomplete"' in data
