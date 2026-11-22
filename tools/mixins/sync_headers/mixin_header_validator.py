# tools/mixins/sync_headers/mixin_header_validator.py

from tools.mixins.sync_headers.mixin_header_regex import VERSION_LINE_RE


class HeaderValidatorMixin:
    """[GLOBAL-ARC-31] Fail-Fast 1-line relative-path header validator mixin."""

    @staticmethod
    def validate_file_header(rel_path: str, content: str) -> None:
        lines = content.splitlines()
        idx = 1 if (lines and lines[0].startswith("#!")) else 0
        if len(lines) < idx + 1:
            raise ValueError(
                f"[GLOBAL-ARC-31] Fail-Fast Header Violation in '{rel_path}': "
                f"File has fewer than {idx + 1} line(s)."
            )
        line1 = lines[idx].strip()
        valid_l1 = line1 in (
            f"# {rel_path}",
            f"; {rel_path}",
            f"-- {rel_path}",
            f"<!-- {rel_path} -->",
        )
        if not valid_l1:
            raise ValueError(
                f"[GLOBAL-ARC-31] Fail-Fast Header Violation in '{rel_path}': "
                f"Expected 1-line header ('<prefix> {rel_path}'), got '{line1}'."
            )
        for extra_idx, raw_ln in enumerate(lines[idx + 1:], start=idx + 2):
            if VERSION_LINE_RE.match(raw_ln.strip()):
                raise ValueError(
                    f"[GLOBAL-ARC-31] Obsolete VERSION ID Header Violation in '{rel_path}' at line {extra_idx}: "
                    f"Found forbidden '{raw_ln.strip()}'."
                )