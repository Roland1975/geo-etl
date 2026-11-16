# tools/mixins/export_codebase/mixin_section_writer.py
# VERSION ID: 03

from pathlib import Path
import re
from typing import Any

from tools.sync_headers import sync_all_headers, validate_file_header


class ExportSectionWriterMixin:
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Orthogonal codebase archive section writer mixin."""

    @staticmethod
    def _write_section_header(out_f: object, title: str) -> None:
        sep = "=" * 80 + "\n"
        getattr(out_f, "write")(f"{sep}[{title}]\n{sep}")

    @classmethod
    def run_export_codebase(
        cls: Any,
        version: str,
        excl_str: str = "",
        include_yaml: bool = False,
        include_all: bool = False,
        inc_str: str = "",
    ) -> None:
        sync_all_headers(target_version=version)
        output_dir = Path("tmp")
        output_dir.mkdir(parents=True, exist_ok=True)
        final_file = output_dir / f"export_geo-etl_full_{version}.txt"

        inc_pats = [p.strip() for p in inc_str.split(",") if p.strip()]
        explicit_excl = [p.strip() for p in excl_str.split(",") if p.strip()]
        excl_pats = cls.build_active_exclusions(
            excl_str, include_yaml=include_yaml, include_all=include_all
        )
        all_files = cls.get_physical_files(version)
        skipped_count = 0
        include_re = re.compile(
            r"\.(py|ini|sql|html|sh|yaml|j2|md|mk|csv)$"
            r"|^Dockerfile$|^Makefile$|^docker-compose\.yml$|^requirements\.txt$|^README\.md$"
        )

        with open(final_file, "w", encoding="utf-8") as out_f:
            cls._write_section_header(out_f, "SECTION 1: META-PROMPT")
            meta_file = Path("meta_prompt.yaml")
            if meta_file.is_file():
                meta_txt = meta_file.read_text(encoding="utf-8").strip()
                validate_file_header("meta_prompt.yaml", meta_txt)
                out_f.write(meta_txt)
            out_f.write("\n\n")

            cls._write_section_header(out_f, "SECTION 2: PROJECT TREE")
            out_f.write("\n".join(all_files) + "\n\n\n")

            cls._write_section_header(out_f, "SECTION 3: YAML CONTRACTS")
            yaml_dir = Path(f"docs/{version}/yaml")
            if yaml_dir.is_dir():
                yaml_cnt = 0
                for yf in sorted(yaml_dir.rglob("*.yaml")):
                    rel_yf = yf.as_posix()
                    if yf.is_file() and not cls.should_skip_export_file(rel_yf, inc_pats, excl_pats, explicit_excl):
                        yf_txt = yf.read_text(encoding="utf-8").rstrip()
                        validate_file_header(rel_yf, yf_txt)
                        out_f.write(f"\n\n{yf_txt}\n")
                        yaml_cnt += 1
                    elif yf.is_file():
                        skipped_count += 1
                if yaml_cnt == 0:
                    out_f.write("\n# [LEAN EXPORT MODE] YAML Specifications omitted by default.\n")
            out_f.write("\n\n")

            cls._write_section_header(out_f, "SECTION 4: CODEBASE")
            for filepath in all_files:
                if (
                    filepath.startswith("reg/")
                    or (filepath.startswith(f"docs/{version}/yaml/") and filepath.endswith(".yaml"))
                    or filepath in (f"docs/{version}/prompt_initio.txt", "meta_prompt.yaml")
                ):
                    continue
                if include_re.search(filepath):
                    if cls.should_skip_export_file(filepath, inc_pats, excl_pats, explicit_excl):
                        skipped_count += 1
                        continue
                    f_txt = Path(filepath).read_text(encoding="utf-8").rstrip()
                    validate_file_header(filepath, f_txt)
                    out_f.write(f"\n\n{f_txt}\n")
            out_f.write("\n\n")

            cls._write_section_header(out_f, "SECTION 5: PROMPT INITIO")
            prompt_file = Path(f"docs/{version}/prompt_initio.txt")
            if prompt_file.is_file():
                p_txt = prompt_file.read_text(encoding="utf-8").strip()
                validate_file_header(f"docs/{version}/prompt_initio.txt", p_txt)
                out_f.write(p_txt)
            out_f.write("\n\n")
        print(f"✅ Physical export completed ({skipped_count} excluded): {final_file.as_posix()}")