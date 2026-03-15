from __future__ import annotations

from pathlib import Path


def main() -> None:
    from streamlit.web import cli as stcli

    script = str(Path(__file__).with_name("ui_dashboard.py"))
    stcli.main_run([script])


if __name__ == "__main__":
    main()
