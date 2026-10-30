# tools/mixins/generate_docs/mixin_markdown_tables.py
# VERSION ID: 01

import html
from pathlib import Path
import re
from typing import List


class MarkdownTablesMixin:
    """[GLOBAL-ARC-4] & [GLOBAL-ARC-31] Inline Markdown formatting and HTML table flushing mixin."""

    @staticmethod
    def _format_inline_md(text: str) -> str:
        escaped = html.escape(text)
        code_spans: List[str] = []
        for m in re.finditer(r"`([^`]+)`", escaped):
            code_spans.append(f"<code>{m.group(1)}</code>")
        for idx in range(len(code_spans)):
            escaped = re.sub(r"`([^`]+)`", f"@@CODE_{idx}@@", escaped, count=1)

        for m in list(re.finditer(r"\[([^\]]+)\]\(([^)]+)\)", escaped)):
            label, url = m.group(1), m.group(2)
            if url.startswith("docs/guides/") and url.endswith(".md"):
                url = f"{Path(url).stem}.html"
            elif url == "README.md":
                url = "README.html"
            escaped = escaped.replace(m.group(0), f'<a href="{url}">{label}</a>', 1)

        escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
        escaped = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", escaped)
        for idx, span in enumerate(code_spans):
            escaped = escaped.replace(f"@@CODE_{idx}@@", span)
        return escaped

    @classmethod
    def _flush_md_table(cls, table_buf: List[str], out: List[str]) -> None:
        if not table_buf:
            return
        rows = [
            [c.strip() for c in r.strip().strip("|").split("|")]
            for r in table_buf
            if r.strip()
        ]
        table_buf.clear()
        if not rows:
            return
        out.append('<div class="overflow-auto"><table class="striped">')
        out.append(
            "<thead><tr>"
            + "".join(f"<th>{cls._format_inline_md(c)}</th>" for c in rows[0])
            + "</tr></thead>"
        )
        b_start = (
            2
            if (
                len(rows) > 1
                and all(re.match(r"^:?-{2,}:?$", c.replace(" ", "")) for c in rows[1])
            )
            else 1
        )
        if len(rows) > b_start:
            out.append("<tbody>")
            for r in rows[b_start:]:
                out.append(
                    "<tr>"
                    + "".join(f"<td>{cls._format_inline_md(c)}</td>" for c in r)
                    + "</tr>"
                )
            out.append("</tbody>")
        out.append("</table></div>")