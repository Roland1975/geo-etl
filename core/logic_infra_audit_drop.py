# core/logic_infra_audit_drop.py

import csv
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
import duckdb
import pyarrow as pa

from core.base_processor import BaseProcessor
from core.mixins.infra_audit_drop import InfraAuditDropChecksMixin, InfraAuditDropReportMixin
from core.utils.config.ssot_footprint_resolver import resolve_toi_context
from core.utils.dag.infra_country_guard import (
    check_toi_profile_geometry_inclusion,
    resolve_compiled_artifact_operators,
    resolve_expected_gtfs_operators,
)
from tools.mixins.prepare_infra_sources.mixin_infra_sources_osm import InfraSourcesOsmMixin

logger = logging.getLogger(__name__)

_AUDIT_DROP_ARROW_SCHEMA = pa.schema([
    ("check_scope", pa.string()),
    ("item_key", pa.string()),
    ("country_iso2", pa.string()),
    ("status", pa.string()),
    ("action_plan", pa.string()),
    ("target_gtfs_bundle_hash", pa.string()),
    ("target_tiles_hash", pa.string()),
    ("size_bytes", pa.int64()),
    ("details", pa.string()),
])


class InfraAuditDropProcessor(InfraAuditDropReportMixin, InfraAuditDropChecksMixin, BaseProcessor):
    """[GLOBAL-ARC-52] [GLOBAL-ARC-32] [GLOBAL-ARC-31] [TOOL-AUDIT-00] Read-only pre-flight auditor for monthly INFRA raw drops."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=False)

    def audit_toi_profile_coverage(
        self,
        profile_spec: Dict[str, Any],
        gtfs_hash: str,
        tiles_hash: str,
        active_gtfs_hash: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """[GLOBAL-ARC-52] [GLOBAL-ARC-32] [GLOBAL-DEF-TOI] Audits TOI geometry inclusion & 100% enabled GTFS operator exhaustiveness."""
        pid = str(profile_spec["profile_id"])
        expected_ops = resolve_expected_gtfs_operators(self.config)
        compiled_ops = resolve_compiled_artifact_operators(
            self.config, manifest=None, cache_info={"gtfs_bundle_hash": gtfs_hash},
        )
        if (
            compiled_ops is None
            and active_gtfs_hash not in (None, "", "NONE", "UNAVAILABLE")
            and active_gtfs_hash != gtfs_hash
        ):
            compiled_ops = resolve_compiled_artifact_operators(
                self.config, manifest=None, cache_info={"gtfs_bundle_hash": str(active_gtfs_hash)},
            )
        missing_ops = sorted(expected_ops - compiled_ops) if compiled_ops is not None else []
        csv_path = Path(str(self.config["global.perimeters_toi_cfg_csv"]).strip().strip('"').strip("'"))
        lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        toi_specs: List[Dict[str, Any]] = []
        for raw in csv.DictReader(lines):
            if raw["enabled"].strip().lower() != "true":
                continue
            spec = resolve_toi_context(self.config, toi_slug=raw["toi_slug"].strip(), require_enabled=False)
            if spec is not None:
                toi_specs.append(spec)
        toi_specs.sort(key=lambda s: (int(s["scale_order"]), str(s["toi_slug"])))
        rows: List[Dict[str, Any]] = []
        comp_txt = f"{len(compiled_ops)}/{len(expected_ops)}" if compiled_ops is not None else "NONE"
        miss_txt = ",".join(missing_ops) if missing_ops else "NONE"
        for spec in toi_specs:
            slug, scale_order = str(spec["toi_slug"]), int(spec["scale_order"])
            geom = check_toi_profile_geometry_inclusion(self.config, toi_slug=slug, profile_id=pid)
            status = "FAIL" if not geom["ok"] else ("WARN" if missing_ops else "OK")
            action_plan = "FIX_PROFILE_GEOMETRY_COVERAGE" if not geom["ok"] else ("REBUILD_GTFS_BUNDLE" if missing_ops else "COVERED")
            geom_txt = "OK" if geom["ok"] else ",".join(geom["failures"])
            details = (
                f"geom={geom_txt} poly={geom['prune_polygon_scope']} "
                f"expected_ops={len(expected_ops)} compiled_ops={comp_txt} missing_ops={miss_txt}"
            )
            rows.append({
                "check_scope": "toi_infra_coverage",
                "item_key": f"S{scale_order}:{slug}@{pid}",
                "country_iso2": str(spec["default_country_iso2"]),
                "status": status,
                "action_plan": action_plan,
                "target_gtfs_bundle_hash": gtfs_hash,
                "target_tiles_hash": tiles_hash,
                "size_bytes": len(expected_ops),
                "details": details,
            })
        return rows

    def run_audit_drop(
        self,
        drop_override: Optional[str] = None,
        profile_override: Optional[str] = None,
    ) -> Dict[str, Any]:
        resolved_drop = (
            drop_override.strip()
            if (drop_override is not None and drop_override.strip())
            else str(self.config["global.active_infra_drop"]).strip().strip('"').strip("'")
        )
        drops_dir = Path(str(self.config["global.infra_raw_drops_dir"]).strip().strip('"').strip("'"))
        target_bbox = [float(x) for x in self.config["global.overture_datalake_bbox"]]
        validated = InfraSourcesOsmMixin.validate_drop_naming(drops_dir / resolved_drop)

        osm_csv = Path(str(self.config["global.osm_sources_cfg_csv"]).strip().strip('"').strip("'"))
        gtfs_csv = Path(str(self.config["global.gtfs_sources_cfg_csv"]).strip().strip('"').strip("'"))
        osm_lines = [ln for ln in osm_csv.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        gtfs_lines = [ln for ln in gtfs_csv.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        osm_cfg_rows = list(csv.DictReader(osm_lines))
        gtfs_cfg_rows = list(csv.DictReader(gtfs_lines))

        all_rows: List[Dict[str, Any]] = []
        osm_rows, pbf_sha, osm_countries = self.audit_drop_osm_pbfs(validated["osm"], target_bbox, osm_cfg_rows)
        gtfs_rows, gtfs_sha, gtfs_countries = self.audit_drop_gtfs_zips(validated["gtfs"], resolved_drop, gtfs_cfg_rows)
        cov_rows = self.audit_five_country_coverage(osm_countries, gtfs_countries)
        all_rows.extend(osm_rows)
        all_rows.extend(gtfs_rows)
        all_rows.extend(cov_rows)

        target_profiles = self.resolve_target_audit_profiles(self.config, profile_override=profile_override)
        prep_rows, prepared_up_to_date = self.audit_prepared_state(self.config, resolved_drop, pbf_sha, gtfs_sha)
        all_rows.extend(prep_rows)

        toi_tiles_cache: Dict[str, List[str]] = {}
        profiles_meta: List[Dict[str, Any]] = []
        for prof_spec in target_profiles:
            prof_rows, meta = self.simulate_profile_fingerprints_and_stages(
                self.config, resolved_drop, prof_spec, prepared_up_to_date,
            )
            cresc_rows = self.audit_h3_res6_crescendo_plan(
                self.config,
                str(meta["profile_id"]),
                str(meta["gtfs_bundle_hash"]),
                str(meta["tiles_hash"]),
                str(meta["active_tiles_hash"]),
                toi_tiles_cache,
            )
            toi_cov_rows = self.audit_toi_profile_coverage(
                prof_spec,
                str(meta["gtfs_bundle_hash"]),
                str(meta["tiles_hash"]),
                active_gtfs_hash=str(meta["active_gtfs_hash"]),
            )
            all_rows.extend(prof_rows)
            all_rows.extend(cresc_rows)
            all_rows.extend(toi_cov_rows)
            profiles_meta.append(meta)

        ok_count = sum(1 for r in all_rows if r["status"] == "OK")
        warn_count = sum(1 for r in all_rows if r["status"] == "WARN")
        fail_count = sum(1 for r in all_rows if r["status"] == "FAIL")
        summary: Dict[str, Any] = {
            "drop_id": resolved_drop,
            "prepared_up_to_date": prepared_up_to_date,
            "profiles": [str(p["profile_id"]) for p in target_profiles],
            "profiles_meta": profiles_meta,
            "ok_count": ok_count,
            "warn_count": warn_count,
            "fail_count": fail_count,
            "rows": all_rows,
        }
        summary["report_text"] = self.format_infra_audit_ascii_report(summary, out_dir=None)
        return summary

    def process_audit_drop(
        self,
        run_dir: Path,
        out_dir: Path,
        table_name: str = "tmp_infra_audit_drop_report",
    ) -> Dict[str, Any]:
        _ = run_dir
        summary = self.run_audit_drop()
        arrow_tbl = pa.Table.from_pylist(summary["rows"], schema=_AUDIT_DROP_ARROW_SCHEMA)
        self.conn.register("_v_infra_audit_drop_arrow", arrow_tbl)
        try:
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE {table_name} AS "
                "SELECT check_scope, item_key, country_iso2, status, action_plan, "
                "target_gtfs_bundle_hash, target_tiles_hash, size_bytes, details "
                "FROM _v_infra_audit_drop_arrow"
            )
        finally:
            self.conn.unregister("_v_infra_audit_drop_arrow")
        if bool(self.config["infra_audit_drop.export_ascii_reports"]):
            self.format_infra_audit_ascii_report(summary, out_dir=out_dir)
        logger.info(
            f"[GLOBAL-ARC-52] [GLOBAL-ARC-32] infra_audit_drop drop='{summary['drop_id']}' "
            f"OK={summary['ok_count']} WARN={summary['warn_count']} FAIL={summary['fail_count']}"
        )
        return summary
