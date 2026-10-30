# tools/mixins/generate_docs/mixin_markdown_parser.py
# VERSION ID: 02

import html
import re
from typing import Any, List


class MarkdownParserMixin:
    """[GLOBAL-ARC-4] & [GLOBAL-ARC-31] Orthogonal GFM block parser converting Markdown to HTML."""

    @classmethod
    def render_markdown_to_html(cls: Any, md_text: str) -> str:
        out: List[str] = []
        in_code, in_ul, in_ol = False, False, False
        code_buf: List[str] = []
        table_buf: List[str] = []
        for idx, raw_line in enumerate(md_text.splitlines()):
            s = raw_line.strip()
            if idx < 2 and (
                (s.startswith("# ") and ("README.md" in s or "docs/guides/" in s))
                or s.startswith("# VERSION ID:")
            ):
                continue
            if s.startswith("```"):
                if in_ul or in_ol:
                    out.append("</ul>" if in_ul else "</ol>")
                    in_ul, in_ol = False, False
                cls._flush_md_table(table_buf, out)
                if in_code:
                    out.append("<pre><code>" + html.escape("\n".join(code_buf)) + "</code></pre>")
                in_code, code_buf = not in_code, []
                continue
            if in_code:
                code_buf.append(raw_line)
                continue
            if s.startswith("|") and s.endswith("|"):
                if in_ul or in_ol:
                    out.append("</ul>" if in_ul else "</ol>")
                    in_ul, in_ol = False, False
                table_buf.append(s)
                continue
            cls._flush_md_table(table_buf, out)
            if not s or re.match(r"^-{3,}$", s):
                if in_ul or in_ol:
                    out.append("</ul>" if in_ul else "</ol>")
                    in_ul, in_ol = False, False
                if s:
                    out.append("<hr>")
                continue
            h_m = re.match(r"^(#{1,4})\s+(.*)$", s)
            ul_m = re.match(r"^[-*]\s+(.*)$", s)
            ol_m = re.match(r"^\d+\.\s+(.*)$", s)
            if h_m:
                if in_ul or in_ol:
                    out.append("</ul>" if in_ul else "</ol>")
                    in_ul, in_ol = False, False
                lvl = len(h_m.group(1))
                out.append(f"<h{lvl}>{cls._format_inline_md(h_m.group(2))}</h{lvl}>")
            elif ul_m or ol_m:
                is_u = bool(ul_m)
                txt = ul_m.group(1) if ul_m else (ol_m.group(1) if ol_m else "")
                if (is_u and in_ol) or (not is_u and in_ul):
                    out.append("</ol>" if in_ol else "</ul>")
                    in_ul, in_ol = False, False
                if (is_u and not in_ul) or (not is_u and not in_ol):
                    out.append("<ul>" if is_u else "<ol>")
                    in_ul, in_ol = is_u, not is_u
                out.append(f"<li>{cls._format_inline_md(txt)}</li>")
            else:
                if in_ul or in_ol:
                    out.append("</ul>" if in_ul else "</ol>")
                    in_ul, in_ol = False, False
                out.append(f"<p>{cls._format_inline_md(s)}</p>")
        if in_ul or in_ol:
            out.append("</ul>" if in_ul else "</ol>")
        cls._flush_md_table(table_buf, out)
        if in_code:
            out.append("<pre><code>" + html.escape("\n".join(code_buf)) + "</code></pre>")
        return "\n".join(out)