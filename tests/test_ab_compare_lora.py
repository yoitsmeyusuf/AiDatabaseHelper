from scripts.ab_compare_lora import _summary


class _FakeCategory:
    def __init__(self, value: str):
        self.value = value


class _FakeFinding:
    def __init__(self, category: str):
        self.category = _FakeCategory(category)


class _FakeReport:
    def __init__(self):
        self.findings = [_FakeFinding("index"), _FakeFinding("index"), _FakeFinding("tuning")]
        self.action_plans = [1, 2]
        self.safe_actions_executed = ["a"]
        self.hazardous_actions_blocked = ["b"]
        self.summary = "demo"


def test_summary_aggregation_counts_categories():
    s = _summary(_FakeReport())
    assert s["findings"] == 3
    assert s["actions"] == 2
    assert s["categories"]["index"] == 2
    assert s["categories"]["tuning"] == 1
