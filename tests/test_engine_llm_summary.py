from pg_ai_agent.engine import _extract_first_json_object, _fallback_llm_note, _parse_llm_summary
from pg_ai_agent.models import Category, Finding, RiskLevel, Severity


def test_extract_first_json_object_handles_wrapper_text():
    raw = 'noise before {"executive_summary":"ok","top_risks":["r1"],"immediate_actions":["a1"]} trailing text'
    obj = _extract_first_json_object(raw)
    assert obj.startswith("{")
    assert obj.endswith("}")
    assert '"executive_summary":"ok"' in obj


def test_parse_llm_summary_prefers_structured_json_fields():
    raw = '{"executive_summary":"Stable but slow reads.","top_risks":["Missing index","Missing index"],"immediate_actions":["Create index concurrently"]}'
    out = _parse_llm_summary(raw, findings_count=2, actions_count=1, fallback_note="fallback")
    assert "Stable but slow reads." in out
    assert "Top risks: Missing index" in out
    assert "Immediate actions: Create index concurrently" in out


def test_parse_llm_summary_uses_fallback_when_invalid():
    out = _parse_llm_summary("not-json-response", findings_count=2, actions_count=1, fallback_note="fallback-note")
    assert out == "fallback-note"


def test_fallback_note_contains_top_categories():
    findings = [
        Finding(
            category=Category.index,
            severity=Severity.high,
            title="Index missing",
            evidence=["slow query"],
            recommendation="Add index",
            risk=RiskLevel.non_hazardous,
        ),
        Finding(
            category=Category.index,
            severity=Severity.medium,
            title="Another index issue",
            evidence=["scan"],
            recommendation="Add index",
            risk=RiskLevel.non_hazardous,
        ),
    ]
    note = _fallback_llm_note(findings, actions_count=2)
    assert "Top categories: index" in note
