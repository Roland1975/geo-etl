# tests/fixture_payloads.py
"""[BUILDER-ARCH-01] [BUILDER-DEVEX-01] Shared hermetic fixture payloads, mutation helpers, and DevEx tables."""

from contextlib import contextmanager
import json
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Tuple
import yaml

RELEASE_ID = "v1.03.01"
BUILD_ID = "b775-lot327.2"
CANONICAL_COMMON_FILES: Tuple[str, ...] = (
    "catalog/commercial_columns_cfg.csv", "catalog/commercial_portal_routing_cfg.csv",
    "catalog/commercial_territories_cfg.csv", "catalog/gtfs_sources_cfg.csv",
    "exports_meta/DATA_DICTIONARY.csv", "exports_meta/MASTER_CATALOG_AND_PRICING_MATRIX.md",
    "exports_meta/PORTAL_OFFERS_AND_PRICING_MATRIX.md", "exports_meta/PUBLISH_PLAYBOOK_DATARADE.md",
    "exports_meta/release_manifest.json", "exports_meta/s3_upload_manifest.json",
    "exports_meta/territory_boundaries.geojson", "legal/ATTRIBUTION_AND_LICENSES.txt",
    "legal/DIRECT_B2B_EULA_TEMPLATE.md", "legal/PRIVACY_GDPR_STATEMENT.md",
)
TERRITORY_SPECS: Tuple[Tuple[str, str, int, int, float], ...] = (
    ("benelux_fr_de_corridor", "Benelux & Border Regions", 14968592, 476200, 3200.5),
    ("be_national", "Belgium National", 6650000, 210000, 1450.2),
    ("lu_crossborder_basin", "Luxembourg & Greater Region", 1550000, 52000, 410.8),
    ("sample_brussels_uccle", "Brussels Uccle & Ixelles", 25000, 820, 14.5),
    ("sample_arlon_lux_border", "Arlon & Luxembourg Border", 48000, 1420, 22.1),
)
GTFS_OPERATORS: Tuple[str, ...] = (
    "STIB", "TEC", "De Lijn", "SNCB", "Mobiliteit_LU", "SNCF_OpenData",
    "Grand_Est", "Ilevia", "DKBUS", "STIBUS", "Transvilles", "OVapi_NL", "DELFI_DE",
)
LEGAL_DOCS: Dict[str, str] = {
    "ATTRIBUTION_AND_LICENSES.txt": "Overture CDLA-2.0 | OSM ODbL-1.0 | GTFS\n",
    "DIRECT_B2B_EULA_TEMPLATE.md": "# Direct B2B EULA\nPre-signed AWS S3 (s3://isfyou-geo-etl-commercial-eu-central-1, eu-central-1). Internal analytics allowed.\n",
    "PRIVACY_GDPR_STATEMENT.md": "# Privacy\n0 PII. GDPR-safe.\n",
}
PUBLIC_SVG_NAMES: Tuple[str, ...] = (
    "01_layers_res12.svg", "06_build_vs_buy.svg", "05_map_benelux_fr_de_corridor.svg",
    "05_map_be_national.svg", "05_map_lu_crossborder_basin.svg", "05_map_samples.svg",
    "05_map_scheldt_brabant_crossborder.svg",
)
MINI_PORTAL_SPECS: Tuple[Tuple[str, str, str, str, str, str], ...] = (
    ("sample_brussels_uccle", "free_sample", "FREE_SAMPLE", "dr_sample_brussels_free", "sample_01_address_grid_res12", ""),
    ("sample_arlon_lux_border", "free_sample", "FREE_SAMPLE", "dr_sample_arlon_lux_border", "sample_01_address_grid_res12", ""),
    ("benelux_fr_de_corridor", "public", "PRO_FULL", "dr_corridor_public", "pro_full_04_urban_poles_ref", "sample_arlon_lux_border/free_sample/FREE_SAMPLE/index.html#sql-sample_m6"),
    ("be_national", "public", "PRO_FULL", "dr_be_public", "pro_full_04_urban_poles_ref", "sample_brussels_uccle/free_sample/FREE_SAMPLE/index.html#sql-sample_m6"),
    ("lu_crossborder_basin", "public", "PRO_FULL", "dr_lu_cb_public", "pro_full_04_urban_poles_ref", "sample_arlon_lux_border/free_sample/FREE_SAMPLE/index.html#sql-sample_m6"),
)
REQUIRED_HARNESS_FILES: Tuple[str, ...] = (
    "Dockerfile", "requirements.txt", "mypy.ini", "pytest.ini", ".gitignore", ".dockerignore",
    "Makefile", "makefiles/00_helpers.mk", "makefiles/01_build.mk", "makefiles/02_publish.mk",
    "config/agent_harness_contract.yaml", "AGENTS.md", "meta_prompt.yaml",
    "docs/ssot/prompt_initio.txt", "docs/ssot/yaml/specs/00_document.yaml",
    *(f"docs/prompts/{p}_{m}.txt" for p in ("om", "inv", "run") for m in ("read", "plan", "write")),
)
EXPECTED_MAKE_TARGETS: Tuple[str, ...] = (
    "help", "mypy", "test", "check-q", "tree", "clean",
    "build-public", "build-datarade", "build-all", "audit-public", "publish-public",
)
REQUIRED_AGENTS_TOKENS: Tuple[str, ...] = (
    "build-public", "build-datarade", RELEASE_ID, BUILD_ID,
    "4d548e71ce4eb4da22831cea5fafb0e554376b0152ba21d57c94073f7ab11489",
    "29d25dc2ebd29e6621cb7d709cd3307d2e1c5fc83c8cfb7f795752ba2d72cee0",
    "~/.aws", "AWS_*", "docs/ssot/yaml/specs/", "[BUILDER-DEVEX-01]", "001..006", "orchestrator/",
)
REQUIRED_META_KEYS: Tuple[str, ...] = (
    "document", "ai_directives", "ast_symbol_tree_guide", "cli_investigation_routing",
    "ssot_governance", "paths", "agent_harness_contract",
)
OM_TEMPLATE_EXPECTED: Dict[str, Tuple[str, str]] = {
    "docs/prompts/om_read.txt": ("READ_ONLY", "FORBIDDEN"),
    "docs/prompts/om_plan.txt": ("READ_ONLY_PLAN", "FORBIDDEN"),
    "docs/prompts/om_write.txt": ("WRITE_COMMIT", "ALLOWED"),
}
_BASE_PH: Tuple[str, ...] = ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}")
PROMPT_PLACEHOLDERS: Dict[str, Tuple[str, ...]] = {
    "docs/prompts/inv_read.txt": (*_BASE_PH, "{REPORT_FILE}", "{DRAFT_CONTENT}"),
    "docs/prompts/inv_plan.txt": (*_BASE_PH, "{REPORT_FILE}", "{AUTO_PLAN_BLOCK}", "{DRAFT_CONTENT}"),
    "docs/prompts/inv_write.txt": (*_BASE_PH, "{DRAFT_CONTENT}"),
    "docs/prompts/run_read.txt": (*_BASE_PH, "{REPORT_FILE}"),
    "docs/prompts/run_plan.txt": (*_BASE_PH, "{REPORT_FILE}", "{AUTO_PLAN_BLOCK}"),
    "docs/prompts/run_write.txt": (*_BASE_PH, "{REPORT_FILE}"),
}
EXPECTED_GENERIC_OMS: Dict[str, Tuple[str, str, str]] = {
    "docs/missions/001_plan_medium_hygiene_ast_et_fractales.md": ("001", "READ_ONLY_PLAN", "om_plan"),
    "docs/missions/002_plan_high_mise_a_niveau_release_geo_etl.md": ("002", "READ_ONLY_PLAN", "om_plan"),
    "docs/missions/003_plan_medium_synchronisation_ssot_et_specs.md": ("003", "READ_ONLY_PLAN", "om_plan"),
    "docs/missions/004_read_medium_audit_ip_seo_et_liens_portail.md": ("004", "READ_ONLY", "om_read"),
    "docs/missions/005_plan_high_synchronisation_missions_generiques_module.md": ("005", "READ_ONLY_PLAN", "om_plan"),
    "docs/missions/006_plan_medium_tests_templates_et_ux_portails.md": ("006", "READ_ONLY_PLAN", "om_plan"),
}
EXPECTED_GUIDES: List[str] = [
    "docs/guides/GUIDE_DATARADE_EDITORIAL_KIT.md",
    "docs/guides/GUIDE_DEVEX_QA_AND_HARNESS.md",
    "docs/guides/GUIDE_PUBLIC_PORTAL.md",
]
REPO_TREE_FIXTURE_FILES: Dict[str, str] = {
    "data/batches/x.txt": "skip\n", "tmp/old.txt": "skip\n", "core/__pycache__/x.pyc": "skip\n",
    "core/near_mod.py": "class SampleBox:\n    def run(self) -> None:\n        pass\n\ndef helper() -> None:\n    pass\n" + "# x\n" * 292,
    "docs/ssot/yaml/specs/BUILDER_TEST_01.yaml": "# s\n" * 40,
    "tools/over_tool.py": "# o\n" * 251, "core/ok_mod.py": "# ok\n" * 10,
}


