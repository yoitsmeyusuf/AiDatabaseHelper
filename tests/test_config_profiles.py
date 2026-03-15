from pathlib import Path

from pg_ai_agent.config import load_config


def test_profile_merge_overrides_base(tmp_path: Path):
    base = tmp_path / "agent_config.yaml"
    base.write_text(
        """
execution:
  apply_safe_actions: false
  dry_run: true
""".strip()
        + "\n",
        encoding="utf-8",
    )

    profiles = tmp_path / "profiles"
    profiles.mkdir(parents=True, exist_ok=True)
    (profiles / "prod.yaml").write_text(
        """
execution:
  apply_safe_actions: true
  dry_run: false
""".strip()
        + "\n",
        encoding="utf-8",
    )

    cfg = load_config(base, profile="prod", profiles_dir=profiles)

    assert cfg.execution.apply_safe_actions is True
    assert cfg.execution.dry_run is False
