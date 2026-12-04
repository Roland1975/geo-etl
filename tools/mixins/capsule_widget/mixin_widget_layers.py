# tools/mixins/capsule_widget/mixin_widget_layers.py

import json
from typing import Any, Dict, List, Mapping, Sequence


class WidgetLayersExtractorMixin:
    """
    [TOOL-DEVEX-06] & [GLOBAL-ARC-10] Read-only DuckDB extractors for EPSG:3035 vector layers,
    NMS poles, 0D/1D/2D routing targets, H3 Res 9 grid metrics, and focus H3 Res 12 detail.
    """

    def extract_admin_and_road_layers(
        self: Any, conn: Any, inputs: Mapping[str, Any], focus_r9_disk: Sequence[int], metric_crs: str
    ) -> Dict[str, Any]:
        """1. Extracts simplified EPSG:3035 admin contours (L4/L5) and major + focus-local roads."""
        layers: Dict[str, Any] = {"admin_l4": [], "admin_l5": [], "roads_major": [], "roads_focus": [], "crs": metric_crs}
        bbox: List[float] = [float("inf"), float("inf"), float("-inf"), float("-inf")]

        for lkey, ekey, name_sql in (
            ("admin_l4", "div_l4_expr", "COALESCE(name_fr, name_local, name_nl, division_id)"),
            ("admin_l5", "div_l5_expr", "COALESCE(name_fr, name_local, name_nl, division_id)"),
        ):
            expr = inputs[ekey] if ekey in inputs else None
            if not expr and lkey == "admin_l4" and inputs["country_env_expr"]:
                expr, name_sql = inputs["country_env_expr"], "COALESCE(country_iso2, 'ENV')"
            if not expr:
                continue
            rows = conn.execute(
                f"SELECT CAST({name_sql} AS VARCHAR) AS lbl, "
                f"ST_AsGeoJSON(ST_SimplifyPreserveTopology(geometry, 25.0)) AS gj "
                f"FROM {expr} WHERE geometry IS NOT NULL LIMIT 600"
            ).fetchall()
            for lbl, gj in rows:
                if not gj:
                    continue
                geom = json.loads(gj)
                gtype = geom.get("type", "")
                raw_polys = [geom["coordinates"]] if gtype == "Polygon" else (geom["coordinates"] if gtype == "MultiPolygon" else [])
                rings: List[List[List[int]]] = []
                for poly in raw_polys:
                    if not poly or not poly[0]:
                        continue
                    ring = [[int(round(pt[0])), int(round(pt[1]))] for pt in poly[0]]
                    for x, y in ring:
                        bbox[0], bbox[1] = min(bbox[0], x), min(bbox[1], y)
                        bbox[2], bbox[3] = max(bbox[2], x), max(bbox[3], y)
                    rings.append(ring)
                if rings:
                    layers[lkey].append({"name": str(lbl or ""), "rings": rings})

        rt_expr = inputs["road_topo_expr"]
        if rt_expr:
            r9_in = ", ".join(str(int(c)) for c in focus_r9_disk) or "0"
            for target_key, where_sql, lim in (
                ("roads_major", "road_class IN ('motorway','trunk','primary','secondary','tertiary')", 3500),
                ("roads_focus", f"h3_res9 IN ({r9_in})", 1800),
            ):
                r_rows = conn.execute(
                    f"SELECT road_class, LIST(ARRAY[CAST(ROUND(ST_X(ST_Centroid(geometry))) AS BIGINT), "
                    f"CAST(ROUND(ST_Y(ST_Centroid(geometry))) AS BIGINT)] ORDER BY h3_res12), "
                    f"ST_AsGeoJSON(ANY_VALUE(geometry)) FROM {rt_expr} "
                    f"WHERE {where_sql} AND geometry IS NOT NULL GROUP BY segment_id, road_class LIMIT {lim}"
                ).fetchall()
                for rcls, pt_list, gj in r_rows:
                    pts: List[List[int]] = [[int(p[0]), int(p[1])] for p in (pt_list or []) if p and p[0] is not None]
                    if len(pts) < 2 and gj:
                        geom = json.loads(gj)
                        gtype = geom.get("type", "")
                        lns = [geom["coordinates"]] if gtype == "LineString" else (geom["coordinates"] if gtype == "MultiLineString" else [])
                        if lns:
                            pts = [[int(round(pt[0])), int(round(pt[1]))] for pt in lns[0]]
                    if len(pts) >= 2:
                        layers[target_key].append({"c": str(rcls or ""), "p": pts})
        layers["bbox"] = [int(v) for v in bbox] if bbox[0] < float("inf") else [0, 0, 1000, 1000]
        return layers

    def extract_poles_and_targets_layers(self: Any, conn: Any, inputs: Mapping[str, Any]) -> Dict[str, Any]:
        """2. Extracts Stage 25 NMS poles and Stages 31..34 targets aliasing x_3812/y_3812 to x_3035/y_3035."""
        out: Dict[str, List[Dict[str, Any]]] = {"poles": [], "targets": []}
        if inputs["poles_expr"]:
            rows = conn.execute(
                f"SELECT pole_id, pole_stratum_slug, level_id, ROUND(r3_score_raw, 2), "
                f"ROUND(r3_score_aff, 2), ROUND(r3_score_loco, 2), "
                f"CAST(ROUND(x_3812) AS BIGINT) AS x_3035, CAST(ROUND(y_3812) AS BIGINT) AS y_3035 "
                f"FROM {inputs['poles_expr']} WHERE x_3812 IS NOT NULL AND y_3812 IS NOT NULL LIMIT 800"
            ).fetchall()
            for pid, slug, lvl, s_raw, s_aff, s_loco, x, y in rows:
                out["poles"].append({"id": str(pid), "s": str(slug), "l": str(lvl or ""), "raw": float(s_raw or 0), "aff": float(s_aff or 0), "loco": float(s_loco or 0), "x": int(x), "y": int(y)})
        for kind, ekey, lim in (("0D", "targets_0d_expr", 1200), ("1D", "targets_1d_expr", 600), ("2D_S1", "targets_2d_s1_expr", 500), ("2D_SN", "targets_2d_sn_expr", 500)):
            expr = inputs[ekey]
            if not expr:
                continue
            rows = conn.execute(
                f"SELECT entity_id, tuple_slug, CAST(ROUND(x_3812) AS BIGINT) AS x_3035, "
                f"CAST(ROUND(y_3812) AS BIGINT) AS y_3035 FROM {expr} "
                f"WHERE x_3812 IS NOT NULL AND y_3812 IS NOT NULL LIMIT {lim}"
            ).fetchall()
            for eid, slug, x, y in rows:
                out["targets"].append({"k": kind, "id": str(eid), "s": str(slug), "x": int(x), "y": int(y)})
        return out

    def extract_h3_res9_grid_and_metrics(
        self: Any, conn: Any, inputs: Mapping[str, Any], metric_crs: str
    ) -> Dict[str, Any]:
        """3. Aggregates super_magnet_index, division_lookup, tt_matrix & wide_count per h3_res9 with EPSG:3035 hexes."""
        idx_expr = inputs["magnet_index_expr"]
        div_join = f"LEFT JOIN {inputs['division_lookup_expr']} d ON m.div_hash_id = d.div_hash_id" if inputs["division_lookup_expr"] else ""
        div_cols = "ANY_VALUE(d.country_iso2) AS iso2, ANY_VALUE(d.language_zone) AS lang" if inputs["division_lookup_expr"] else "'NA' AS iso2, 'NA' AS lang"
        rows = conn.execute(
            f"SELECT m.h3_res9, COUNT(*) AS n_r12, SUM(COALESCE(m.n_buildings, 0)), SUM(COALESCE(m.n_bosa_units, 0)), "
            f"SUM(COALESCE(m.n_pois, 0)), SUM(COALESCE(m.n_stops, 0)), ROUND(AVG(COALESCE(m.built_coverage_2d, 0)), 3), "
            f"ROUND(AVG(COALESCE(m.floor_area_ratio_3d, 0)), 3), ROUND(AVG(COALESCE(m.calm_street_ratio, 0)), 3), "
            f"ROUND(AVG(COALESCE(m.traffic_stress_index, 0)), 3), {div_cols}, "
            f"ST_AsGeoJSON(ST_Transform(ST_GeomFromText(h3_to_polygon_wkt(m.h3_res9)), 'OGC:CRS84', '{metric_crs}', true)) "
            f"FROM {idx_expr} m {div_join} GROUP BY m.h3_res9"
        ).fetchall()

        variables: List[str] = [
            "n_bosa_units", "n_buildings", "n_pois", "n_stops", "n_r12",
            "built_coverage_2d", "floor_area_ratio_3d", "calm_street_ratio", "traffic_stress_index",
        ]
        by_r9: Dict[int, Dict[str, Any]] = {}
        bbox: List[float] = [float("inf"), float("inf"), float("-inf"), float("-inf")]
        for r9, nr12, nb, nu, np_, ns, cov, far, calm, stress, iso2, lang, gj in rows:
            ring: List[List[int]] = []
            if gj:
                poly = json.loads(gj).get("coordinates", [[]])[0]
                ring = [[int(round(pt[0])), int(round(pt[1]))] for pt in poly]
                for x, y in ring:
                    bbox[0], bbox[1] = min(bbox[0], x), min(bbox[1], y)
                    bbox[2], bbox[3] = max(bbox[2], x), max(bbox[3], y)
            by_r9[int(r9)] = {
                "h": hex(int(r9))[2:], "id": int(r9), "iso2": str(iso2 or "NA"), "lang": str(lang or "NA"),
                "ring": ring, "m": {
                    "n_r12": int(nr12), "n_buildings": int(nb), "n_bosa_units": int(nu),
                    "n_pois": int(np_), "n_stops": int(ns), "built_coverage_2d": float(cov),
                    "floor_area_ratio_3d": float(far), "calm_street_ratio": float(calm), "traffic_stress_index": float(stress),
                },
            }

        for src_key, pref_cols in (
            ("tt_matrix_expr", ("tt1_park_walk_s", "tt1_supermarket_walk_s", "tt1_pharmacy_walk_s", "tt1_bus_stop_walk_s", "tt1_hospital_transit_s", "tt1_n1_retail_daily_walk_s")),
            ("wide_count_expr", ("total_local_pois_count", "total_local_bosa_units_count", "total_local_buildings_count")),
        ):
            expr = inputs[src_key]
            if not expr:
                continue
            avail = {str(r[0]): str(r[1]).upper() for r in conn.execute(f"DESCRIBE SELECT * FROM {expr}").fetchall()}
            chosen = [c for c in pref_cols if c in avail]
            if src_key == "wide_count_expr" and len(chosen) < 6:
                extra = [c for c, t in avail.items() if c.startswith("cnt_") and ("INT" in t or "DOUBLE" in t) and c not in chosen]
                chosen.extend(extra[: 6 - len(chosen)])
            if not chosen or "h3_res9" not in avail:
                continue
            agg_sql = ", ".join(f"ROUND(AVG(CAST(\"{c}\" AS DOUBLE)), 2)" for c in chosen)
            for row in conn.execute(f"SELECT h3_res9, {agg_sql} FROM {expr} GROUP BY h3_res9").fetchall():
                rec = by_r9.get(int(row[0]))
                if rec is not None:
                    for cname, val in zip(chosen, row[1:]):
                        rec["m"][cname] = None if val is None else float(val)
            variables.extend(c for c in chosen if c not in variables)

        return {"cells": list(by_r9.values()), "variables": variables, "bbox": [int(v) for v in bbox] if bbox[0] < float("inf") else None}

    def extract_focus_h3_res12_detail(
        self: Any, conn: Any, inputs: Mapping[str, Any], focus_r9_disk: Sequence[int], metric_crs: str
    ) -> Dict[str, Any]:
        """4. Pushdown-extracts focus-sector H3 Res 12 hexes, centroids, and key TT/wide metrics."""
        r9_in = ", ".join(str(int(c)) for c in focus_r9_disk) or "0"
        idx_expr = inputs["magnet_index_expr"]
        rows = conn.execute(
            f"SELECT h3_res12, h3_res9, COALESCE(street_fr, street_nl, ''), COALESCE(road_class, ''), "
            f"COALESCE(n_buildings, 0), COALESCE(n_bosa_units, 0), COALESCE(n_pois, 0), COALESCE(n_stops, 0), "
            f"ROUND(COALESCE(built_coverage_2d, 0), 3), ROUND(COALESCE(floor_area_ratio_3d, 0), 3), "
            f"CAST(ROUND(ST_X(ST_Centroid(geometry))) AS BIGINT), CAST(ROUND(ST_Y(ST_Centroid(geometry))) AS BIGINT), "
            f"ST_AsGeoJSON(ST_Transform(ST_GeomFromText(h3_to_polygon_wkt(h3_res12)), 'OGC:CRS84', '{metric_crs}', true)) "
            f"FROM {idx_expr} WHERE h3_res9 IN ({r9_in}) "
            f"ORDER BY (COALESCE(n_bosa_units, 0) + COALESCE(n_pois, 0)) DESC, h3_res12 ASC LIMIT 1200"
        ).fetchall()

        cells: Dict[int, Dict[str, Any]] = {}
        for r12, r9, st, rcls, nb, nu, np_, ns, cov, far, cx, cy, gj in rows:
            ring = [[int(round(pt[0])), int(round(pt[1]))] for pt in json.loads(gj)["coordinates"][0]] if gj else []
            cells[int(r12)] = {
                "h": hex(int(r12))[2:], "id": int(r12), "r9": hex(int(r9))[2:], "st": str(st), "rc": str(rcls),
                "cx": int(cx or 0), "cy": int(cy or 0), "ring": ring,
                "m": {"n_buildings": int(nb), "n_bosa_units": int(nu), "n_pois": int(np_), "n_stops": int(ns), "built_coverage_2d": float(cov), "floor_area_ratio_3d": float(far)},
            }

        for src_key, pref in (
            ("tt_matrix_expr", ("tt1_park_walk_s", "tt1_supermarket_walk_s", "tt1_pharmacy_walk_s", "tt1_bus_stop_walk_s", "tt1_hospital_transit_s")),
            ("wide_bool_expr", ("has_route_tram", "has_route_bus")),
            ("wide_count_expr", ("total_local_pois_count", "total_local_bosa_units_count")),
        ):
            expr = inputs[src_key]
            if not expr or not cells:
                continue
            avail = {str(r[0]) for r in conn.execute(f"DESCRIBE SELECT * FROM {expr}").fetchall()}
            chosen = [c for c in pref if c in avail]
            if not chosen or "h3_res12" not in avail or "h3_res9" not in avail:
                continue
            cols_sql = ", ".join(f'"{c}"' for c in chosen)
            for row in conn.execute(f"SELECT h3_res12, {cols_sql} FROM {expr} WHERE h3_res9 IN ({r9_in})").fetchall():
                rec = cells.get(int(row[0]))
                if rec is not None:
                    for cname, val in zip(chosen, row[1:]):
                        rec["m"][cname] = val
        return {"cells": list(cells.values()), "r12_ids": list(cells.keys())}