def build_territory_features() -> List[Dict[str, Any]]:
    """Build synthetic OGC:CRS84 GeoJSON feature list for canonical territories."""
    return [
        {
            "type": "Feature", "geometry": None,
            "properties": {
                "territory_slug": slug, "display_name": name, "res12_cells": r12,
                "res9_cells": r9, "res6_tiles": 42, "total_zstd_mb": mb,
                "bounds_caveat_note": "OGC:CRS84 boundary notice.",
            },
        }
        for slug, name, r12, r9, mb in TERRITORY_SPECS
    ]


def build_routing_csv() -> str:
    """Build canonical commercial_portal_routing_cfg.csv fixture content."""
    return "\n".join([
        "# commercial_portal_routing_cfg.csv",
        "route_id,territory_slug,sku_id,target_portal,exposure_mode,portal_title_template,portal_pricing_hint,sample_territory_slug,enabled",
        "dr_corridor_public,benelux_fr_de_corridor,PRO_FULL,datarade,PUBLIC_LISTING,Benelux & Border Regions (H3),Starts at EUR 19500 / yr,sample_arlon_lux_border,true",
        "dr_be_public,be_national,PRO_FULL,datarade,PUBLIC_LISTING,Belgium National (H3),Starts at EUR 13900 / yr,sample_brussels_uccle,true",
        "dr_lu_cb_public,lu_crossborder_basin,PRO_FULL,datarade,PUBLIC_LISTING,Luxembourg & Greater Region (H3),Starts at EUR 9900 / yr,sample_arlon_lux_border,true",
        "dr_be_v1_proptech,be_national,V1_PROPTECH_RESIDENTIAL,datarade,PRIVATE_OFFER,Belgium PropTech,On request,sample_brussels_uccle,true",
        "dr_sample_brussels_free,sample_brussels_uccle,FREE_SAMPLE,datarade,FREE_SAMPLE,Free Sample Brussels,EUR 0 / yr,sample_brussels_uccle,true",
        "dr_sample_arlon_lux_border,sample_arlon_lux_border,FREE_SAMPLE,datarade,FREE_SAMPLE,Free Sample Arlon-Lux,EUR 0 / yr,sample_arlon_lux_border,true",
        "sf_corridor_pro_full,benelux_fr_de_corridor,PRO_FULL,snowflake,PUBLIC_LISTING,Snowflake Corridor,On request,sample_arlon_lux_border,false",
    ]) + "\n"


