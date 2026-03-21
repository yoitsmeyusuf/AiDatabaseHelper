from __future__ import annotations

import argparse
import json
import os
import random
import time
from pathlib import Path
from typing import Any


DEFAULT_INSTRUCTIONS = [
    "Generate a PostgreSQL remediation recommendation.",
    "Classify risk and propose a safe execution plan for the SQL optimization issue.",
    "Summarize the root cause and provide immediate mitigation steps for PostgreSQL performance.",
    "Given PostgreSQL logs, write a concise tuning recommendation with rollback notes.",
]

DEFAULT_CONTEXTS = [
    "Category: index | Severity: high | Evidence: repeated sequential scan on customer_id",
    "Category: query_rewrite | Severity: medium | Evidence: SELECT * with broad predicates from ORM",
    "Category: deadlock | Severity: critical | Evidence: deadlock detected between transaction A and B",
    "Category: bloat_vacuum | Severity: medium | Evidence: autovacuum lag and table bloat signals",
    "Category: schema_type | Severity: high | Evidence: invalid input syntax for bigint",
    "Category: tuning | Severity: medium | Evidence: pg_sleep and long duration statements",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate synthetic training data using OpenAI")
    parser.add_argument("--output-jsonl", required=True, help="Output dataset path (.jsonl)")
    parser.add_argument("--count", type=int, default=120, help="Total number of examples to generate")
    parser.add_argument("--batch-size", type=int, default=20, help="Examples per API call")
    parser.add_argument("--model", default="gpt-4o-mini", help="OpenAI model name")
    parser.add_argument("--temperature", type=float, default=0.7, help="Sampling temperature")
    parser.add_argument("--max-output-tokens", type=int, default=1200, help="Max output tokens per OpenAI call")
    parser.add_argument("--source-report", default="", help="Optional report JSON for grounding prompts")
    parser.add_argument("--api-key-env", default="OPENAI_API_KEY", help="Env var holding OpenAI API key")
    parser.add_argument("--max-retries", type=int, default=3, help="Max retries for each API call")
    parser.add_argument("--retry-wait-sec", type=float, default=2.0, help="Retry wait in seconds")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    return parser.parse_args()


def _extract_json_array(text: str) -> list[dict[str, Any]]:
    raw = (text or "").strip()
    if not raw:
        return []

    if raw.startswith("```"):
        raw = raw.strip("`")
        raw = raw.replace("json\n", "", 1).strip()

    # Try direct parse first.
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
        if isinstance(data, dict):
            for key in ("examples", "items", "data", "rows"):
                value = data.get(key)
                if isinstance(value, list):
                    return [x for x in value if isinstance(x, dict)]
    except Exception:
        pass

    # Fallback: find first array in wrapped text.
    start = raw.find("[")
    end = raw.rfind("]")
    if start >= 0 and end > start:
        try:
            data = json.loads(raw[start : end + 1])
            if isinstance(data, list):
                return [x for x in data if isinstance(x, dict)]
        except Exception:
            pass

    # Fallback: parse JSONL-style lines.
    rows: list[dict[str, Any]] = []
    for line in raw.splitlines():
        line = line.strip().rstrip(",")
        if not line:
            continue
        if line.startswith("[") or line.startswith("]"):
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if isinstance(obj, dict):
            rows.append(obj)

    if rows:
        return rows

    return []


def _normalize_rows(rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    normalized: list[dict[str, str]] = []
    seen: set[str] = set()

    for row in rows:
        instruction = str(row.get("instruction", "")).strip()
        user_input = str(row.get("input", "")).strip()
        output = str(row.get("output", "")).strip()

        if not instruction or not output:
            continue

        if len(instruction) > 600:
            instruction = instruction[:600]
        if len(user_input) > 2000:
            user_input = user_input[:2000]
        if len(output) > 3000:
            output = output[:3000]

        key = f"{instruction}|{user_input}|{output}".lower()
        if key in seen:
            continue
        seen.add(key)

        normalized.append(
            {
                "instruction": instruction,
                "input": user_input,
                "output": output,
                "source": "synthetic_openai",
            }
        )

    return normalized


def _grounding_examples_from_report(report_path: str) -> list[dict[str, str]]:
    if not report_path:
        return []

    file = Path(report_path)
    if not file.exists():
        return []

    try:
        report = json.loads(file.read_text(encoding="utf-8"))
    except Exception:
        return []

    seeds: list[dict[str, str]] = []
    for finding in report.get("findings", [])[:8]:
        seeds.append(
            {
                "instruction": "Generate a PostgreSQL remediation recommendation.",
                "input": (
                    f"Category: {finding.get('category')} | Severity: {finding.get('severity')} | "
                    f"Evidence: {finding.get('evidence', [])}"
                ),
                "output": str(finding.get("recommendation", "")).strip(),
            }
        )

    for action in report.get("action_plans", [])[:8]:
        seeds.append(
            {
                "instruction": "Propose a safe PostgreSQL action plan with rationale and rollback guidance.",
                "input": (
                    f"Category: {action.get('category')} | Risk: {action.get('risk')} | "
                    f"Candidate SQL: {action.get('sql', '(none)')}"
                ),
                "output": (
                    f"Plan: {action.get('title', '')}. Rationale: {action.get('rationale', '')}. "
                    f"Rollback: {action.get('rollback', 'Validate rollback in staging first.')}"
                ).strip(),
            }
        )

    return seeds


def _build_prompt(batch_size: int, seeds: list[dict[str, str]]) -> str:
    seed_block = "\n".join(
        [
            json.dumps(
                {
                    "instruction": s["instruction"],
                    "input": s["input"],
                    "output": s["output"],
                },
                ensure_ascii=True,
            )
            for s in seeds[:8]
        ]
    )

    return (
        "You are generating high-quality synthetic training data for a PostgreSQL optimization assistant. "
        f"Create exactly {batch_size} JSON objects in a JSON array.\n"
        "Each object must have keys: instruction, input, output.\n"
        "Constraints:\n"
        "- Keep outputs practical and safe for production operations.\n"
        "- Distinguish NON_HAZARDOUS actions (safe SQL/config) from HAZARDOUS operations using guidance language.\n"
        "- Include realistic PostgreSQL contexts: indexing, deadlock, query rewrite, tuning, bloat/vacuum, schema/type issues.\n"
        "- No markdown fences, no explanations, JSON array only.\n"
        "Example style references:\n"
        f"{seed_block if seed_block else '(no seeds)'}\n"
        "Use varied wording and avoid duplicates."
    )


def _call_openai(
    model: str,
    prompt: str,
    temperature: float,
    max_output_tokens: int,
    api_key_env: str,
    max_retries: int,
    retry_wait_sec: float,
) -> str:
    api_key = os.getenv(api_key_env, "").strip()
    if not api_key:
        raise RuntimeError(f"{api_key_env} is not set")

    try:
        from openai import OpenAI
    except Exception as exc:
        raise RuntimeError("openai package is required. Install with: pip install openai") from exc

    client = OpenAI(api_key=api_key)

    last_error = ""
    for attempt in range(max(1, max_retries)):
        try:
            resp = client.responses.create(
                model=model,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                input=[
                    {
                        "role": "system",
                        "content": "You produce valid JSON only.",
                    },
                    {
                        "role": "user",
                        "content": prompt,
                    },
                ],
            )
            return (resp.output_text or "").strip()
        except Exception as exc:  # pragma: no cover - network/runtime dependent
            last_error = str(exc)
            if attempt < max_retries - 1:
                time.sleep(max(0.0, retry_wait_sec))

    raise RuntimeError(last_error or "OpenAI request failed")


def main() -> None:
    args = parse_args()
    random.seed(args.seed)

    output_path = Path(args.output_jsonl)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    # Create file early so user can see progress immediately.
    output_path.touch(exist_ok=True)

    seeds = _grounding_examples_from_report(args.source_report)
    if not seeds:
        seeds = [
            {
                "instruction": random.choice(DEFAULT_INSTRUCTIONS),
                "input": random.choice(DEFAULT_CONTEXTS),
                "output": "Analyze the root cause, apply safe remediation first, and validate via staging before production rollout.",
            }
            for _ in range(4)
        ]

    generated_total = 0
    seen: set[str] = set()
    batch_no = 0

    with output_path.open("w", encoding="utf-8") as fh:
        while generated_total < args.count:
            remaining = args.count - generated_total
            batch_no += 1
            current_batch = min(args.batch_size, remaining)
            rows: list[dict[str, str]] = []
            raw = ""

            # Retry generation for parser-mismatch scenarios.
            for attempt in range(3):
                prompt = _build_prompt(current_batch, seeds)
                if attempt > 0:
                    prompt = (
                        prompt
                        + "\n\nIMPORTANT: Return ONLY pure JSON. No prose, no markdown fences, no commentary."
                    )

                raw = _call_openai(
                    model=args.model,
                    prompt=prompt,
                    temperature=args.temperature if attempt == 0 else 0.2,
                    max_output_tokens=args.max_output_tokens,
                    api_key_env=args.api_key_env,
                    max_retries=args.max_retries,
                    retry_wait_sec=args.retry_wait_sec,
                )
                rows = _normalize_rows(_extract_json_array(raw))
                if rows:
                    break

            if not rows:
                sample = (raw or "")[:400].replace("\n", " ")
                raise RuntimeError(f"OpenAI response did not contain parseable JSON training rows. Sample: {sample}")

            # Global dedupe across all batches.
            kept_rows: list[dict[str, str]] = []
            for row in rows:
                key = f"{row['instruction']}|{row['input']}|{row['output']}".lower()
                if key in seen:
                    continue
                seen.add(key)
                kept_rows.append(row)

            if not kept_rows:
                print(f"[batch {batch_no}] no unique rows kept, retrying next batch")
                continue

            kept_rows = kept_rows[:remaining]
            for row in kept_rows:
                fh.write(json.dumps(row, ensure_ascii=True) + "\n")
            fh.flush()

            generated_total += len(kept_rows)
            print(f"[batch {batch_no}] kept={len(kept_rows)} total={generated_total}/{args.count}")

            # Refresh seeds with new rows to encourage distribution shift per batch.
            seeds = kept_rows[:8]

    print(f"Wrote {generated_total} synthetic examples to {output_path}")


if __name__ == "__main__":
    main()
