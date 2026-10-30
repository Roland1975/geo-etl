# tools/mixins/night_auditor/night_inbox.py
# VERSION ID: 01

from pathlib import Path
import re

_SEP = "=" * 40


def extract_active_inbox_questions(inbox_path: Path) -> str:
    """[TOOL-DEVEX-04] Extracts non-commented active questions from night_questions.md."""
    if not inbox_path.exists():
        return ""
    no_c = re.sub(r"<!--.*?-->", "", inbox_path.read_text(encoding="utf-8"), flags=re.DOTALL)
    return "\n".join(
        ln for ln in no_c.splitlines() if ln.strip() and not ln.strip().startswith("#")
    ).strip()


def _fmt_block(label: str, path: Path) -> str:
    if not path.is_file():
        return ""
    body = path.read_text(encoding="utf-8")
    return f"\n{_SEP}\nFILE : {label} ({path.as_posix()})\n{_SEP}\n{body}\n"