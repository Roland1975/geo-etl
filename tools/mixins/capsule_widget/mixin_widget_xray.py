# tools/mixins/capsule_widget/mixin_widget_xray.py

from typing import Any, Dict, List, Mapping, Sequence, Tuple

_ONION_HORIZONS: Tuple[Tuple[str, int], ...] = (
    ("5m", 300),
    ("10m", 600),
    ("15m", 900),
    ("30m", 1800),
    ("45m", 2700),
    ("60m", 3600),
)


class WidgetXrayExtractorMixin:
    """
    [TOOL-DEVEX-06] Read-only DuckDB X-Ray extractors tracing entities across Stages 10->12,
    19->21 (3D BOSA buildings & magnet roles), and Stage 37 (res12_tt_edges onion-peel curves).
    """

    def extract_stage10_to_12_trace(
        self: Any, conn: Any, inputs: Mapping[str, Any], focus_r9_disk: Sequence[int]
    ) -> Dict[str, Any]:
        """1. Compares Stage 10 vs Stage 12 entities in focus H3 Res 9 disk with inferred filter reasons."""
        r9_list = [int(c) for c in focus_r9_disk]
        if not r9_list:
            return {"themes": [], "samples_filtered": [], "samples_retained": []}
        pred = " OR ".join(f"list_contains(h3_res9, {c}::BIGINT)" for c in r9_list)
        themes_out: List[Dict[str, Any]] = []
        samples_flt: List[Dict[str, Any]] = []
        samples_ret: List[Dict[str, Any]] = []

        for theme in ("places_place", "buildings_building", "addresses_address", "base_land_use"):
            e10 = inputs[f"stage10_{theme}"] if f"stage10_{theme}" in inputs else None
            e12 = inputs[f"stage12_{theme}"] if f"stage12_{theme}" in inputs else None
            if not e10 and not e12:
                continue
            k10 = "entity_id" if (e10 and "entity_id" in {str(r[0]) for r in conn.execute(f"DESCRIBE SELECT * FROM {e10}").fetchall()}) else "id"
            k12 = "entity_id" if (e12 and "entity_id" in {str(r[0]) for r in conn.execute(f"DESCRIBE SELECT * FROM {e12}").fetchall()}) else "id"
            n10 = int(conn.execute(f"SELECT COUNT(DISTINCT {k10}) FROM {e10} WHERE ({pred})").fetchone()[0]) if e10 else 0
            n12 = int(conn.execute(f"SELECT COUNT(DISTINCT {k12}) FROM {e12} WHERE ({pred})").fetchone()[0]) if e12 else 0
            sib_dedup = 0
            if e12:
                sib_dedup = int(
                    conn.execute(
                        f"SELECT COALESCE(SUM(GREATEST(len(siblings_ids) - 1, 0)), 0) FROM {e12} WHERE ({pred})"
                    ).fetchone()[0]
                )
            dropped = max(0, n10 - n12)
            reasons: Dict[str, int] = {"dedup_siblings": sib_dedup}
            if e10 and e12 and dropped > 0:
                if theme == "places_place":
                    low_c = int(
                        conn.execute(
                            f"SELECT COUNT(DISTINCT a.{k10}) FROM {e10} a "
                            f"LEFT JOIN (SELECT DISTINCT {k12} AS eid FROM {e12} WHERE ({pred})) b ON a.{k10} = b.eid "
                            f"WHERE ({pred.replace('h3_res9', 'a.h3_res9')}) AND b.eid IS NULL AND COALESCE(a.misc.confidence, 1.0) < 0.7"
                        ).fetchone()[0]
                    )
                    reasons["low_confidence"] = low_c
                    reasons["semantic_bilevel_filter"] = max(0, dropped - low_c - sib_dedup)
                elif theme == "buildings_building":
                    reasons["min_area_pruned"] = max(0, dropped - sib_dedup)
                else:
                    reasons["semantic_bilevel_filter"] = max(0, dropped - sib_dedup)
                f_rows = conn.execute(
                    f"SELECT a.{k10}, CAST(a.theme AS VARCHAR), COALESCE(a.misc.confidence, -1.0) "
                    f"FROM {e10} a LEFT JOIN (SELECT DISTINCT {k12} AS eid FROM {e12} WHERE ({pred})) b "
                    f"ON a.{k10} = b.eid WHERE ({pred.replace('h3_res9', 'a.h3_res9')}) AND b.eid IS NULL LIMIT 5"
                ).fetchall()
                for eid, th, conf in f_rows:
                    reason = "low_confidence" if (theme == "places_place" and float(conf) >= 0 and float(conf) < 0.7) else ("min_area_pruned" if theme == "buildings_building" else "semantic_bilevel_filter")
                    samples_flt.append({"theme": theme, "entity_id": str(eid), "reason": reason, "conf": round(float(conf), 2)})
            if e12:
                r_rows = conn.execute(
                    f"SELECT {k12}, has_name, len(COALESCE(siblings_ids, [])) FROM {e12} WHERE ({pred}) LIMIT 4"
                ).fetchall()
                for eid, hn, nsib in r_rows:
                    samples_ret.append({"theme": theme, "entity_id": str(eid), "has_name": bool(hn), "siblings": int(nsib)})
            themes_out.append({"theme": theme, "stage10": n10, "stage12": n12, "filtered": dropped, "reasons": reasons})
        return {"themes": themes_out, "samples_filtered": samples_flt[:16], "samples_retained": samples_ret[:16]}

    def extract_stage19_to_21_buildings_3d(
        self: Any, conn: Any, inputs: Mapping[str, Any], focus_r9_disk: Sequence[int]
    ) -> Dict[str, Any]:
        """2. Pushdown-extracts Stage 19 3D BOSA buildings and magnet role counts in focus H3 Res 9 disk."""
        r9_in = ", ".join(str(int(c)) for c in focus_r9_disk) or "0"
        blds_by_r12: Dict[str, List[Dict[str, Any]]] = {}
        roles_by_r12: Dict[str, Dict[str, int]] = {}
        summary = {"buildings_3d": 0, "total_units": 0, "locked_res": 0, "avg_floors": 0.0}

        if inputs["building_3d_expr"]:
            rows = conn.execute(
                f"SELECT entity_id, primary_cat, secondary_cat, is_residential_locked, "
                f"COALESCE(n_addrs, 0), COALESCE(n_units, 0), ROUND(COALESCE(area_2d_m2, 0), 1), "
                f"ROUND(COALESCE(raw_height_m, 0), 1), COALESCE(raw_floors, 0), ROUND(COALESCE(est_floors, 0), 1), "
                f"ROUND(COALESCE(bld_3d_conf, 0), 2), h3_res12, h3_res9 "
                f"FROM {inputs['building_3d_expr']} WHERE h3_res9 IN ({r9_in}) "
                f"ORDER BY COALESCE(n_units, 0) DESC, entity_id ASC LIMIT 350"
            ).fetchall()
            fl_sum = 0.0
            for eid, pc, sc, lk, na, nu, area, rh, rf, ef, cf, r12, _r9 in rows:
                h12 = hex(int(r12))[2:]
                blds_by_r12.setdefault(h12, []).append(
                    {
                        "id": str(eid), "cat": f"{pc or ''}/{sc or ''}", "lock": bool(lk),
                        "addrs": int(na), "units": int(nu), "area": float(area),
                        "h_m": float(rh), "raw_fl": int(rf), "est_fl": float(ef), "conf": float(cf),
                    }
                )
                summary["buildings_3d"] = int(summary["buildings_3d"]) + 1
                summary["total_units"] = int(summary["total_units"]) + int(nu)
                summary["locked_res"] = int(summary["locked_res"]) + (1 if lk else 0)
                fl_sum += float(ef)
            if summary["buildings_3d"]:
                summary["avg_floors"] = round(fl_sum / float(summary["buildings_3d"]), 2)

        if inputs["magnet_features_expr"]:
            r_rows = conn.execute(
                f"SELECT h3_res12, entity_role, COUNT(*) FROM {inputs['magnet_features_expr']} "
                f"WHERE h3_res9 IN ({r9_in}) GROUP BY h3_res12, entity_role"
            ).fetchall()
            for r12, role, cnt in r_rows:
                roles_by_r12.setdefault(hex(int(r12))[2:], {})[str(role)] = int(cnt)
        return {"buildings_by_r12": blds_by_r12, "roles_by_r12": roles_by_r12, "summary": summary}

    def extract_stage37_tt_edges_and_onion(
        self: Any, conn: Any, inputs: Mapping[str, Any], focus_r12_cells: Sequence[int]
    ) -> Dict[str, Any]:
        """3. Pushdown-queries Stage 37 res12_tt_edges (Z-order origin_res12) for 5m..60m onion-peel curves."""
        edges_expr = inputs["tt_edges_expr"]
        r12_cap = [int(c) for c in focus_r12_cells[:200]]
        if not edges_expr or not r12_cap:
            return {"horizons": [h for h, _ in _ONION_HORIZONS], "by_r12": {}}
        r12_in = ", ".join(str(c) for c in r12_cap)
        case_sql = ", ".join(
            f"COUNT(DISTINCT CASE WHEN travel_time_sec <= {sec} THEN target_res12 END) AS c_{lbl}"
            for lbl, sec in _ONION_HORIZONS
        )
        rows = conn.execute(
            f"SELECT origin_res12, mode, {case_sql}, MIN(travel_time_sec) "
            f"FROM {edges_expr} WHERE origin_res12 IN ({r12_in}) GROUP BY origin_res12, mode"
        ).fetchall()

        by_r12: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            h12 = hex(int(row[0]))[2:]
            mode = str(row[1])
            entry = by_r12.setdefault(h12, {"onion": {}, "top_targets": []})
            entry["onion"][mode] = [int(v or 0) for v in row[2 : 2 + len(_ONION_HORIZONS)]]

        top_rows = conn.execute(
            f"SELECT origin_res12, mode, target_res12, MIN(travel_time_sec) AS tt_s "
            f"FROM {edges_expr} WHERE origin_res12 IN ({r12_in}) "
            f"GROUP BY origin_res12, mode, target_res12 ORDER BY origin_res12, tt_s ASC LIMIT 600"
        ).fetchall()
        for r12, mode, t12, tt_s in top_rows:
            h12 = hex(int(r12))[2:]
            entry = by_r12.setdefault(h12, {"onion": {}, "top_targets": []})
            if len(entry["top_targets"]) < 10:
                entry["top_targets"].append({"mode": str(mode), "target": hex(int(t12))[2:], "tt_s": int(tt_s or 0)})
        return {"horizons": [h for h, _ in _ONION_HORIZONS], "by_r12": by_r12}

    def assemble_xray_index(
        self: Any,
        focus_r12: int,
        focus_r9: int,
        stage10_12: Mapping[str, Any],
        stage19_21: Mapping[str, Any],
        stage37_onion: Mapping[str, Any],
        res12_detail: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """4. Assembles the unified per-hexagon X-Ray JSON payload for interactive right-panel inspection."""
        r12_index: Dict[str, Dict[str, Any]] = {}
        blds_map = stage19_21["buildings_by_r12"]
        roles_map = stage19_21["roles_by_r12"]
        onion_map = stage37_onion["by_r12"]
        for cell in res12_detail["cells"]:
            h12 = str(cell["h"])
            r12_index[h12] = {
                "r9": cell["r9"],
                "street": cell["st"],
                "road_class": cell["rc"],
                "metrics": cell["m"],
                "roles": roles_map.get(h12, {}),
                "buildings_3d": blds_map.get(h12, [])[:12],
                "onion": onion_map.get(h12, {}).get("onion", {}),
                "top_targets": onion_map.get(h12, {}).get("top_targets", []),
            }
        return {
            "focus_r12_hex": hex(int(focus_r12))[2:],
            "focus_r9_hex": hex(int(focus_r9))[2:],
            "horizons": list(stage37_onion["horizons"]),
            "stage10_to_12": dict(stage10_12),
            "stage19_to_21_summary": dict(stage19_21["summary"]),
            "by_r12": r12_index,
        }
