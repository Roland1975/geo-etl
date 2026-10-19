# tools/utils_markdown.py
# VERSION ID: 01

import html
import re
from pathlib import Path
from typing import List

__all__ = ["_format_inline_md", "render_markdown_to_html"]


def _format_inline_md(text: str) -> str:
    escaped = html.escape(text)
    code_spans: List[str] = []

    def _save_code(match: re.Match) -> str:
        code_spans.append(f"<code>{match.group(1)}</code>")
        return f"@@CODE_{len(code_spans) - 1}@@"

    escaped = re.sub(r"`([^`]+)`", _save_code, escaped)

    def _replace_link(match: re.Match) -> str:
        label, url = match.group(1), match.group(2)
        if url.startswith("docs/guides/") and url.endswith(".md"):
            url = f"{Path(url).stem}.html"
        elif url == "README.md":
            url = "README.html"
        return f'<a href="{url}">{label}</a>'

    escaped = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _replace_link, escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", escaped)
    for idx, span in enumerate(code_spans):
        escaped = escaped.replace(f"@@CODE_{idx}@@", span)
    return escaped


def render_markdown_to_html(md_text: str) -> str:
    """
    [GLOBAL-ARC-4] Lightweight zero-dependency GitHub-Flavored Markdown (GFM) to HTML converter.
    """
    lines = md_text.splitlines()
    out: List[str] = []
    in_code, in_ul, in_ol = False, False, False
    code_buf: List[str] = []
    table_buf: List[str] = []

    def _close_lists() -> None:
        nonlocal in_ul, in_ol
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False

    def _flush_table() -> None:
        nonlocal table_buf
        if not table_buf:
            return
        rows = [[c.strip() for c in r.strip().strip("|").split("|")] for r in table_buf if r.strip()]
        table_buf = []
        if not rows:
            return
        out.append('<div class="overflow-auto"><table class="striped">')
        out.append("<thead><tr>" + "".join(f"<th>{_format_inline_md(c)}</th>" for c in rows[0]) + "</tr></thead>")
        b_start = 2 if (len(rows) > 1 and all(re.match(r"^:?-{2,}:?$", c.replace(" ", "")) for c in rows[1])) else 1
        if len(rows) > b_start:
            out.append("<tbody>")
            for r in rows[b_start:]:
                out.append("<tr>" + "".join(f"<td>{_format_inline_md(c)}</td>" for c in r) + "</tr>")
            out.append("</tbody>")
        out.append("</table></div>")

    for idx, raw_line in enumerate(lines):
        stripped = raw_line.strip()
        if idx < 2 and (
            (stripped.startswith("# ") and ("README.md" in stripped or "docs/guides/" in stripped))
            or stripped.startswith("# VERSION ID:")
        ):
            continue
        if stripped.startswith("```"):
            _close_lists()
            _flush_table()
            if not in_code:
                in_code, code_buf = True, []
            else:
                out.append("<pre><code>" + html.escape("\n".join(code_buf)) + "</code></pre>")
                in_code = False
            continue
        if in_code:
            code_buf.append(raw_line)
            continue
        if stripped.startswith("|") and stripped.endswith("|"):
            _close_lists()
            table_buf.append(stripped)
            continue
        _flush_table()
        if not stripped:
            _close_lists()
            continue
        if re.match(r"^-{3,}$", stripped):
            _close_lists()
            out.append("<hr>")
            continue
        h_match = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if h_match:
            _close_lists()
            lvl = len(h_match.group(1))
            out.append(f"<h{lvl}>{_format_inline_md(h_match.group(2))}</h{lvl}>")
            continue
        ul_match = re.match(r"^[-*]\s+(.*)$", stripped)
        if ul_match:
            if in_ol:
                out.append("</ol>")
                in_ol = False
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{_format_inline_md(ul_match.group(1))}</li>")
            continue
        ol_match = re.match(r"^\d+\.\s+(.*)$", stripped)
        if ol_match:
            if in_ul:
                out.append("</ul>")
                in_ul = False
            if not in_ol:
                out.append("<ol>")
                in_ol = True
            out.append(f"<li>{_format_inline_md(ol_match.group(1))}</li>")
            continue
        _close_lists()
        out.append(f"<p>{_format_inline_md(stripped)}</p>")

    _close_lists()
    _flush_table()
    if in_code:
        out.append("<pre><code>" + html.escape("\n".join(code_buf)) + "</code></pre>")
    return "\n".join(out)