def build_gtfs_csv() -> str:
    """Build canonical gtfs_sources_cfg.csv fixture content."""
    return "\n".join(["# gtfs_sources_cfg.csv", "operator_name,country_iso2,enabled", *(f"{op},BE,true" for op in GTFS_OPERATORS)]) + "\n"


def build_common_payloads(features: List[Dict[str, Any]], rm_text: str) -> Dict[str, str]:
    """Build the 14 canonical common bundle text payloads."""
    extra_feat = {"type": "Feature", "properties": {"territory_slug": "scheldt_brabant_crossborder", "display_name": "Scheldt Brabant"}, "geometry": None}
    common_gj = json.dumps({"type": "FeatureCollection", "crs_name": "OGC:CRS84", "features": [*features, extra_feat]})
    return {
        "catalog/commercial_columns_cfg.csv": "column_name,dtype\nh3_res12,INT64\n",
        "catalog/commercial_portal_routing_cfg.csv": build_routing_csv(),
        "catalog/commercial_territories_cfg.csv": "territory_slug,enabled\nbenelux_fr_de_corridor,true\n",
        "catalog/gtfs_sources_cfg.csv": build_gtfs_csv(),
        "exports_meta/DATA_DICTIONARY.csv": "col_name,block_id,pack_sku,tier_min,public_dtype,rollup_agg_rule,license_tag,qa_policy,unit,description,verticals_pipe\nh3_res12,B01,PRO_FULL,PRO_FULL,BIGINT,NONE,PUBLIC,STRICT,id,H3 cell,V1_PROPTECH_RESIDENTIAL\n",
        "exports_meta/MASTER_CATALOG_AND_PRICING_MATRIX.md": "# Master Catalog\n",
        "exports_meta/PORTAL_OFFERS_AND_PRICING_MATRIX.md": "# Portal Offers\n",
        "exports_meta/PUBLISH_PLAYBOOK_DATARADE.md": "# Datarade Playbook\n",
        "exports_meta/release_manifest.json": rm_text,
        "exports_meta/s3_upload_manifest.json": json.dumps({"release_id": RELEASE_ID, "files": []}),
        "exports_meta/territory_boundaries.geojson": common_gj,
        **{f"legal/{k}": v for k, v in LEGAL_DOCS.items()},
    }


