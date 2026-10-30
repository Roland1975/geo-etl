# tools/mixins/sync_headers/header_sync.py
# VERSION ID: 01

from typing import Optional, Tuple

from tools.mixins.sync_headers.header_regex import HTML_COMMENT_RE, LINE_COMMENT_RE


def _sync_line(line: str, expected_path: str) -> Tuple[str, Optional[str]]:
    """[GLOBAL-ARC-31] Synchronizes line 1 path comment with the physical relative path."""
    m_line = LINE_COMMENT_RE.match(line)
    if m_line:
        current_path = m_line.group("path")
        if current_path != expected_path:
            return f"{m_line.group('prefix')}{expected_path}", current_path
        return line, None

    m_html = HTML_COMMENT_RE.match(line)
    if m_html:
        current_path = m_html.group("path")
        if current_path != expected_path:
            return (
                f"{m_html.group('prefix')}{expected_path}{m_html.group('suffix')}",
                current_path,
            )
        return line, None

    return line, None