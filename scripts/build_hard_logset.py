from __future__ import annotations

import argparse
from pathlib import Path


def _read_text(path: Path) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a harder mixed log set for A/B comparisons")
    parser.add_argument("--output", default="reports/live/hard_ab_input.log")
    args = parser.parse_args()

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    parts: list[str] = []
    candidates = [
        Path("data/logs/sample_postgres.log"),
        Path("reports/live/analysis_window.log"),
        Path("reports/live/live_workload.log"),
    ]

    eval_dir = Path("data/eval/logs")
    if eval_dir.exists():
        candidates.extend(sorted(eval_dir.glob("*.log")))

    for p in candidates:
        text = _read_text(p)
        if not text.strip():
            continue
        parts.append(f"# source: {p}\n{text.strip()}\n")

    payload = "\n".join(parts).strip() + "\n"
    output.write_text(payload, encoding="utf-8")

    lines = len(payload.splitlines())
    print(f"Built hard log set: {output} (lines={lines})")


if __name__ == "__main__":
    main()
