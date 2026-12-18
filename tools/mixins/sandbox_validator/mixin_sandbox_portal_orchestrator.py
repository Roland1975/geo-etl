# tools/mixins/sandbox_validator/mixin_sandbox_portal_orchestrator.py

import csv
from pathlib import Path
import re
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple
import xml.etree.ElementTree as ET

from core.utils.config.exports_catalog_loader import FORBIDDEN_INTERNAL_COL_PATTERNS

PORTAL_ORDER: Tuple[str, ...] = ("snowflake", "datarade", "databricks", "carto")
TEST_GUIDE_REF: str = "docs/guides/qa_and_exports/geo_sandbox_test_guide.md"
INTERNAL_QA_NOTEBOOK_REL: str = "reports/qa_notebooks/executive_demo.ipynb"
PORTAL_SQL_TARGETS: Dict[str, Tuple[Tuple[str, str], ...]] = {
    "snowflake": (("snowflake_ddl_and_views.sql", "snowflake"), ("snowflake_usage_examples.sql", "snowflake")),
    "datarade": (),
    "databricks": (("databricks_views_v1_v6.sql", "databricks"),),
    "carto": (("carto_workflows_join.sql", "bigquery"),),
}
PORTAL_CLIENT_NOTEBOOKS: Dict[str, Tuple[str, ...]] = {
    "snowflake": ("quickstart_snowflake.ipynb",), "datarade": (),
    "databricks": ("quickstart_databricks.ipynb",), "carto": (),
}
_COMMON_KIT_FILES: Tuple[str, ...] = (
    "docs/DATA_DICTIONARY.csv", "docs/CHANGELOG.md", "docs/PORTAL_OFFERS_AND_PRICING_MATRIX.md",
    "legal/ATTRIBUTION_AND_LICENSES.txt", "legal/PRIVACY_GDPR_STATEMENT.md",
    "manifests/territory_boundaries.geojson", "manifests/release_manifest.json",
)
PORTAL_REQUIRED_KIT_FILES: Dict[str, Tuple[str, ...]] = {
    "snowflake": (*_COMMON_KIT_FILES, "docs/PUBLISH_PLAYBOOK_SNOWFLAKE.md", "docs/LISTING_SNOWFLAKE.md", "legal/CUSTOM_EULA_SNOWFLAKE.md", "sql/snowflake_ddl_and_views.sql", "sql/snowflake_usage_examples.sql", "notebooks/quickstart_snowflake.ipynb", "reports/coverage_map_snowflake.svg"),
    "datarade": (*_COMMON_KIT_FILES, "docs/PUBLISH_PLAYBOOK_DATARADE.md", "docs/LISTING_DATARADE.md", "docs/BUSINESS_USE_CASES_AND_SQL.md", "docs/datarade_business_sql_templates.yaml", "legal/DIRECT_B2B_EULA_TEMPLATE.md", "reports/coverage_map_datarade.svg", "manifests/s3_upload_manifest.json", "docs/portal/index.html", "docs/portal/style.css"),
    "databricks": (*_COMMON_KIT_FILES, "docs/PUBLISH_PLAYBOOK_DATABRICKS.md", "docs/README_DATABRICKS.md", "legal/CUSTOM_EULA_DATABRICKS.md", "manifests/delta_sharing_config.json", "sql/databricks_views_v1_v6.sql", "notebooks/quickstart_databricks.ipynb", "reports/coverage_map_databricks.svg"),
    "carto": (*_COMMON_KIT_FILES, "docs/PUBLISH_PLAYBOOK_CARTO.md", "docs/LISTING_CARTO.md", "legal/EULA_CARTO_SPATIAL.md", "sql/carto_workflows_join.sql", "reports/coverage_map_carto.svg"),
}
PORTAL_EXCLUSIVE_FILENAMES: Dict[str, FrozenSet[str]] = {
    "snowflake": frozenset({"PUBLISH_PLAYBOOK_SNOWFLAKE.md", "LISTING_SNOWFLAKE.md", "CUSTOM_EULA_SNOWFLAKE.md", "snowflake_ddl_and_views.sql", "snowflake_usage_examples.sql", "quickstart_snowflake.ipynb", "coverage_map_snowflake.svg"}),
    "datarade": frozenset({"PUBLISH_PLAYBOOK_DATARADE.md", "LISTING_DATARADE.md", "BUSINESS_USE_CASES_AND_SQL.md", "datarade_business_sql_templates.yaml", "DIRECT_B2B_EULA_TEMPLATE.md", "coverage_map_datarade.svg"}),
    "databricks": frozenset({"PUBLISH_PLAYBOOK_DATABRICKS.md", "README_DATABRICKS.md", "CUSTOM_EULA_DATABRICKS.md", "delta_sharing_config.json", "databricks_views_v1_v6.sql", "quickstart_databricks.ipynb", "coverage_map_databricks.svg"}),
    "carto": frozenset({"PUBLISH_PLAYBOOK_CARTO.md", "LISTING_CARTO.md", "EULA_CARTO_SPATIAL.md", "carto_workflows_join.sql", "coverage_map_carto.svg"}),
}
_TEXT_SCAN_EXTS: FrozenSet[str] = frozenset({".md", ".txt", ".csv", ".json", ".geojson", ".sql", ".ipynb", ".svg", ".html", ".css", ".yaml"})
_BANNED_CRS_RE, _UCCLE_LEAK_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE), re.compile(r"uccle_churchill", re.IGNORECASE)
_DR_DICT_COLS: Tuple[str, ...] = ("col_name", "block_id", "pack_sku", "tier_min", "verticals_pipe", "public_dtype", "rollup_agg_rule", "license_tag", "qa_policy", "unit", "description")


