# tools/mixins/export_validate/mixin_bundle_writer.py
# VERSION ID: 01

import itertools
from pathlib import Path
from typing import TextIO, Tuple

SUBREPORT_DIRS: Tuple[str, ...] = ("2d", "3d", "4d")


class ValidationBundleWriterMixin:
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-31] O(1) RAM streaming validation bundle writer mixin."""

    @staticmethod
    def is_subreport_file(fpath: Path) -> bool:
        return fpath.parent.name in SUBREPORT_DIRS

    @classmethod
    def stream_file_into_bundle(
        cls, src_file: Path, out_f: TextIO, max_subreport_lines: int
    ) -> None:
        with open(src_file, "r", encoding="utf-8", errors="replace") as in_f:
            if cls.is_subreport_file(src_file) and max_subreport_lines > 0:
                lines_written = 0
                last_line = "\n"
                for line in itertools.islice(in_f, max_subreport_lines):
                    out_f.write(line)
                    last_line = line
                    lines_written += 1
                if lines_written > 0 and not last_line.endswith("\n"):
                    out_f.write("\n")
                if next(in_f, None) is not None:
                    out_f.write(
                        f"\n... [TRUNCATED AT {lines_written} LINES "
                        f"(config: export_validation_max_lines_subreports={max_subreport_lines})] ...\n"
                    )
            else:
                last_line = "\n"
                for line in in_f:
                    out_f.write(line)
                    last_line = line
                if not last_line.endswith("\n"):
                    out_f.write("\n")