def build_release_pin_doc(ssot_sha: str) -> Dict[str, Any]:
    """Build the canonical release.json pin document."""
    return {
        "schema_version": "release_pin_v1", "release_id": RELEASE_ID, "status": "RELEASE",
        "ssot_build_id": BUILD_ID, "origin_dag": "exports", "promotion_mode": "PATCH_EXPORTS",
        "change_reason": "Fix SVG basemap topo-parks and topo-roads resolution on OVERTURE Time Capsule",
        "common_export_rel": f"common/{RELEASE_ID}_{BUILD_ID}", "common_bundle_sha256": "",
        "ssot_snapshot_rel": f"ssot/{BUILD_ID}", "ssot_bundle_sha256": ssot_sha,
        "exports": {"symlink": "exports", "target_rel": f"runs/exports/EXP_{RELEASE_ID}"},
    }


def build_common_manifest(
    files_entries: List[Dict[str, Any]], total_bytes: int, bundle_sha: str,
    gtfs_count: int, active_ssot_sha: str, pin_doc: Dict[str, Any],
) -> Dict[str, Any]:
    """Build a sealed common_manifest.json dictionary synchronized with pin_doc."""
    manifest: Dict[str, Any] = {
        "schema_version": "common_release_v1", "release_id": RELEASE_ID, "build_id": BUILD_ID,
        "bundle_sha256": bundle_sha, "crs": "OGC:CRS84", "file_count": len(files_entries),
        "total_bytes": total_bytes, "files": files_entries, "catalog_summary": {"gtfs_operators_count": gtfs_count},
        "certification": {"baseline_toi": "benelux_fr_de", "exit_code": 0, "global_status": "PASS", "release_mode": "CERTIFIED_COMMERCIAL", "spec_id": "REG-EXP-04", "status": "PASS"},
        "pins_ref": {"pin_dir_rel": f"pins/{RELEASE_ID}", "release_id": RELEASE_ID, "release_manifest_rel": f"pins/{RELEASE_ID}/release.json"},
        "ssot_ref": {"build_id": BUILD_ID, "bundle_sha256": active_ssot_sha, "file_count": 1, "snapshot_rel": f"ssot/{BUILD_ID}", "status": "published"},
    }
    for add_key in ("origin_dag", "change_reason", "promotion_mode"):
        if add_key in pin_doc:
            manifest[add_key] = pin_doc[add_key]
    return manifest


