from pg_ai_agent.training.finetune_lora import format_example
from pg_ai_agent.training.prepare_dataset import build_examples


def test_format_example_includes_expected_sections():
    text = format_example(
        {
            "instruction": "Optimize query",
            "input": "slow select on orders",
            "output": "Create index concurrently",
        }
    )
    assert "### Task" in text
    assert "### Context" in text
    assert "### Response" in text
    assert "Create index concurrently" in text


def test_build_examples_includes_summary_findings_and_action_plans():
    report = {
        "summary": "Two issues found",
        "findings": [
            {
                "category": "index",
                "severity": "high",
                "evidence": ["seq scan"],
                "recommendation": "Add index",
            }
        ],
        "action_plans": [
            {
                "category": "index",
                "risk": "NON_HAZARDOUS",
                "action_type": "sql",
                "sql": "CREATE INDEX CONCURRENTLY idx_x ON public.t (c)",
                "title": "Add index",
                "rationale": "Reduce full scans",
                "rollback": "DROP INDEX CONCURRENTLY idx_x",
            }
        ],
    }

    examples = build_examples(report)
    assert len(examples) >= 3
    assert any("Summarize the PostgreSQL optimization situation" in e["instruction"] for e in examples)
    assert any(e["output"] == "Add index" for e in examples)
    assert any("safe PostgreSQL action plan" in e["instruction"] for e in examples)
