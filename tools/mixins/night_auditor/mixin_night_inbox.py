# tools/mixins/night_auditor/mixin_night_inbox.py
# VERSION ID: 01

from pathlib import Path
import re

_SEP = "=" * 40


class NightInboxMixin:
    """[TOOL-DEVEX-04] Night Inbox active question extractor and payload block formatter mixin."""

    @staticmethod
    def extract_active_inbox_questions(inbox_path: Path) -> str:
        if not inbox_path.exists():
            return ""
        no_c = re.sub(
            r"<!--.*?-->", "", inbox_path.read_text(encoding="utf-8"), flags=re.DOTALL
        )
        return "\n".join(
            ln for ln in no_c.splitlines() if ln.strip() and not ln.strip().startswith("#")
        ).strip()

    @staticmethod
    def _fmt_block(label: str, path: Path) -> str:
        if not path.is_file():
            return ""
        body = path.read_text(encoding="utf-8")
        return f"\n{_SEP}\nFILE : {label} ({path.as_posix()})\n{_SEP}\n{body}\n"