class SandboxPortalOrchestratorMixin:
    """[REG-EXP-04] [GLOBAL-ARC-10] [GLOBAL-ARC-27] Per-portal orchestration, sealing/hygiene leak guards, internal QA & command inventory."""

    @classmethod
    def resolve_portals(cls: Any, portals_arg: Optional[str]) -> List[str]:
        """Parses and validates --portals selection against PORTAL_ORDER (Fail-Fast on unknown or empty selection)."""
        if not portals_arg: return ["datarade"]
        if portals_arg.strip().lower() == "all": return list(PORTAL_ORDER)
        selected: List[str] = []
        for raw_tok in portals_arg.split(","):
            tok = raw_tok.strip().lower()
            if not tok:
                continue
            if tok == "all":
                return list(PORTAL_ORDER)
            if tok not in PORTAL_ORDER:
                raise ValueError(f"[REG-EXP-04] Unknown sandbox portal '{tok}'. Allowed: {', '.join(PORTAL_ORDER)}, all.")
            if tok not in selected:
                selected.append(tok)
        if not selected:
            raise ValueError("[REG-EXP-04] Empty sandbox portals selection.")
        return selected

    @classmethod
    def validate_portal_hygiene_and_sealing(
        cls: Any, release_dir: Path, portal: str, root_manifest: Mapping[str, Any], portal_manifest: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """Enforces inter-portal sealing, zero banned internal columns, zero uccle_churchill leak in COMMERCIAL mode, zero legacy CRS & XML validity."""
        if portal not in PORTAL_ORDER:
            raise ValueError(f"[REG-EXP-04] Unsupported portal '{portal}'.")
        portal_dir = Path(release_dir) / portal
        if not portal_dir.is_dir():
            raise FileNotFoundError(f"[REG-EXP-04] Missing sealed portal kit directory: {portal_dir.as_posix()}")
        if str(portal_manifest.get("portal", "")).strip().lower() != portal:
            raise ValueError(f"[REG-EXP-04] Portal manifest mismatch in '{portal}': found portal={portal_manifest.get('portal')!r}.")
        release_mode = str(portal_manifest.get("release_mode") or root_manifest.get("release_mode") or "").strip().upper()
        errs: List[str] = [f"missing_required:{rel}" for rel in PORTAL_REQUIRED_KIT_FILES[portal] if not (portal_dir / rel).is_file()]
        if not (portal_dir / "data").is_dir() or not any(p.is_file() for p in (portal_dir / "data").rglob("*")):
            errs.append("missing_autonomous_data_dir")
        if (Path(release_dir) / "data").exists():
            errs.append("forbidden_shared_data_dir")
        if portal == "datarade" and ((portal_dir / "docs" / "business_sql").exists() or (portal_dir / "docs" / "business_sql").is_symlink()):
            errs.append("forbidden_legacy_business_sql_dir:docs/business_sql")
        if portal == "datarade" and ((portal_dir / "docs" / "portal" / "routes").exists() or (portal_dir / "docs" / "portal" / "routes").is_symlink()):
            errs.append("forbidden_legacy_portal_routes_dir:docs/portal/routes")
        other_names = set().union(*(PORTAL_EXCLUSIVE_FILENAMES[p] for p in PORTAL_ORDER if p != portal)) | {"executive_demo.ipynb"}
        files_scanned, svgs_xml_checked = 0, 0
        for fp in sorted(p for p in portal_dir.rglob("*") if p.is_file()):
            rel = fp.relative_to(portal_dir).as_posix()
            if fp.name in other_names:
                errs.append(f"cross_portal_leak:{rel}")
            if portal == "datarade" and rel.startswith("sql/"):
                errs.append(f"forbidden_sql_dir:{rel}")
            if portal in ("datarade", "carto") and rel.startswith("notebooks/"):
                errs.append(f"forbidden_notebooks_dir:{rel}")
            if rel.startswith("assets/") and fp.name.startswith(("05a_", "05b_", "05c_")):
                errs.append(f"legacy_05_asset:{rel}")
            if fp.suffix.lower() in _TEXT_SCAN_EXTS:
                raw = fp.read_text(encoding="utf-8")
                files_scanned += 1
                if _BANNED_CRS_RE.search(raw):
                    errs.append(f"banned_crs:{rel}")
                if release_mode == "COMMERCIAL" and _UCCLE_LEAK_RE.search(raw):
                    errs.append(f"uccle_churchill_leak:{rel}")
                if fp.suffix.lower() == ".svg":
                    svgs_xml_checked += 1
                    if "paint-order" in raw.lower():
                        errs.append(f"svg_banned_paint_order:{rel}")
                    try:
                        svg_root = ET.fromstring(raw)
                    except ET.ParseError as exc:
                        errs.append(f"invalid_svg_xml:{rel}:{exc}")
                    else:
                        n_txt = sum(1 for el in svg_root.iter() if (el.tag == "text" or el.tag.endswith("}text")) and "".join(el.itertext()).strip())
                        if n_txt < 4:
                            errs.append(f"svg_insufficient_text:{rel}:{n_txt}")
        sample_set = {str(s) for s in portal_manifest.get("sample_territories", ())}
        req_maps = ["assets/05_map_samples.svg", *(f"assets/05_map_{s}.svg" for s in portal_manifest.get("routed_territories", ()) if str(s) not in sample_set)]
        errs.extend(f"missing_territory_map:{rel_m}" for rel_m in req_maps if not (portal_dir / rel_m).is_file())
        req_fmts = {str(f).strip() for f in portal_manifest.get("required_formats", ())}
        has_res8_fmt = any(f.endswith("_res8") for f in req_fmts)
        for entry in portal_manifest.get("files", ()):
            ep = str(entry.get("path", "")).strip() if isinstance(entry, Mapping) else ""
            if ep.startswith("../") or ep.startswith("/") or "/../" in ep:
                errs.append(f"external_data_ref:{ep}")
            if "rollup_res8" in ep or "rollup_geo_res8" in ep or "neighborhood_res8" in ep:
                ok_r8 = (ep.endswith(".geoparquet") and "geoparquet_res8" in req_fmts) or (ep.endswith(".gpkg") and "gpkg_res8" in req_fmts) or (ep.endswith(".csv.gz") and "csv_res8" in req_fmts) or (ep.endswith(".parquet") and has_res8_fmt)
                if not ok_r8:
                    errs.append(f"unrouted_rollup_res8:{ep}")
        dd_path, dict_cols = portal_dir / "docs" / "DATA_DICTIONARY.csv", []
        if dd_path.is_file():
            with dd_path.open("r", encoding="utf-8", newline="") as fh:
                rdr = csv.DictReader(fh); fnames, dd_rows = tuple(rdr.fieldnames or ()), list(rdr)
            dict_cols = [str(r["col_name"]).strip() for r in dd_rows if r.get("col_name")]
            if not dict_cols: errs.append("empty_data_dictionary")
            errs.extend(f"banned_internal_col:{c}" for r in dd_rows if (c := str(r["col_name"]).strip()) and not (c == "geometry" and "block_id" in r and str(r["block_id"]).strip() == "ROLLUP_BI") and any(pat.search(c) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS))
            if portal == "datarade":
                missing_h = sorted(set(_DR_DICT_COLS) - set(fnames))
                if missing_h: errs.append(f"missing_dict_columns:{missing_h}")
                else:
                    r9_cols = set()
                    for r in dd_rows:
                        col, pk = str(r["col_name"]).strip(), str(r["pack_sku"]).strip()
                        if not str(r["unit"]).strip() or not str(r["description"]).strip(): errs.append(f"empty_dict_unit_or_desc:{col}")
                        if pk.startswith("pack_"): errs.append(f"internal_pack_sku_in_dict:{col}:{pk}")
                        if pk == "06_neighborhood_res9": r9_cols.add(col)
                    if len(r9_cols) != 31: errs.append(f"incomplete_res9_dictionary:{len(r9_cols)}/31")
        if errs:
            raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Portal '{portal}' hygiene/sealing failed ({len(errs)} issues): {errs[:8]}")
        return {
            "status": "PASS", "portal": portal, "release_mode": release_mode,
            "files_scanned": files_scanned, "svgs_xml_checked": svgs_xml_checked, "dict_columns_checked": len(dict_cols),
        }

    @classmethod
    def build_command_inventory(
        cls: Any, release_dir: Path, out_dir: Path, portals: Sequence[str], gates: Sequence[str],
        sample_only: bool, skip_spark: bool, notebook_timeout_sec: int,
    ) -> Dict[str, str]:
        """Builds the exhaustive reproducible command inventory (make, docker compose, docker run, validator CLI)."""
        rel_p, out_p = Path(release_dir), Path(out_dir)
        portals_val = "all" if tuple(portals) == PORTAL_ORDER else ",".join(portals)
        gates_val = ",".join(gates)
        flags = (["--sample-only"] if sample_only else []) + (["--skip-spark"] if skip_spark else []) + ["--notebook-timeout-sec", str(int(notebook_timeout_sec))]
        flag_str = " " + " ".join(flags)
        mk_ref = f"run={rel_p.parent.name}" if rel_p.name.startswith("release_") else f"release_dir={rel_p.as_posix()}"
        return {
            "make_sandbox_build": "make sandbox-build",
            "make_sandbox_validate": f"make sandbox-validate {mk_ref} portals={portals_val} gates={gates_val} sample_only={1 if sample_only else 0} timeout={int(notebook_timeout_sec)}",
            "docker_compose_cmd": f"docker compose --profile sandbox run --rm --network none --user 1000:1000 geo-sandbox --release-dir {rel_p.as_posix()} --out-dir /sandbox_out --report-path /sandbox_out/sandbox_validation_report.json --portals {portals_val} --gates {gates_val}{flag_str}",
            "docker_run_cmd": f"docker run --rm --network none --hostname localhost --user 1000:1000 --memory 8g --cpus 8 -e HOME=/tmp -e PYTHONPATH=/app -e SPARK_LOCAL_IP=127.0.0.1 -e SPARK_DRIVER_MEMORY=4g -v /app:/app:ro -v {out_p.as_posix()}:/sandbox_out:rw geo-etl-sandbox:latest --release-dir {rel_p.as_posix()} --out-dir /sandbox_out --report-path /sandbox_out/sandbox_validation_report.json --portals {portals_val} --gates {gates_val}{flag_str}",
            "validator_cli_cmd": f"python3 -m tools.sandbox_validator --release-dir {rel_p.as_posix()} --out-dir {out_p.as_posix()} --portals {portals_val} --gates {gates_val}{flag_str}",
        }

    def run_internal_qa_suite(
        self: Any, release_dir: Path, out_dir: Path, root_manifest: Mapping[str, Any], active_gates: Sequence[str], notebook_timeout_sec: int,
    ) -> Dict[str, Any]:
        """Validates root hygiene, commercial_lots_map.svg XML/PNG rasterization and executive_demo.ipynb under _internal_qa/."""
        rel_p, qa_out = Path(release_dir), Path(out_dir) / "_internal_qa"
        qa_out.mkdir(parents=True, exist_ok=True)
        release_mode = str(root_manifest.get("release_mode") or "").strip().upper()
        root_mf, root_svg = rel_p / "manifests" / "release_manifest.json", rel_p / "reports" / "commercial_lots_map.svg"
        for req_p in (root_mf, root_svg):
            if not req_p.is_file():
                raise FileNotFoundError(f"[REG-EXP-04] Missing internal QA root artifact: {req_p.as_posix()}")
            raw = req_p.read_text(encoding="utf-8")
            if _BANNED_CRS_RE.search(raw):
                raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Banned legacy CRS in root artifact: {req_p.name}")
            if release_mode == "COMMERCIAL" and _UCCLE_LEAK_RE.search(raw):
                raise ValueError(f"[REG-EXP-04] Forbidden 'uccle_churchill' token in COMMERCIAL root artifact: {req_p.name}")
            if req_p.suffix.lower() == ".svg":
                try:
                    svg_root = ET.fromstring(raw)
                except ET.ParseError as exc:
                    raise ValueError(f"[REG-EXP-04] Invalid XML in root SVG '{req_p.name}': {exc}") from exc
                n_txt = sum(1 for el in svg_root.iter() if (el.tag == "text" or el.tag.endswith("}text")) and "".join(el.itertext()).strip())
                if n_txt < 4:
                    raise ValueError(f"[REG-EXP-04] Root SVG '{req_p.name}' has fewer than 4 non-empty <text> elements (got {n_txt}).")
        qa_gates: Dict[str, Any] = {"hygiene": {"status": "PASS", "release_mode": release_mode, "files_checked": 2, "svg_xml_valid": True}}
        if "3" in active_gates:
            qa_gates["3"] = self.validate_notebooks_headless(rel_p, qa_out, timeout_sec=notebook_timeout_sec, notebook_paths=[rel_p / INTERNAL_QA_NOTEBOOK_REL])
        if "5" in active_gates:
            qa_gates["5"] = self.rasterize_and_validate_svg_assets(rel_p, qa_out, svg_targets=[(root_svg, qa_out / "reports" / "commercial_lots_map.png")])
        return {"status": "PASS", "out_dir": qa_out.as_posix(), "gates": qa_gates}
