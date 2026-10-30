# tools/mixins/sync_headers/mixin_header_validator.py
# VERSION ID: 01

from tools.mixins.sync_headers.mixin_header_regex import VERSION_LINE_RE


class HeaderValidatorMixin:
    """[GLOBAL-ARC-31] & [DECOUPLED_MICRO_VERSIONING] Fail-Fast 2-line header validator mixin."""

    @staticmethod
    def validate_file_header(rel_path: str, content: str) -> None:
        lines = content.splitlines()
        idx = 1 if (lines and lines[0].startswith("#!")) else 0
        if len(lines) < idx + 2:
            raise ValueError(
                f"[GLOBAL-ARC-31] Fail-Fast Header Violation in '{rel_path}': "
                f"File has fewer than {idx + 2} lines."
            )
        line1 = lines[idx].strip()
        line2 = lines[idx + 1].strip()
        valid_l1 = line1 in (
            f"# {rel_path}",
            f"; {rel_path}",
            f"-- {rel_path}",
            f"<!-- {rel_path} -->",
        )
        if not valid_l1 or not VERSION_LINE_RE.match(line2):
            raise ValueError(
                f"[GLOBAL-ARC-31] Fail-Fast Header Violation in '{rel_path}': "
                f"Expected 2-line header ('<prefix> {rel_path}' + '<prefix> VERSION ID: XX'), "
                f"got '{line1}' / '{line2}'."
            )
        for extra_idx, raw_ln in enumerate(lines[idx + 2:], start=idx + 3):
            if VERSION_LINE_RE.match(raw_ln.strip()):
                raise ValueError(
                    f"[GLOBAL-ARC-31] Duplicate Header Violation in '{rel_path}' at line {extra_idx}: "
                    f"Found stray '{raw_ln.strip()}' inside file body."
                )