def write_mini_portals(datarade: Path) -> None:
    """Write synthetic public and free-sample mini-portals with QA reports and assets."""
    crumb = '<nav class="breadcrumb" aria-label="Breadcrumb"><a href="../../../index.html">Catalog</a>/<a href="../../index.html">Territory</a>/<a href="../index.html">Section</a></nav>'
    for t_slug, kind, sku, route_id, tbl, cross_ref in MINI_PORTAL_SPECS:
        p_dir, d_dir = datarade / "docs/portal" / t_slug / kind / sku, datarade / "data" / kind / t_slug / sku
        p_dir.mkdir(parents=True, exist_ok=True)
        d_dir.mkdir(parents=True, exist_ok=True)
        (d_dir / f"{tbl}.txt").write_text("QA AUDIT PASS (OGC:CRS84)\n", encoding="utf-8")
        (d_dir / f"{tbl}.parquet").write_bytes(b"PAR1MOCK")
        for suffix in ("m1", "m1_alt"):
            (datarade / "docs/portal/assets" / f"{route_id}_{suffix}.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 560"></svg>\n', encoding="utf-8")
        (datarade / "docs/portal/assets" / f"{route_id}_m1.png").write_bytes(b"\x89PNG\r\n\x1a\nMOCKPNG")
        qa_href = f"../../../../../data/{kind}/{t_slug}/{sku}/{tbl}.txt"
        cross_html = f'<a class="tbl-link" href="../../../{cross_ref}">M6</a>' if cross_ref else ""
        (p_dir / "index.html").write_text(
            f'<!DOCTYPE html><html lang="en"><head><link rel="stylesheet" href="../../../style.css"></head><body>'
            f'{crumb}<a href="../../../../../legal/DIRECT_B2B_EULA_TEMPLATE.md">EULA</a><a href="{tbl}.html">Table</a><a href="{qa_href}">QA</a>'
            f'<a href="../../../index.html">Root</a><a href="../../index.html">Catalog</a><a href="../index.html">Parent</a>'
            f'<img src="../../../assets/{route_id}_m1.svg" alt="M1"><img src="../../../assets/{route_id}_m1_alt.svg" alt="M1Alt">'
            f'<script src="../../../interactive_map.js" defer></script></body></html>\n', encoding="utf-8",
        )
        (p_dir / f"{tbl}.html").write_text(
            f'<!DOCTYPE html><html lang="en"><head><link rel="stylesheet" href="../../../style.css"></head><body>'
            f'{crumb}<a href="{qa_href}">QA</a>{cross_html}<a href="index.html">Back</a></body></html>\n', encoding="utf-8",
        )


@contextmanager
def mutated_text(path: Path, content: str) -> Iterator[None]:
    """Temporarily replace a UTF-8 text file and restore its original content."""
    orig = path.read_text(encoding="utf-8")
    path.write_text(content, encoding="utf-8")
    try:
        yield
    finally:
        path.write_text(orig, encoding="utf-8")


@contextmanager
def mutated_json(path: Path, mutator: Callable[[Dict[str, Any]], Any]) -> Iterator[None]:
    """Temporarily mutate a JSON object file and restore its original content."""
    doc: Dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    mutator(doc)
    with mutated_text(path, json.dumps(doc)):
        yield


@contextmanager
def mutated_yaml(path: Path, mutator: Callable[[Dict[str, Any]], Any]) -> Iterator[None]:
    """Temporarily mutate a YAML mapping file and restore its original content."""
    doc: Dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    mutator(doc)
    with mutated_text(path, yaml.safe_dump(doc)):
        yield
