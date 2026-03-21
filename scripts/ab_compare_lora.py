from __future__ import annotations

import argparse
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from pg_ai_agent.config import load_config
from pg_ai_agent.engine import run_agent
from pg_ai_agent.llm import LocalHuggingFaceAdvisor


def _category_counts(report) -> dict[str, int]:
    counts: dict[str, int] = {}
    for f in report.findings:
        key = f.category.value
        counts[key] = counts.get(key, 0) + 1
    return counts


def _summary(report) -> dict:
    return {
        "findings": len(report.findings),
        "actions": len(report.action_plans),
        "safe_actions_executed": len(report.safe_actions_executed),
        "hazardous_blocked": len(report.hazardous_actions_blocked),
        "categories": _category_counts(report),
        "summary": report.summary,
    }


def _run_with_raw_capture(log_file: str, config) -> tuple[Any, str]:
    captured = {"raw": ""}
    original = LocalHuggingFaceAdvisor.suggest

    def _wrapped(self, prompt: str) -> str:
        out = original(self, prompt)
        captured["raw"] = out
        return out

    LocalHuggingFaceAdvisor.suggest = _wrapped
    try:
        report = run_agent(log_file, config)
    finally:
        LocalHuggingFaceAdvisor.suggest = original

    return report, captured["raw"]


def _write_markdown(path: Path, payload: dict) -> None:
    base = payload["base"]
    lora = payload["lora"]
    delta = payload["delta"]

    lines = [
        "# Base vs LoRA A/B Comparison",
        "",
        f"- Log file: `{payload['log_file']}`",
        f"- Base model: `{payload['base_model']}`",
        f"- LoRA adapter: `{payload['lora_adapter']}`",
        "",
        "## Metrics",
        "",
        "| Metric | Base | LoRA | Delta (LoRA-Base) |",
        "|---|---:|---:|---:|",
        f"| Findings | {base['findings']} | {lora['findings']} | {delta['findings']} |",
        f"| Actions | {base['actions']} | {lora['actions']} | {delta['actions']} |",
        f"| Hazardous Blocked | {base['hazardous_blocked']} | {lora['hazardous_blocked']} | {delta['hazardous_blocked']} |",
        "",
        "## Category counts",
        "",
        "```json",
        json.dumps(payload["category_delta"], indent=2),
        "```",
        "",
        "## Base summary",
        "",
        base["summary"],
        "",
        "## LoRA summary",
        "",
        lora["summary"],
        "",
        "## Raw LLM output (base)",
        "",
        "```text",
        (payload.get("raw_llm_base") or "")[:4000],
        "```",
        "",
        "## Raw LLM output (lora)",
        "",
        "```text",
        (payload.get("raw_llm_lora") or "")[:4000],
        "```",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare base model vs LoRA adapter on same log file")
    parser.add_argument("--log-file", required=True)
    parser.add_argument("--config", default="agent_config.yaml")
    parser.add_argument("--profile", default="")
    parser.add_argument("--adapter-path", required=True, help="Path to LoRA adapter directory")
    parser.add_argument("--max-new-tokens", type=int, default=96, help="Generation length for both models")
    parser.add_argument("--temperature", type=float, default=0.0, help="Generation temperature for both models")
    parser.add_argument("--json-output", default="reports/ab_compare_lora.json")
    parser.add_argument("--md-output", default="reports/ab_compare_lora.md")
    args = parser.parse_args()

    cfg_base = load_config(args.config, profile=args.profile or None)
    cfg_lora = deepcopy(cfg_base)

    # A/B comparison should not execute DB-changing actions.
    cfg_base.execution.apply_safe_actions = False
    cfg_base.execution.dry_run = True
    cfg_lora.execution.apply_safe_actions = False
    cfg_lora.execution.dry_run = True

    cfg_base.llm.max_new_tokens = args.max_new_tokens
    cfg_lora.llm.max_new_tokens = args.max_new_tokens
    cfg_base.llm.temperature = args.temperature
    cfg_lora.llm.temperature = args.temperature

    cfg_lora.llm.adapter_path = args.adapter_path

    base_report, raw_base = _run_with_raw_capture(args.log_file, cfg_base)
    lora_report, raw_lora = _run_with_raw_capture(args.log_file, cfg_lora)

    base = _summary(base_report)
    lora = _summary(lora_report)

    all_categories = set(base["categories"].keys()) | set(lora["categories"].keys())
    category_delta = {
        cat: lora["categories"].get(cat, 0) - base["categories"].get(cat, 0)
        for cat in sorted(all_categories)
    }

    payload = {
        "log_file": args.log_file,
        "base_model": cfg_base.llm.model_id,
        "lora_adapter": args.adapter_path,
        "base": base,
        "lora": lora,
        "delta": {
            "findings": lora["findings"] - base["findings"],
            "actions": lora["actions"] - base["actions"],
            "hazardous_blocked": lora["hazardous_blocked"] - base["hazardous_blocked"],
        },
        "category_delta": category_delta,
        "raw_llm_base": raw_base,
        "raw_llm_lora": raw_lora,
    }

    json_path = Path(args.json_output)
    md_path = Path(args.md_output)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.parent.mkdir(parents=True, exist_ok=True)

    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    _write_markdown(md_path, payload)

    print(f"A/B comparison complete: {json_path}, {md_path}")


if __name__ == "__main__":
    main()
