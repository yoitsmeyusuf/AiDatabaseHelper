from pg_ai_agent.training.synthesize_openai import _extract_json_array, _normalize_rows


def test_extract_json_array_from_wrapped_text():
    text = 'noise before [{"instruction":"i","input":"x","output":"y"}] noise after'
    rows = _extract_json_array(text)
    assert len(rows) == 1
    assert rows[0]["instruction"] == "i"


def test_extract_json_array_from_object_wrapper():
    text = '{"examples":[{"instruction":"i2","input":"x2","output":"y2"}]}'
    rows = _extract_json_array(text)
    assert len(rows) == 1
    assert rows[0]["instruction"] == "i2"


def test_normalize_rows_filters_empty_and_dedupes():
    rows = [
        {"instruction": "Do A", "input": "ctx", "output": "ans"},
        {"instruction": "Do A", "input": "ctx", "output": "ans"},
        {"instruction": "", "input": "ctx", "output": "ans"},
    ]
    out = _normalize_rows(rows)
    assert len(out) == 1
    assert out[0]["source"] == "synthetic_openai"
