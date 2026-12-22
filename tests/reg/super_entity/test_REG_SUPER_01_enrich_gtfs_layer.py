# tests/reg/super_entity/test_REG_SUPER_01_enrich_gtfs_layer.py

import json
from pathlib import Path
from typing import Any, Dict, List
import h3

from core.logic_enrich_gtfs_layer_res12 import EnrichGtfsLayerRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_valhalla_h3_coverage import compute_toi_required_h3_res6
from core.utils.utils_dag_routing import get_stage_run_dir
from core.utils.utils_execution import compute_gtfs_bundle_fingerprint
from executors.exec_enrich_gtfs_layer_res12 import run as run_enrich_gtfs
from tests.base_test import BaseGeoETLTest
from tools.audit_parquet_meta import AuditParquetMetaTool


class TestRegSuper01EnrichGtfsLayer(BaseGeoETLTest):
    """[REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-36], [GLOBAL-ARC-43] & [GLOBAL-ARC-50] Lean Stage 15 GTFS enrichment."""

    def test_REG_SUPER_01_enrich_gtfs_layer_snapping_and_nuisances(self) -> None:
        rel, ds = "2026-11-18.0", "brussels"
        ov_root = self.tmp_path / "data" / "in" / "overture"
        tb_root = self.tmp_path / "data" / "infra" / "transit_baseline"
        runs_base = self.tmp_path / "data" / "runs"
        ov_run_id = f"OVERTURE_20261222T120000_{rel}_{ds}"
        man_path = ov_root / "manifests" / "overture_manifest.json"
        man_path.parent.mkdir(parents=True, exist_ok=True)
        man_path.write_text(json.dumps({"schema_version": "overture_v3", "active_release": rel, "datasets": {ds: {"schema_version": "overture_v3", "derived_run_id": ov_run_id}}}), encoding="utf-8")
        run_dir = runs_base / "iso" / "ISO_STAGE15_TEST"
        run_dir.mkdir(parents=True, exist_ok=True)

        cfg: Dict[str, Any] = dict(self.config)
        cfg.update({
            "global.output_base_dir": runs_base.as_posix(),
            "global.overture_base_dir": ov_root.as_posix(),
            "global.overture_manifest_path": man_path.as_posix(),
            "global.transit_baseline_dir": tb_root.as_posix(),
            "global.active_toi": "brussels",
            "global.pinned_res6_scope": "",
            "global.export_parquet": True,
            "global.metric_crs": "EPSG:3035",
            "global.overture_release": rel,
            "global.overture_source_dataset": ds,
            "enrich_gtfs_layer_res12.export_ascii_reports": True,
        })
        gtfs_hash, _ = compute_gtfs_bundle_fingerprint(cfg)
        validator = ParquetContractValidator(metric_crs="EPSG:3035")

        # 1. Seed magnets inside Brussels (+ 1 near Res 9 border for ring-1 test) + 1 in halo k=1 + 1 outside (Antwerp)
        lat1, lon1 = 50.84660, 4.35280
        lat2, lon2 = 50.84660, 4.35480
        r9_b = h3.latlng_to_cell(50.84150, 4.35900, 9)
        c_lat, c_lon = h3.cell_to_latlng(r9_b)
        v0, v1 = h3.cell_to_boundary(r9_b)[:2]
        e_lat, e_lon = 0.5 * (v0[0] + v1[0]), 0.5 * (v0[1] + v1[1])
        lat_ed, lon_ed = 0.94 * e_lat + 0.06 * c_lat, 0.94 * e_lon + 0.06 * c_lon
        lat_sr, lon_sr = 1.06 * e_lat - 0.06 * c_lat, 1.06 * e_lon - 0.06 * c_lon
        assert h3.latlng_to_cell(lat_ed, lon_ed, 9) != h3.latlng_to_cell(lat_sr, lon_sr, 9)
        toi_r6 = set(compute_toi_required_h3_res6(cfg, toi_slug="brussels"))
        halo_only = sorted({h for t in toi_r6 for h in h3.grid_disk(t, 1)} - toi_r6)[0]
        lat_h1, lon_h1 = h3.cell_to_latlng(halo_only)
        lat_out, lon_out = 51.21940, 4.40250
        mag_rows: List[Dict[str, Any]] = []
        for mid, seg, st_fr, lat, lon, dh in (
            ("mag_bru_1", "seg_1", "Rue Haute", lat1, lon1, 101),
            ("mag_bru_2", "seg_2", "Rue Basse", lat2, lon2, 102),
            ("mag_bru_edge", "seg_ed", "Rue Bord", lat_ed, lon_ed, 103),
            ("mag_halo1", "seg_h1", "Rue Halo", lat_h1, lon_h1, 205),
            ("mag_ant_out", "seg_out", "Meir", lat_out, lon_out, 999),
        ):
            c12 = int(h3.latlng_to_cell(lat, lon, 12), 16)
            c11 = int(h3.cell_to_parent(h3.int_to_str(c12), 11), 16)
            c10 = int(h3.cell_to_parent(h3.int_to_str(c12), 10), 16)
            c9 = int(h3.cell_to_parent(h3.int_to_str(c12), 9), 16)
            c8 = int(h3.cell_to_parent(h3.int_to_str(c12), 8), 16)
            pt_3035 = f"ST_Multi(ST_Transform(ST_Point({lon}, {lat}), 'OGC:CRS84', 'EPSG:3035', true))::GEOMETRY('EPSG:3035')"
            mag_rows.append({
                "magnet_id": f"'{mid}'", "h3_res12": str(c12), "h3_res11": str(c11), "h3_res10": str(c10),
                "h3_res9": str(c9), "h3_res8": str(c8), "anchor_res11_h3_res12": str(c12), "anchor_res9_h3_res12": str(c12),
                "div_hash_id": str(dh), "segment_id": f"'{seg}'", "crossroad_segments_cnt": "1",
                "is_true_intersection": "FALSE", "road_class": "'residential'", "road_subclass": "NULL",
                "flow_direction": "'TWOWAY'", "max_speed_kmh": "30", "is_cobblestone_seg": "FALSE",
                "street_fr": f"'{st_fr}'", "street_nl": f"'{st_fr}'", "street_norm_fr": "'rue'",
                "street_norm_nl": "'rue'", "geometry": pt_3035,
            })
        self.given_parquet(
            "mock_s15_ov_mags", validator.get_contract("ov_road_magnets_res12"), mag_rows,
            filename=f"data/runs/overture/{ov_run_id}/derived/morphology/ov_road_magnets_res12.parquet",
        )
        assert not (ov_root / rel / ds / "derived").exists()

        # 2. Seed GTFS stops: 1 stop <= 45m from mag_bru_1 (~15m), 1 stop > 45m (~95m), 1 stop outside TOI (Antwerp)
        stop_c = ParquetContractValidator.get_transit_stop_baseline_contract()
        stop_rows = [
            {
                "id": "'STIB_NEAR'", "geometry": f"ST_Multi(ST_Point({lon1 + 0.00015}, {lat1}))",
                "theme": "'transit'", "type": "'stop'", "version": "1",
                "bbox": f"{{'xmin': {lon1 + 0.00015}, 'ymin': {lat1}, 'xmax': {lon1 + 0.00015}, 'ymax': {lat1}}}",
                "update_time": "'2026-12-05'",
                "misc": "{'operator': 'STIB', 'name': 'Gare Centrale', 'stop_code': 'GC1', 'route_type': 'stop_tram', 'route_types': ['stop_tram']}",
            },
            {
                "id": "'STIB_FAR'", "geometry": f"ST_Multi(ST_Point({lon1 + 0.00140}, {lat1 + 0.00100}))",
                "theme": "'transit'", "type": "'stop'", "version": "1",
                "bbox": f"{{'xmin': {lon1 + 0.00140}, 'ymin': {lat1 + 0.00100}, 'xmax': {lon1 + 0.00140}, 'ymax': {lat1 + 0.00100}}}",
                "update_time": "'2026-12-05'",
                "misc": "{'operator': NULL, 'name': '', 'stop_code': NULL, 'route_type': NULL, 'route_types': []::VARCHAR[]}",
            },
            {
                "id": "'DL_HALO1'", "geometry": f"ST_Multi(ST_Point({lon_h1 + 0.00010}, {lat_h1}))",
                "theme": "'transit'", "type": "'stop'", "version": "1",
                "bbox": f"{{'xmin': {lon_h1 + 0.00010}, 'ymin': {lat_h1}, 'xmax': {lon_h1 + 0.00010}, 'ymax': {lat_h1}}}",
                "update_time": "'2026-12-05'",
                "misc": "{'operator': 'DE_LIJN', 'name': 'Halo Stop', 'stop_code': 'H1', 'route_type': 'stop_bus', 'route_types': ['stop_bus']}",
            },
            {
                "id": "'STIB_RING1'", "geometry": f"ST_Multi(ST_Point({lon_sr}, {lat_sr}))",
                "theme": "'transit'", "type": "'stop'", "version": "1",
                "bbox": f"{{'xmin': {lon_sr}, 'ymin': {lat_sr}, 'xmax': {lon_sr}, 'ymax': {lat_sr}}}",
                "update_time": "'2026-12-05'",
                "misc": "{'operator': 'STIB', 'name': 'Ring1 Border', 'stop_code': 'R1', 'route_type': 'stop_bus', 'route_types': ['stop_bus']}",
            },
            {
                "id": "'DL_OUT'", "geometry": f"ST_Multi(ST_Point({lon_out}, {lat_out}))",
                "theme": "'transit'", "type": "'stop'", "version": "1",
                "bbox": f"{{'xmin': {lon_out}, 'ymin': {lat_out}, 'xmax': {lon_out}, 'ymax': {lat_out}}}",
                "update_time": "'2026-12-05'",
                "misc": "{'operator': 'DE_LIJN', 'name': 'Meir', 'stop_code': 'M1', 'route_type': 'stop_bus', 'route_types': ['stop_bus']}",
            },
        ]
        self.given_parquet(
            "mock_s15_stops", stop_c, stop_rows,
            filename=f"data/infra/transit_baseline/{gtfs_hash}/transit_stop_baseline.parquet",
        )

        # 3. Seed GTFS routes: multi-cell tram (passes within 5m of mag_bru_1), bus (~300m away), rail (code '101', passes 5m from mag_bru_1 -> excluded from surface corridor)
        rt_c = ParquetContractValidator.get_transit_route_baseline_contract()
        rt_rows = [
            {
                "id": "'STIB_T92'", "geometry": f"ST_Multi(ST_GeomFromText('LINESTRING({lon1 - 0.015} {lat1 + 0.00003}, {lon1 + 0.015} {lat1 + 0.00003})'))",
                "theme": "'transit'", "type": "'route'", "version": "1",
                "bbox": f"{{'xmin': {lon1 - 0.015}, 'ymin': {lat1 + 0.00003}, 'xmax': {lon1 + 0.015}, 'ymax': {lat1 + 0.00003}}}",
                "update_time": "'2026-12-05'",
                "misc": "{'operator': 'STIB', 'route_short_name': '92', 'route_long_name': 'Tram 92', 'route_type': '0'}",
            },
            {
                "id": "'STIB_B71'", "geometry": f"ST_Multi(ST_GeomFromText('LINESTRING({lon1 - 0.010} {lat1 + 0.00270}, {lon1 + 0.010} {lat1 + 0.00270})'))",
                "theme": "'transit'", "type": "'route'", "version": "1",
                "bbox": f"{{'xmin': {lon1 - 0.010}, 'ymin': {lat1 + 0.00270}, 'xmax': {lon1 + 0.010}, 'ymax': {lat1 + 0.00270}}}",
                "update_time": "'2026-12-05'",
                "misc": "{'operator': 'STIB', 'route_short_name': '71', 'route_long_name': 'Bus 71', 'route_type': 'route_bus'}",
            },
            {
                "id": "'SNCB_IC1'", "geometry": f"ST_Multi(ST_GeomFromText('LINESTRING({lon1 - 0.020} {lat1 - 0.00004}, {lon1 + 0.020} {lat1 - 0.00004})'))",
                "theme": "'transit'", "type": "'route'", "version": "1",
                "bbox": f"{{'xmin': {lon1 - 0.020}, 'ymin': {lat1 - 0.00004}, 'xmax': {lon1 + 0.020}, 'ymax': {lat1 - 0.00004}}}",
                "update_time": "'2026-12-05'",
                "misc": "{'operator': 'SNCB', 'route_short_name': 'IC', 'route_long_name': 'Rail IC', 'route_type': '101'}",
            },
            {
                "id": "'STIB_M1'", "geometry": f"ST_Multi(ST_GeomFromText('LINESTRING({lon1 - 0.015} {lat1 + 0.00001}, {lon1 + 0.015} {lat1 + 0.00001})'))",
                "theme": "'transit'", "type": "'route'", "version": "1",
                "bbox": f"{{'xmin': {lon1 - 0.015}, 'ymin': {lat1 + 0.00001}, 'xmax': {lon1 + 0.015}, 'ymax': {lat1 + 0.00001}}}",
                "update_time": "'2026-12-05'",
                "misc": "{'operator': 'STIB', 'route_short_name': 'M1', 'route_long_name': 'Metro 1', 'route_type': '1'}",
            },
        ]
        self.given_parquet(
            "mock_s15_routes", rt_c, rt_rows,
            filename=f"data/infra/transit_baseline/{gtfs_hash}/transit_route_baseline.parquet",
        )

        # 4. Run Stage 15 executor end-to-end
        run_enrich_gtfs(cfg, run_dir, "enrich_gtfs_layer_res12", {})
        stage_dir = get_stage_run_dir(cfg, run_dir, "enrich_gtfs_layer_res12")
        pq_feat = stage_dir / "gtfs_magnet_features.parquet"
        pq_nuis = stage_dir / "gtfs_magnet_nuisances_res12.parquet"
        assert pq_feat.is_file() and pq_nuis.is_file()
        assert (stage_dir / "reports" / "audit_enrich_gtfs_layer.parquet").is_file()
        rep_txt = (stage_dir / "reports" / "01_report_enrich_gtfs_layer.txt").read_text(encoding="utf-8")
        assert "PROBE_GTFS_SNAPPING_COVERAGE" in rep_txt and "PROBE_TRANSIT_NUISANCES_FALLBACK_CAP" in rep_txt and "PROBE_ZERO_WKB_SCALAR" in rep_txt

        # 5. Validate contracts (0 WKB, ZSTD, Z-Order) + AuditParquetMetaTool
        assert ParquetContractValidator.validate_file(self.db, pq_feat, validator.get_contract("gtfs_magnet_features"), require_misc=False)
        assert ParquetContractValidator.validate_file(self.db, pq_nuis, validator.get_contract("gtfs_magnet_nuisances_res12"), require_misc=False)
        meta_res = AuditParquetMetaTool(config=cfg).execute(target_path=stage_dir.as_posix(), fail_on_error=True)
        assert meta_res["exit_code"] == 0 and meta_res["total_files"] == 2 and not meta_res["violations"]

        # 6. Verify halo k=1 & cross-cell ring-1 stop snapping + default operator fallback + structural guards
        feats = {r[0]: r for r in self.db.execute(f"SELECT entity_id, entity_role, primary_cat, secondary_cat, tuple_slug, magnet_id, h3_res12, div_hash_id, dist_facade_m FROM read_parquet('{pq_feat.as_posix()}')").fetchall()}
        assert set(feats.keys()) == {"STIB_NEAR", "STIB_FAR", "STIB_RING1", "DL_HALO1"}
        assert feats["STIB_NEAR"][1] == "TRANSIT_STOP" and feats["STIB_NEAR"][4] == "stop_stib__stop_tram"
        assert feats["STIB_NEAR"][5] == "mag_bru_1" and feats["STIB_NEAR"][6] > 0 and feats["STIB_NEAR"][7] == 101 and feats["STIB_NEAR"][8] < 20.0
        assert feats["STIB_FAR"][2] == "UNKNOWN" and feats["STIB_FAR"][3] == "stop_bus" and feats["STIB_FAR"][5] is None and feats["STIB_FAR"][6] == 0
        assert feats["STIB_RING1"][5] == "mag_bru_edge" and feats["STIB_RING1"][6] > 0 and feats["STIB_RING1"][7] == 103 and feats["STIB_RING1"][8] < 45.0
        assert feats["DL_HALO1"][5] == "mag_halo1" and feats["DL_HALO1"][6] > 0 and feats["DL_HALO1"][7] == 205 and feats["DL_HALO1"][8] < 20.0

        # 7. Verify surface corridor (tram included, rail/metro excluded) & strict is_in_toi restriction on nuisances
        nuis = {r[0]: r for r in self.db.execute(f"SELECT magnet_id, n_stops, n_routes, has_tram, has_bus, dist_rail_track_m, dist_tram_track_m, dist_bus_route_m FROM read_parquet('{pq_nuis.as_posix()}')").fetchall()}
        assert set(nuis.keys()) == {"mag_bru_1", "mag_bru_2", "mag_bru_edge"}
        assert nuis["mag_bru_1"][1] == 1 and nuis["mag_bru_1"][2] == 1 and nuis["mag_bru_1"][3] is True and nuis["mag_bru_1"][4] is False
        assert nuis["mag_bru_1"][5] < 15.0 and nuis["mag_bru_1"][6] < 15.0 and 200.0 < nuis["mag_bru_1"][7] < 400.0
        assert nuis["mag_bru_2"][1] == 0 and nuis["mag_bru_2"][2] == 1 and nuis["mag_bru_2"][3] is True and nuis["mag_bru_2"][5] < 15.0
        assert nuis["mag_bru_edge"][1] == 1 and nuis["mag_bru_edge"][2] == 0

        # 8. Verify unit-mode without TOI filter, zero temp-table leak, and ring-1 inversion / h3_res8 dedup guards
        proc = EnrichGtfsLayerRes12Processor(self.db, config=cfg)
        proc.process_enrich_gtfs_layer("mock_s15_ov_mags", None, None, "t_unit_feat", "t_unit_nuis", toi_res6_ints=None)
        self.assert_count("t_unit_feat", 0)
        self.assert_count("t_unit_nuis", 5)
        caps = self.db.execute("SELECT DISTINCT dist_rail_track_m, dist_tram_track_m, dist_bus_route_m FROM t_unit_nuis").fetchall()
        assert caps == [(2000.0, 1500.0, 1000.0)]
        live_tbls = {r[0] for r in self.db.execute("SELECT table_name FROM duckdb_tables()").fetchall()}
        assert "tmp_gtfs_mag_ring9" not in live_tbls and "tmp_gtfs_halo_r8" not in live_tbls
        sql_txt = Path("core/sql/enrich_gtfs_layer_res12/01_gtfs_snapping_and_nuisances.sql").read_text(encoding="utf-8")
        py_txt = Path("core/logic_enrich_gtfs_layer_res12.py").read_text(encoding="utf-8")
        assert "tmp_gtfs_mag_ring9" not in sql_txt and "tmp_gtfs_mag_ring9" not in py_txt
        assert "route_r9_rings" in sql_txt and "stop_r9_rings" in sql_txt
        assert "SELECT DISTINCT h3_res8 FROM tmp_road_magnets" in sql_txt and "SELECT DISTINCT h3_res8 FROM tmp_road_magnets" in py_txt
