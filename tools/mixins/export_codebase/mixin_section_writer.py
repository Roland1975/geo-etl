# tools/mixins/export_codebase/mixin_section_writer.py

import configparser
from pathlib import Path
import re
from typing import Any, Dict, List, Optional

from tools.base_tool import resolve_current_build_id, resolve_ssot_dir
from tools.sync_headers import sync_all_headers, validate_file_header

_LEGACY_DOC_VER_RE = re.compile(r"^v\d+\.\d+$")
_BUILD_ID_RE = re.compile(r"^b\d{1,5}-lot\d+\.\d+(?:__[a-z0-9_-]+__\d{8}T\d{6})?$")
_VALID_EXPORT_VER_RE = re.compile(r"^(?:ssot|v\d+\.\d+|b\d{1,5}-lot\d+\.\d+(?:__[a-z0-9_-]+__\d{8}T\d{6})?)$")
_DEFAULT_FRACTAL_CEILINGS: Dict[str, int] = {
    "PROD": 350, "SQL": 120, "TOOL": 250, "TEST": 300, "INI": 140, "CONFTEST": 60, "YAML_SPEC": 45,
}


class ExportSectionWriterMixin:
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Orthogonal codebase archive and directory tree section writer mixin."""

    @staticmethod
    def _write_section_header(out_f: object, title: str) -> None:
        sep = "=" * 80 + "\n"
        getattr(out_f, "write")(f"{sep}[{title}]\n{sep}")

    @staticmethod
    def _resolve_fractal_ceilings(root_dir: Path = Path(".")) -> Dict[str, int]:
        key_map = (
            ("PROD", "global", "fractal_max_lines_prod"),
            ("SQL", "global", "fractal_max_lines_sql_and_helpers"),
            ("TOOL", "global", "fractal_max_lines_tools"),
            ("TEST", "global", "fractal_max_lines_test"),
            ("INI", "global", "fractal_max_lines_ini"),
            ("YAML_SPEC", "fractal_limits", "max_lines_yaml_spec"),
            ("CONFTEST", "fractal_limits", "max_lines_conftest"),
        )
        ceilings = dict(_DEFAULT_FRACTAL_CEILINGS)
        local_ini_dir = Path(root_dir) / "config/ini"
        ini_files = sorted(local_ini_dir.glob("*.ini")) if local_ini_dir.is_dir() else []
        if ini_files:
            parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
            parser.read(ini_files, encoding="utf-8")
            for cat, sec, opt in key_map:
                if parser.has_option(sec, opt):
                    ceilings[cat] = int(parser[sec][opt].strip())
        return ceilings

    @classmethod
    def _write_tree_only_bundle(
        cls: Any,
        final_file: Path,
        build_id: str,
        selected_files: List[str],
        skipped_count: int,
        inc_str: str = "",
        excl_str: str = "",
        include_yaml: bool = False,
        include_all: bool = False,
        root_dir: Path = Path("."),
    ) -> None:
        sep = "=" * 80 + "\n"
        incl_lbl = inc_str.strip() if inc_str.strip() else "ALL"
        excl_lbl = excl_str.strip() if excl_str.strip() else ("NONE (all=1)" if include_all else "DEFAULT_LEAN")
        ceilings = cls._resolve_fractal_ceilings(root_dir=root_dir)
        ast_lines: List[str] = []
        for rel_path in sorted(selected_files):
            ast_lines.extend(cls.summarize_repo_file_ast(rel_path, ceilings, root_dir=root_dir))
        with open(final_file, "w", encoding="utf-8") as out_f:
            out_f.write(
                f"{sep}GEO ETL REPOSITORY TREE EXPORT\n"
                f"MODE: tree_only=True | all={include_all} | yaml={include_yaml} | incl={incl_lbl} | excl={excl_lbl}\n"
                f"MATCHED FILES: {len(selected_files)} ({skipped_count} excluded)\n"
                f"FORMAT: <filepath> [NL/MAXL!NEAR | def=N/MAX] (!NEAR >=85%) [READ_ONLY|READ_ONLY_PLAN|WRITE_COMMIT] [metadata/tags] — <summary> (+ 2-space indented AST class/def signatures)\n{sep}\n"
            )
            cls._write_section_header(out_f, "PROJECT DIRECTORY TREE")
            out_f.write("\n".join(ast_lines) + ("\n" if ast_lines else ""))

    @classmethod
    def run_export_codebase(
        cls: Any,
        version: Optional[str] = None,
        excl_str: str = "",
        include_yaml: bool = False,
        include_all: bool = False,
        inc_str: str = "",
        tree_only: bool = False,
        out_path: str = "",
        root_dir: Path = Path("."),
    ) -> Path:
        base_root = Path(root_dir)
        clean_ver = (version or "").strip()
        if clean_ver and not _VALID_EXPORT_VER_RE.match(clean_ver):
            raise ValueError(f"[TOOL-DEVEX-04] Invalid target documentation version or build_id: '{clean_ver}'.")
        ssot_dir = (
            (base_root / "docs" / clean_ver)
            if (clean_ver and _LEGACY_DOC_VER_RE.match(clean_ver) and (base_root / "docs" / clean_ver).is_dir())
            else resolve_ssot_dir(base_root)
        )
        ssot_sub = ssot_dir.name
        build_id = clean_ver if (clean_ver and _BUILD_ID_RE.match(clean_ver)) else resolve_current_build_id(base_root)
        sync_all_headers(root_dir=base_root, target_version=ssot_sub if _LEGACY_DOC_VER_RE.match(ssot_sub) else None)
        if out_path and out_path.strip():
            final_file = Path(out_path.strip())
        elif tree_only:
            final_file = base_root / "tmp/repo_tree.txt"
        else:
            final_file = base_root / f"tmp/export_geo-etl_full_{build_id}.txt"
        final_file.parent.mkdir(parents=True, exist_ok=True)

        selected_files, skipped_count = cls.collect_filtered_files(
            ssot_sub,
            inc_str=inc_str,
            excl_str=excl_str,
            include_yaml=include_yaml,
            include_all=include_all,
            root_dir=base_root,
        )
        if tree_only:
            cls._write_tree_only_bundle(
                final_file,
                build_id,
                selected_files,
                skipped_count,
                inc_str=inc_str,
                excl_str=excl_str,
                include_yaml=include_yaml,
                include_all=include_all,
                root_dir=base_root,
            )
            print(
                f"✅ Repository tree export completed ({len(selected_files)} files, "
                f"{skipped_count} excluded): {final_file.as_posix()}"
            )
            return final_file

        include_re = re.compile(
            r"\.(py|ini|sql|html|sh|yaml|j2|md|mk|csv)$"
            r"|^Dockerfile$|^Makefile$|^docker-compose\.yml$|^requirements\.txt$|^README\.md$"
        )

        with open(final_file, "w", encoding="utf-8") as out_f:
            cls._write_section_header(out_f, "SECTION 1: META-PROMPT")
            meta_file = base_root / "meta_prompt.yaml"
            if meta_file.is_file():
                meta_txt = meta_file.read_text(encoding="utf-8").strip()
                validate_file_header("meta_prompt.yaml", meta_txt)
                out_f.write(meta_txt)
            out_f.write("\n\n")

            cls._write_section_header(out_f, "SECTION 2: PROJECT DIRECTORY TREE")
            out_f.write("\n".join(selected_files) + "\n\n\n")

            cls._write_section_header(out_f, "SECTION 3: YAML CONTRACTS")
            yaml_prefix = f"docs/{ssot_sub}/yaml/"
            prompt_rel = f"docs/{ssot_sub}/prompt_initio.txt"
            yaml_files = [f for f in selected_files if f.startswith(yaml_prefix) and f.endswith(".yaml")]
            if yaml_files:
                for rel_yf in yaml_files:
                    yf_txt = (base_root / rel_yf).read_text(encoding="utf-8").rstrip()
                    validate_file_header(rel_yf, yf_txt)
                    out_f.write(f"\n\n{yf_txt}\n")
            else:
                out_f.write("\n# [LEAN EXPORT MODE] YAML Specifications omitted by default.\n")
            out_f.write("\n\n")

            cls._write_section_header(out_f, "SECTION 4: CODEBASE")
            for filepath in selected_files:
                if (
                    filepath.startswith("reg/")
                    or (filepath.startswith(yaml_prefix) and filepath.endswith(".yaml"))
                    or filepath in (prompt_rel, "meta_prompt.yaml")
                ):
                    continue
                if include_re.search(filepath):
                    f_txt = (base_root / filepath).read_text(encoding="utf-8").rstrip()
                    validate_file_header(filepath, f_txt)
                    out_f.write(f"\n\n{f_txt}\n")
            out_f.write("\n\n")

            cls._write_section_header(out_f, "SECTION 5: PROMPT INITIO")
            prompt_file = base_root / prompt_rel
            if prompt_file.is_file():
                p_txt = prompt_file.read_text(encoding="utf-8").strip()
                validate_file_header(prompt_rel, p_txt)
                out_f.write(p_txt)
            out_f.write("\n\n")
        print(f"✅ Physical export completed ({skipped_count} excluded): {final_file.as_posix()}")
        return final_file