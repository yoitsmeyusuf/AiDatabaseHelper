from pathlib import Path

from pg_ai_agent.live_runner import _build_analysis_window, _rotate_log_if_needed


def test_analysis_window_tails_last_lines(tmp_path: Path):
    src = tmp_path / "workload.log"
    src.write_text("\n".join([f"line-{i}" for i in range(1, 11)]) + "\n", encoding="utf-8")

    out = _build_analysis_window(src, tmp_path, max_lines=3)
    content = out.read_text(encoding="utf-8")

    assert "line-8" in content
    assert "line-10" in content
    assert "line-2" not in content


def test_rotate_log_if_needed(tmp_path: Path):
    src = tmp_path / "workload.log"
    src.write_text("x" * 200, encoding="utf-8")

    _rotate_log_if_needed(src, rotate_bytes=50)

    rotated = list(tmp_path.glob("workload_*.log"))
    assert len(rotated) == 1
    assert not src.exists()
