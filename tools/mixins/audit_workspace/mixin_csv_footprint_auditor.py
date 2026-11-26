# tools/mixins/audit_workspace/mixin_csv_footprint_auditor.py

from typing import Dict, List, Set


class CsvFootprintAuditorMixin:
    """[GLOBAL-ARC-30] & [GLOBAL-ARC-31] Dynamic enabled=true CSV footprint resolution and bidirectional transit/OSM FK audit."""

    @staticmethod
    def resolve_active_csv_footprint(csv_rows: Dict[str, List[Dict[str, str]]]) -> Dict[str, Set[str]]:
        active_perimeters: Set[str] = set()
        active_countries: Set[str] = set()
        active_bundles: Set[str] = set()
        active_gtfs_profiles: Set[str] = set()
        has_perimeters = "perimeters_toi_cfg.csv" in csv_rows
        if has_perimeters:
            for row in csv_rows["perimeters_toi_cfg.csv"]:
                if "enabled" in row and row["enabled"].strip().lower() != "true":
                    continue
                if "toi_slug" in row:
                    active_perimeters.add(row["toi_slug"].strip())
                if "osm_bundle_id" in row:
                    active_bundles.add(row["osm_bundle_id"].strip())
                if "default_gtfs_profile" in row:
                    active_gtfs_profiles.add(row["default_gtfs_profile"].strip())
                if "active_countries_pipe" in row:
                    for iso2 in row["active_countries_pipe"].split("|"):
                        tok = iso2.strip()
                        if tok and tok != "*":
                            active_countries.add(tok)
        active_operators: Set[str] = set()
        if "gtfs_sources_cfg.csv" in csv_rows:
            for row in csv_rows["gtfs_sources_cfg.csv"]:
                if "operator_name" not in row:
                    continue
                if "enabled" in row and row["enabled"].strip().lower() != "true":
                    continue
                if has_perimeters and "country_iso2" in row:
                    c_iso = row["country_iso2"].strip()
                    if c_iso not in (active_countries | {"*"}):
                        continue
                active_operators.add(row["operator_name"].strip())
        return {
            "active_perimeters": active_perimeters,
            "active_countries": active_countries,
            "active_bundles": active_bundles,
            "active_gtfs_profiles": active_gtfs_profiles,
            "active_operators": active_operators,
        }

    @classmethod
    def collect_active_footprint_issues(cls, csv_rows: Dict[str, List[Dict[str, str]]]) -> List[str]:
        issues: List[str] = []
        footprint = cls.resolve_active_csv_footprint(csv_rows)
        has_gtfs = "gtfs_sources_cfg.csv" in csv_rows
        enabled_gtfs_ops: Set[str] = set()
        if has_gtfs:
            enabled_gtfs_ops = {
                r["operator_name"].strip()
                for r in csv_rows["gtfs_sources_cfg.csv"]
                if "operator_name" in r and ("enabled" not in r or r["enabled"].strip().lower() == "true")
            }

        # Sens A & Sens B: bidirectional TRANSIT_STOP (enabled=true) <-> gtfs_sources_cfg.operator_name (enabled=true)
        if has_gtfs and "routing_tuples_cfg.csv" in csv_rows:
            rt_rows = csv_rows["routing_tuples_cfg.csv"]
            rt_active_ops = {
                r["primary_cat"].strip()
                for r in rt_rows
                if "entity_role" in r and r["entity_role"].strip() == "TRANSIT_STOP" and "primary_cat" in r
                and ("enabled" not in r or r["enabled"].strip().lower() == "true")
            }
            bad_ops_rt = sorted(enabled_gtfs_ops - rt_active_ops)
            if bad_ops_rt:
                issues.append(
                    f"FK violation gtfs_sources_cfg.operator_name (enabled=true) -> routing_tuples_cfg TRANSIT_STOP.primary_cat (enabled=true): {bad_ops_rt}"
                )
            orphan_rt = sorted(
                r["tuple_slug"].strip()
                for r in rt_rows
                if "entity_role" in r and r["entity_role"].strip() == "TRANSIT_STOP" and "primary_cat" in r
                and ("enabled" not in r or r["enabled"].strip().lower() == "true")
                and r["primary_cat"].strip() not in enabled_gtfs_ops
            )
            if orphan_rt:
                issues.append(
                    f"FK violation routing_tuples_cfg.csv TRANSIT_STOP (enabled=true) -> gtfs_sources_cfg.operator_name (enabled=true): {orphan_rt}"
                )

        if has_gtfs and "wide_isochrone_tuples_cfg.csv" in csv_rows:
            wi_rows = csv_rows["wide_isochrone_tuples_cfg.csv"]
            if wi_rows and "entity_role" in wi_rows[0] and "primary_cat" in wi_rows[0]:
                wi_active_ops = {
                    r["primary_cat"].strip()
                    for r in wi_rows
                    if r["entity_role"].strip() == "TRANSIT_STOP"
                    and ("enabled" not in r or r["enabled"].strip().lower() == "true")
                }
                bad_ops_wi = sorted(enabled_gtfs_ops - wi_active_ops)
                if bad_ops_wi:
                    issues.append(
                        f"FK violation gtfs_sources_cfg.operator_name (enabled=true) -> wide_isochrone_tuples_cfg TRANSIT_STOP.primary_cat (enabled=true): {bad_ops_wi}"
                    )
                orphan_wi = sorted(
                    r["tuple_slug"].strip()
                    for r in wi_rows
                    if r["entity_role"].strip() == "TRANSIT_STOP"
                    and ("enabled" not in r or r["enabled"].strip().lower() == "true")
                    and r["primary_cat"].strip() not in enabled_gtfs_ops
                )
                if orphan_wi:
                    issues.append(
                        f"FK violation wide_isochrone_tuples_cfg.csv TRANSIT_STOP (enabled=true) -> gtfs_sources_cfg.operator_name (enabled=true): {orphan_wi}"
                    )

        if "routing_tuples_cfg.csv" in csv_rows and "wide_isochrone_tuples_cfg.csv" in csv_rows:
            rt_rows, wi_rows = csv_rows["routing_tuples_cfg.csv"], csv_rows["wide_isochrone_tuples_cfg.csv"]
            if rt_rows and wi_rows and "entity_role" in rt_rows[0] and "enabled" in rt_rows[0] and "entity_role" in wi_rows[0] and "enabled" in wi_rows[0]:
                rt_en = {r["tuple_slug"].strip(): r["enabled"].strip().lower() for r in rt_rows if r["entity_role"].strip() == "TRANSIT_STOP"}
                wi_en = {r["tuple_slug"].strip(): r["enabled"].strip().lower() for r in wi_rows if r["entity_role"].strip() == "TRANSIT_STOP"}
                if rt_en != wi_en:
                    issues.append("TRANSIT_STOP enabled parity mismatch between routing_tuples_cfg.csv and wide_isochrone_tuples_cfg.csv")

        # PBF coverage coherence for enabled=true perimeters only
        if "perimeters_toi_cfg.csv" in csv_rows and "osm_sources_cfg.csv" in csv_rows:
            osm_by_bundle: Dict[str, Set[str]] = {}
            for r in csv_rows["osm_sources_cfg.csv"]:
                if "enabled" in r and r["enabled"].strip().lower() != "true":
                    continue
                b_id = r["osm_bundle_id"].strip()
                osm_by_bundle.setdefault(b_id, set()).add(r["country_iso2"].strip())
            for r in csv_rows["perimeters_toi_cfg.csv"]:
                if "enabled" in r and r["enabled"].strip().lower() != "true":
                    continue
                b_id = r["osm_bundle_id"].strip()
                req_c = {c.strip() for c in r["active_countries_pipe"].split("|") if c.strip() and c.strip() != "*"}
                have_c = osm_by_bundle[b_id] if b_id in osm_by_bundle else set()
                miss_c = sorted(req_c - have_c)
                if miss_c:
                    issues.append(
                        f"Active perimeter '{r['toi_slug'].strip()}' (osm_bundle_id='{b_id}') missing enabled PBF countries in osm_sources_cfg.csv: {miss_c}"
                    )

        # Active GTFS operators country coherence with enabled=true perimeters
        if "perimeters_toi_cfg.csv" in csv_rows and has_gtfs:
            active_c = footprint["active_countries"]
            bad_gtfs_c = sorted(
                f"{r['operator_name'].strip()}({r['country_iso2'].strip()})"
                for r in csv_rows["gtfs_sources_cfg.csv"]
                if "operator_name" in r and "country_iso2" in r
                and ("enabled" not in r or r["enabled"].strip().lower() == "true")
                and r["country_iso2"].strip() != "*" and r["country_iso2"].strip() not in active_c
            )
            if bad_gtfs_c:
                issues.append(
                    f"Active GTFS operators outside active_countries ({sorted(active_c)}): {bad_gtfs_c}"
                )
        return issues
