# tools/mixins/capsule_widget/mixin_widget_rules.py

import csv
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from core.utils.dag.infra_pillars_guard import resolve_overture_v3_routing_path
from core.utils.utils_dag_routing import get_stage_dir_name

_WIDGET_CFG_CSVS: Tuple[str, ...] = (
    "street_lexical_rules_cfg.csv",
    "brands_affluence_cfg.csv",
    "targets_0d_hygiene_cfg.csv",
    "building_3d_rules_cfg.csv",
    "facade_snapping_cfg.csv",
)


class WidgetRulesExplorerMixin:
    """
    [TOOL-DEVEX-06] Loads the 5 business-rule *_cfg.csv catalogs (capsule snapshot with SSOT fallback)
    and correlates them with pre-aggregated capsule reports/audit_*.parquet counters.
    """

    def load_cfg_rules_catalog(self: Any, run_dir: Path) -> Dict[str, List[Dict[str, str]]]:
        """1. Reads the 5 *_cfg.csv files from <run_dir>/csv/ with fallback to config/csv/."""
        catalog: Dict[str, List[Dict[str, str]]] = {}
        for fname in _WIDGET_CFG_CSVS:
            cand = run_dir / "csv" / fname
            path = cand if cand.is_file() else (self.root_dir / "config/csv" / fname)
            rows: List[Dict[str, str]] = []
            if path.is_file():
                lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
                if lines:
                    reader = csv.DictReader(lines)
                    for row in reader:
                        rows.append({str(k).strip(): str(v or "").strip() for k, v in row.items() if k is not None})
            catalog[fname] = rows
        return catalog

    def load_capsule_audit_counters(self: Any, conn: Any, run_dir: Path) -> Dict[str, List[Dict[str, Any]]]:
        """2. Reads pre-aggregated reports/audit_*.parquet tables authorized by [META-PARQUET-METADATA-ONLY]."""
        audit_specs: Tuple[Tuple[str, str, str], ...] = (
            ("poi_brands", "build_daas_index_res12", "reports/audit_poi_brands_inventory.parquet"),
            ("bosa_3d", "build_daas_index_res12", "reports/audit_bosa_3d_cascade.parquet"),
            ("targets_0d", "prep_targets_0d_point", "reports/audit_targets_0d_point.parquet"),
            ("gtfs_layer", "enrich_gtfs_layer_res12", "reports/audit_gtfs_layer_res12.parquet"),
        )
        legacy_globs: Tuple[Tuple[str, str, Optional[str]], ...] = (
            ("road_topo", "*build_road_magnets_res12/reports/audit_road_magnets_topo.parquet", None),
            ("division_lookup", "*build_road_magnets_res12/division_lookup.parquet", "ov_division_lookup.parquet"),
            ("filter_rescue", "*filter_entity_store/reports/audit_filter_low_conf_and_brands_rescue.parquet", None),
            ("stage19_tuples", "*snap_facade_entities_res12/reports/audit_tuples_inventory_stage19.parquet", None),
        )
        cfg: Any = self.config
        audits: Dict[str, List[Dict[str, Any]]] = {}
        resolved: List[Tuple[str, Optional[Path]]] = [(k, run_dir / get_stage_dir_name(cfg, sid) / rel) for k, sid, rel in audit_specs]
        for k, pat, ov_f in legacy_globs:
            m = sorted(run_dir.glob(pat))
            resolved.append((k, m[0] if m else (resolve_overture_v3_routing_path(cfg, ov_f, subdir="morphology") if ov_f else None)))
        for key, p in resolved:
            if p is None or not p.is_file():
                audits[key] = []
                continue
            cur = conn.execute(f"SELECT * FROM read_parquet('{p.as_posix()}') LIMIT 1000")
            cols = [str(d[0]) for d in cur.description]
            audits[key] = [dict(zip(cols, r)) for r in cur.fetchall()]
        return audits

    def correlate_rules_with_audits(
        self: Any,
        catalog: Mapping[str, List[Dict[str, str]]],
        audits: Mapping[str, List[Dict[str, Any]]],
    ) -> List[Dict[str, Any]]:
        """3. Joins each CSV rule row to its capsule audit counters and language/country facets."""
        lang_counts: Dict[str, int] = {}
        for r in audits["division_lookup"]:
            lz = str(r.get("language_zone", "NA") or "NA").upper()
            lang_counts[lz] = lang_counts.get(lz, 0) + 1
        brand_hits: Dict[str, int] = {}
        for r in audits["poi_brands"]:
            bl = str(r.get("brand_label", "") or "").lower()
            brand_hits[bl] = brand_hits.get(bl, 0) + int(r.get("poi_count", 0) or 0)
        t0d_hits: Dict[str, int] = {str(r.get("tuple_slug", "")): int(r.get("ent_cnt", 0) or 0) for r in audits["targets_0d"]}
        bosa_total = sum(int(r.get("buildings", 0) or 0) for r in audits["bosa_3d"])
        role_hits: Dict[str, int] = {}
        for r in audits["stage19_tuples"]:
            rl = str(r.get("entity_role", "") or "").upper()
            role_hits[rl] = role_hits.get(rl, 0) + int(r.get("entity_count", 0) or 0)

        out: List[Dict[str, Any]] = []
        for fname, rows in catalog.items():
            for row in rows:
                iso2 = str(row["country_iso2"] if "country_iso2" in row and row["country_iso2"] else "ALL").upper()
                lzone = str(row["language_zone"] if "language_zone" in row and row["language_zone"] else "ALL").upper()
                tier_val = ""
                for tk in ("affluence_tier", "rule_family", "rule_kind", "entity_role"):
                    if tk in row and row[tk]:
                        tier_val = row[tk]
                        break
                tier = str(tier_val or "RULE")
                rid = ""
                for rk in ("rule_id", "brand_pattern", "tuple_slug"):
                    if rk in row and row[rk]:
                        rid = row[rk]
                        break
                matches, detail = 0, ""
                if fname == "street_lexical_rules_cfg.csv":
                    matches = lang_counts.get(lzone, sum(lang_counts.values()))
                    detail = f"kind={row['rule_kind']} token={row['token_or_regex']}"
                elif fname == "brands_affluence_cfg.csv":
                    pat = str(row["brand_pattern"]).lower()
                    matches = sum(cnt for bl, cnt in brand_hits.items() if pat and (pat in bl or bl in pat))
                    detail = f"score={row['affluence_score']} w={row['gravity_weight']} cat={row['fallback_category']}"
                elif fname == "targets_0d_hygiene_cfg.csv":
                    slug = str(row["tuple_slug"])
                    matches = t0d_hits.get(slug, 0)
                    detail = f"slug={slug} corrob={row['corrob_roles_pipe']}"
                elif fname == "building_3d_rules_cfg.csv":
                    matches = bosa_total
                    detail = f"{row['rule_key']} v1={row['num_val_1']} v2={row['num_val_2']}"
                elif fname == "facade_snapping_cfg.csv":
                    role = str(row["entity_role"]).upper()
                    matches = role_hits.get(role, 0)
                    detail = f"role={role} snap={row['snap_max_dist_m']}m"
                enabled_val = "True"
                if "enabled" in row:
                    enabled_val = str(row["enabled"])
                out.append(
                    {
                        "csv_file": fname, "rule_id": str(rid), "country_iso2": iso2, "language_zone": lzone,
                        "tier": tier, "enabled": enabled_val,
                        "audit_matches": int(matches), "detail": detail[:120],
                    }
                )
        return out

    def build_rules_explorer_payload(self: Any, rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """4. Builds structured rules payload + sorted distinct facets for instant JS filtering."""
        facets: Dict[str, List[str]] = {}
        for fkey in ("csv_file", "country_iso2", "language_zone", "tier"):
            facets[fkey] = sorted({str(r[fkey]) for r in rows if str(r[fkey])})
        return {"rows": [dict(r) for r in rows], "facets": facets, "total_rules": len(rows)}
