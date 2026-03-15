from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Show pending action approval token")
    parser.add_argument("--file", default="reports/approvals/pending_actions.json")
    args = parser.parse_args()

    path = Path(args.file)
    if not path.exists():
        raise SystemExit(f"No pending approval file found: {path}")

    payload = json.loads(path.read_text(encoding="utf-8"))
    approval_id = str(payload.get("approval_id", "")).strip()
    if not approval_id:
        raise SystemExit("approval_id not found in pending approval file")

    print("Pending approval found")
    print(f"File: {path}")
    print(f"Status: {payload.get('status', 'unknown')}")
    print(f"Approval ID: {approval_id}")
    print("Use this in PowerShell before rerunning action execution:")
    print(f"$env:PG_AGENT_APPROVAL_TOKEN='{approval_id}'")


if __name__ == "__main__":
    main()
