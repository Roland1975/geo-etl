# tests/reg/valhalla/test_GLOBAL_ARC_52_infra_audit_drop_and_crescendo.py

import csv
import hashlib
import json
from pathlib import Path
import struct
import subprocess
from typing import Any, Dict, List
import zipfile
import pyarrow.parquet as pq
import pytest

from config.settings import load_config
from core.logic_infra_audit_drop import InfraAuditDropProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.config.ssot_footprint_resolver import resolve_toi_context
from core.utils.dag.dag_stage_paths import get_stage_dir_name
from core.utils.execution.exec_gtfs_profiles import load_gtfs_profiles_cfg
from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths
from core.utils.execution.exec_valhalla_h3_coverage import compute_toi_required_h3_res6
from core.utils.execution.exec_valhalla_v3_layout import resolve_valhalla_v3_cache_paths
from executors import exec_infra_audit_drop
from tests.base_test import BaseGeoETLTest
from tools.mixins.audit_workspace.mixin_csv_sovereignty_auditor import CsvSovereigntyAuditorMixin
from tools.prepare_infra_sources import PrepareInfraSourcesTool


class TestGlobalArc52InfraAuditDropAndCrescendo(BaseGeoETLTest):
    """[GLOBAL-ARC-52] [GLOBAL-ARC-32] [GLOBAL-DEF-TOI] [REG-GEN-DAT-01] Validates READ_ONLY infra_audit_drop, profiles & scale_order."""

    def test_GLOBAL_ARC_52_infra_audit_drop_and_crescendo(self) -> None:
        prod_cfg = load_config(apply_override=False)
        drop_id = "2026-11-26"
        sim_root = self.tmp_path / "sim_infra_audit"
        drops_dir, prep_dir, infra_root = sim_root / "drops", sim_root / "infra/prepared", sim_root / "infra"
        osm_dir, gtfs_root = drops_dir / drop_id / "osm", drops_dir / drop_id / "gtfs"
        osm_dir.mkdir(parents=True, exist_ok=True)

        # Minimal protobuf OSMHeader encoder (varint + zigzag) for synthetic BBOX PBFs
        enc_v = lambda n: bytes(((n >> (7 * i)) & 0x7F) | (0x80 if (n >> (7 * (i + 1))) else 0) for i in range(max(1, (n.bit_length() + 6) // 7)))
        enc_pbf = lambda l, b, r, t: (lambda hb: (lambda blob: (lambda bh: struct.pack(">I", len(bh)) + bh + blob)(
            b"\x0a" + enc_v(9) + b"OSMHeader\x18" + enc_v(len(blob))
        ))(b"\x0a" + enc_v(len(hb)) + hb))(
            b"\x0a" + enc_v(len(bb := b"".join(
                bytes([(fn << 3)]) + enc_v((int(round(v * 1e9)) << 1) ^ (int(round(v * 1e9)) >> 63))
                for fn, v in ((1, l), (2, r), (3, t), (4, b))
            ))) + bb
        )
        pbf_in = enc_pbf(3.0, 50.0, 5.5, 51.0)
        pbf_out = enc_pbf(8.0, 47.5, 9.0, 48.5)
        for name, data in (
            ("be_all__belgium.osm.pbf", pbf_in), ("lu_all__lux.osm.pbf", pbf_in), ("fr_nord__nord.osm.pbf", pbf_in),
            ("nl_limburg__limburg.osm.pbf", pbf_in), ("de_nrw__nrw.osm.pbf", pbf_in), ("fr_alsace__alsace.osm.pbf", pbf_out),
        ):
            (osm_dir / name).write_bytes(data)

        gtfs_csv_p = sim_root / "gtfs_sources_cfg.csv"
        gtfs_csv_p.write_text(
            "operator_name,country_iso2,folder_name,id_prefix,enabled,default_stop_label,default_route_label,rail_fallback_mode,prune_polygon_scope,fallback_line_label,extra_rail_filters,min_valid_stops,min_valid_trips,raw_source_key,source_agency_id_filter,exclude_agency_ids_pipe,contract_ref,code_entrypoint,notes\n"
            "BE_OP,BE,be_op,be_,true,stop_bus,route_bus,NONE,INHERIT,NONE,NONE,1,1,be_gtfs,ALL,NONE,NONE,core/logic_infra_prep_gtfs.py,t\n"
            "LU_OP,LU,lu_op,lu_,true,stop_bus,route_bus,NONE,INHERIT,NONE,NONE,1,1,lu_gtfs,ALL,NONE,NONE,core/logic_infra_prep_gtfs.py,t\n"
            "FR_OP,FR,fr_op,fr_,true,stop_bus,route_bus,NONE,INHERIT,NONE,NONE,1,1,fr_gtfs,ALL,NONE,NONE,core/logic_infra_prep_gtfs.py,t\n"
            "NL_OP,NL,nl_op,nl_,true,stop_bus,route_bus,NONE,INHERIT,NONE,NONE,1,1,nl_gtfs,ALL,NONE,NONE,core/logic_infra_prep_gtfs.py,t\n"
            "DE_OP,DE,de_op,de_,true,stop_bus,route_bus,NONE,INHERIT,NONE,NONE,1,1,de_gtfs,ALL,NONE,NONE,core/logic_infra_prep_gtfs.py,t\n",
            encoding="utf-8",
        )
        for iso, key, end_d in (("be", "be_gtfs", "20270101"), ("lu", "lu_gtfs", "20270101"), ("fr", "fr_gtfs", "20270101"), ("nl", "nl_gtfs", "20270101"), ("de", "de_gtfs", "20270101"), ("fr", "sncf_ter_legacy", "20240414")):
            zdir = gtfs_root / iso
            zdir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(zdir / f"{key}__feed.zip", "w") as zf:
                for fn, txt in (("stops.txt", "stop_id,stop_name,stop_lat,stop_lon\ns1,A,50.84,4.35\n"), ("routes.txt", "route_id,agency_id,route_type\nr1,a1,3\n"), ("trips.txt", "route_id,service_id,trip_id\nr1,svc1,t1\n"), ("stop_times.txt", "trip_id,stop_id,stop_sequence\nt1,s1,1\n"), ("calendar.txt", f"service_id,monday,start_date,end_date\nsvc1,1,20240101,{end_d}\n")):
                    zf.writestr(fn, txt)

        cfg: Dict[str, Any] = dict(prod_cfg, **{
            "engine.mode": "memory", "global.infra_raw_drops_dir": drops_dir.as_posix(), "global.infra_prepared_dir": prep_dir.as_posix(),
            "global.active_infra_drop": drop_id, "global.gtfs_sources_cfg_csv": gtfs_csv_p.as_posix(), "global.gtfs_patched_base_dir": (infra_root / "gtfs_patched").as_posix(),
            "global.transit_baseline_dir": (infra_root / "transit_baseline").as_posix(), "global.valhalla_tiles_base_dir": (infra_root / "valhalla_tiles").as_posix(),
            "global.valhalla_cache_dir": (infra_root / "valhalla_cache").as_posix(), "global.infra_manifest_path": (infra_root / "manifests/infra_manifest.json").as_posix(),
            "infra_audit_drop.audit_profile_override": "", "infra_audit_drop.fail_on_audit_error": True, "infra_audit_drop.export_ascii_reports": True,
        })

        # 1) Control 1 & READ_ONLY guarantee (zero files created under infra_root)
        before_snap = sorted(p.relative_to(infra_root).as_posix() for p in infra_root.rglob("*")) if infra_root.exists() else []
        proc = InfraAuditDropProcessor(self.db, config=cfg)
        res_all = proc.run_audit_drop()
        after_snap = sorted(p.relative_to(infra_root).as_posix() for p in infra_root.rglob("*")) if infra_root.exists() else []
        assert before_snap == after_snap == []
        assert res_all["fail_count"] == 0 and res_all["prepared_up_to_date"] is False
        by_key = {(r["check_scope"], r["item_key"]): r for r in res_all["rows"]}
        assert by_key[("osm", "fr_alsace")]["status"] == "WARN" and by_key[("osm", "fr_alsace")]["action_plan"] == "EXCLUDED_OUT_OF_BBOX"
        assert by_key[("gtfs", "sncf_ter_legacy")]["status"] == "WARN" and by_key[("gtfs", "sncf_ter_legacy")]["action_plan"] == "EXCLUDED_EXPIRED"
        assert all(by_key[("country_coverage", f"country_{c}")]["status"] == "OK" for c in ("BE", "LU", "FR", "NL", "DE"))
        assert by_key[("prepared_state", f"infra_prepared:{drop_id}")]["action_plan"] == "PREPARE_REQUIRED"
        cov_rows_3c = [r for r in res_all["rows"] if r["check_scope"] == "toi_infra_coverage"]
        assert cov_rows_3c and all(r["status"] == "OK" and r["action_plan"] == "COVERED" for r in cov_rows_3c)
        assert "[CONTROL 3C] TOI GEOMETRY & CATALOG GTFS OPERATORS COVERAGE" in res_all["report_text"]
        be_geom = {r["item_key"]: r for r in proc.audit_toi_profile_coverage(load_gtfs_profiles_cfg(cfg)["weekday_peak_0800"], "deadbeef", "cafebabe")}
        for item_k in ("S5:luxembourg@weekday_peak_0800", "S4:arlon_luxembourg@weekday_peak_0800"):
            assert be_geom[item_k]["status"] == "FAIL" and be_geom[item_k]["action_plan"] == "FIX_PROFILE_GEOMETRY_COVERAGE" and "central_hub_outside_profile_polygon" in be_geom[item_k]["details"]
        assert be_geom["S2:brussels@weekday_peak_0800"]["status"] == "OK" and be_geom["S2:brussels@weekday_peak_0800"]["action_plan"] == "COVERED"
        inc_root = sim_root / "infra_incomplete"
        (inc_root / "transit_baseline" / "activehash").mkdir(parents=True, exist_ok=True)
        (inc_root / "transit_baseline" / "activehash" / "transit_baseline_manifest.json").write_text(json.dumps({"operators_resolved": [{"operator_name": o} for o in ("BE_OP", "FR_OP", "NL_OP", "DE_OP")]}), encoding="utf-8")
        inc_proc = InfraAuditDropProcessor(self.db, config=dict(cfg, **{"global.transit_baseline_dir": (inc_root / "transit_baseline").as_posix()}))
        inc_rows = {r["item_key"]: r for r in inc_proc.audit_toi_profile_coverage(load_gtfs_profiles_cfg(cfg)["benelux_fr_de__gtfs_peak"], "deadbeef", "cafebabe", active_gtfs_hash="activehash")}
        assert inc_rows["S2:brussels@benelux_fr_de__gtfs_peak"]["status"] == "WARN" and inc_rows["S2:brussels@benelux_fr_de__gtfs_peak"]["action_plan"] == "REBUILD_GTFS_BUNDLE" and "LU_OP" in inc_rows["S2:brussels@benelux_fr_de__gtfs_peak"]["details"]

        # 2) Control 2 (profile filter & mono-profile SSOT governance)
        assert res_all["profiles"] == ["benelux_fr_de__gtfs_offpeak", "benelux_fr_de__gtfs_peak"]
        res_peak = proc.run_audit_drop(profile_override="benelux_fr_de__gtfs_peak")
        assert res_peak["profiles"] == ["benelux_fr_de__gtfs_peak"]
        assert str(prod_cfg["global.active_gtfs_profile"]).strip().strip('"') == "benelux_fr_de__gtfs_peak"
        real_profiles = load_gtfs_profiles_cfg(prod_cfg)
        assert sorted(k for k, v in real_profiles.items() if v["enabled"]) == ["benelux_fr_de__gtfs_offpeak", "benelux_fr_de__gtfs_peak"]

        # 3) Control 3 (PREPARED_UP_TO_DATE, monotonic scale_order, executor Parquet 9 cols, CLI & Makefile)
        (prep_dir / drop_id / "gtfs_normalized").mkdir(parents=True, exist_ok=True)
        (prep_dir / drop_id / "benelux_fr_de__osm.osm.pbf").write_bytes(pbf_in)
        pbf_sha = {k: hashlib.sha256(pbf_in).hexdigest() for k in ("be_all", "lu_all", "fr_nord", "nl_limburg", "de_nrw")}
        gtfs_sha = {k: hashlib.sha256((gtfs_root / k[:2] / f"{k}__feed.zip").read_bytes()).hexdigest() for k in ("be_gtfs", "lu_gtfs", "fr_gtfs", "nl_gtfs", "de_gtfs")}
        (prep_dir / drop_id / "infra_prepared_manifest.json").write_text(
            json.dumps({"schema_version": "infra_prepared_v1", "drop_id": drop_id, "pbf_inputs_sha256": pbf_sha, "gtfs_inputs_sha256": gtfs_sha}), encoding="utf-8",
        )
        res_up = proc.run_audit_drop(profile_override="benelux_fr_de__gtfs_peak")
        assert res_up["prepared_up_to_date"] is True
        up_by_key = {(r["check_scope"], r["item_key"]): r for r in res_up["rows"]}
        assert up_by_key[("stage_plan", "infra_prepare@benelux_fr_de__gtfs_peak")]["action_plan"] == "SKIP"
        assert up_by_key[("stage_plan", "infra_prep_gtfs@benelux_fr_de__gtfs_peak")]["action_plan"] == "REBUILD"
        h3_rows = [r for r in res_up["rows"] if r["check_scope"] == "h3_res6_toi"]
        h3_keys = [(int(r["item_key"].split(":", 1)[0][1:]), r["item_key"].split(":", 1)[1].split("@", 1)[0]) for r in h3_rows]
        assert h3_keys == sorted(h3_keys) and h3_keys[0] == (1, "uccle_churchill") and (5, "luxembourg") in h3_keys
        prof_r = up_by_key[("h3_res6_profile", "PROFILE:benelux_fr_de__gtfs_peak")]
        assert prof_r["size_bytes"] == 2682 and "scope=BE_CROSSBORDER_HALO" in prof_r["details"] and "iso=0/2682" in prof_r["details"]
        assert "PROFILE:benelux_fr_de__gtfs_peak" in res_up["report_text"] and len(h3_rows) == 25
        h3_sz = {r["item_key"].split(":", 1)[1].split("@", 1)[0]: r["size_bytes"] for r in h3_rows}
        assert h3_sz["brussels"] == 28 and h3_sz["arlon_luxembourg"] == 129 and h3_sz["lux_saar_lorraine_triborder"] == 588 and h3_sz["belgium"] == 2237 and h3_sz["luxembourg"] == 184 and h3_sz["benelux_fr_de"] == 2682

        run_dir = self.tmp_path / "run_infra_audit"
        exec_infra_audit_drop.run(cfg, run_dir, "infra_audit_drop", {})
        st_dir = run_dir / get_stage_dir_name(cfg, "infra_audit_drop")
        pq_path = st_dir / "infra_audit_drop_report.parquet"
        assert pq_path.is_file() and (st_dir / "reports/infra_audit_drop_report.txt").is_file() and len(pq.read_schema(pq_path).names) == 9
        assert ParquetContractValidator.validate_file(self.db, pq_path, ParquetContractValidator.get_infra_audit_drop_report_contract(), require_misc=False, rule_tag="[GLOBAL-ARC-36]")
        assert PrepareInfraSourcesTool(config=cfg).execute(audit=True, drop=drop_id, profile="benelux_fr_de__gtfs_peak") == 0
        dry_mk = subprocess.run(["make", "-n", "infra-audit", f"drop={drop_id}", "profile=benelux_fr_de__gtfs_peak"], capture_output=True, text=True, check=True)
        assert "prepare_infra_sources.py --audit" in dry_mk.stdout and "--profile" in dry_mk.stdout

        # 3a) v3-first cache resolution (peak 40/45/50/55 SKIP + KEEP_CACHE; offpeak shared 40/50 SKIP + BUILD_DELTA) & v2 fallback
        uccle_tiles = compute_toi_required_h3_res6(cfg, toi_slug="uccle_churchill", profile_id_override="benelux_fr_de__gtfs_peak")
        v3p = resolve_valhalla_v3_cache_paths(dict(cfg, **{"global.active_gtfs_profile": "benelux_fr_de__gtfs_peak", "global.active_osm_bundle": "benelux_fr_de__osm", "global.osm_release": drop_id, "global.gtfs_release": drop_id}))
        for d_k in ("shared_isochrones_dir", "transit_isochrones_dir", "edges_res11_dir", "macro_edges_res9_dir", "transit_probes_res9_dir"):
            Path(v3p[d_k]).mkdir(parents=True, exist_ok=True)
            for t_hex in uccle_tiles: (Path(v3p[d_k]) / f"h3_res6={t_hex}.parquet").write_bytes(b"")
        Path(v3p["manifest_path"]).write_text(json.dumps({"cache_layout": "h3_res6_v3", "tables": {"shared_isochrones": {}, "edges_res11_cache": {}, "macro_edges_res9_cache": {}}}), encoding="utf-8")
        Path(v3p["profile_manifest_path"]).write_text(json.dumps({"cache_layout": "h3_res6_v3", "tables": {"transit_isochrones": {}, "transit_probes_res9_cache": {}}}), encoding="utf-8")
        v3_k = {(r["check_scope"], r["item_key"]): r for r in proc.run_audit_drop()["rows"]}
        assert all(v3_k[("stage_plan", f"{s}@benelux_fr_de__gtfs_peak")]["action_plan"] == "SKIP" for s in ("infra_build_isochrones_res9", "infra_build_transit_isochrones", "infra_build_routing_pillars", "infra_build_transit_probes"))
        assert v3_k[("h3_res6_toi", "S1:uccle_churchill@benelux_fr_de__gtfs_peak")]["action_plan"] == "KEEP_CACHE" and "iso=3/3 shared_iso=3/3 transit_iso=3/3 edges=3/3 macro=3/3 probes=3/3" in v3_k[("h3_res6_toi", "S1:uccle_churchill@benelux_fr_de__gtfs_peak")]["details"]
        assert all(v3_k[("stage_plan", f"{s}@benelux_fr_de__gtfs_offpeak")]["action_plan"] == "SKIP" for s in ("infra_build_isochrones_res9", "infra_build_routing_pillars"))
        assert all(v3_k[("stage_plan", f"{s}@benelux_fr_de__gtfs_offpeak")]["action_plan"] == "REBUILD" for s in ("infra_build_transit_isochrones", "infra_build_transit_probes"))
        assert v3_k[("h3_res6_toi", "S1:uccle_churchill@benelux_fr_de__gtfs_offpeak")]["action_plan"] == "BUILD_DELTA" and "shared_iso=3/3 transit_iso=0/3 edges=3/3 macro=3/3 probes=0/3" in v3_k[("h3_res6_toi", "S1:uccle_churchill@benelux_fr_de__gtfs_offpeak")]["details"]
        v2_cfg = dict(cfg, **{"global.valhalla_cache_dir": (sim_root / "valhalla_cache_v2").as_posix()})
        v2p = resolve_valhalla_cache_paths(dict(v2_cfg, **{"global.active_gtfs_profile": "benelux_fr_de__gtfs_peak", "global.active_osm_bundle": "benelux_fr_de__osm", "global.osm_release": drop_id, "global.gtfs_release": drop_id}))
        Path(v2p["isochrones_res9_dir"]).mkdir(parents=True, exist_ok=True)
        for t_hex in uccle_tiles: (Path(v2p["isochrones_res9_dir"]) / f"h3_res6={t_hex}.parquet").write_bytes(b"")
        Path(v2p["manifest_path"]).write_text(json.dumps({"cache_layout": "h3_res6_v2", "tables": {}}), encoding="utf-8")
        Path(v2p["profile_manifest_path"]).write_text(json.dumps({"cache_layout": "h3_res6_v2", "tables": {}}), encoding="utf-8")
        v2_k = {(r["check_scope"], r["item_key"]): r for r in InfraAuditDropProcessor(self.db, config=v2_cfg).run_audit_drop(profile_override="benelux_fr_de__gtfs_peak")["rows"]}
        assert "layout=h3_res6_v2" in v2_k[("stage_plan", "infra_build_isochrones_res9@benelux_fr_de__gtfs_peak")]["details"] and v2_k[("h3_res6_toi", "S1:uccle_churchill@benelux_fr_de__gtfs_peak")]["action_plan"] == "KEEP_CACHE"

        # 3b) Blocking FAIL cases: corrupt ZIP + expired active ZIP
        (gtfs_root / "be/be_gtfs__feed.zip").write_bytes(b"NOT_A_ZIP")
        with zipfile.ZipFile(gtfs_root / "lu/lu_gtfs__feed.zip", "w") as zf:
            for fn, txt in (("stops.txt", "stop_id,stop_name,stop_lat,stop_lon\ns1,A,50.84,4.35\n"), ("routes.txt", "route_id,agency_id,route_type\nr1,a1,3\n"), ("trips.txt", "route_id,service_id,trip_id\nr1,svc1,t1\n"), ("stop_times.txt", "trip_id,stop_id,stop_sequence\nt1,s1,1\n"), ("calendar.txt", "service_id,monday,start_date,end_date\nsvc1,1,20230101,20240101\n")):
                zf.writestr(fn, txt)
        res_bad = proc.run_audit_drop(profile_override="benelux_fr_de__gtfs_peak")
        bad_k = {(r["check_scope"], r["item_key"]): r for r in res_bad["rows"]}
        assert res_bad["fail_count"] > 0
        assert bad_k[("gtfs", "be_gtfs")]["status"] == "FAIL" and bad_k[("gtfs", "be_gtfs")]["action_plan"] == "FIX_RAW_DROP"
        assert bad_k[("gtfs", "lu_gtfs")]["status"] == "FAIL" and bad_k[("gtfs", "lu_gtfs")]["action_plan"] == "REPLACE_EXPIRED_GTFS"
        assert PrepareInfraSourcesTool(config=cfg).execute(audit=True, drop=drop_id, profile="benelux_fr_de__gtfs_peak") == 1

        # 4) Crescendo scale_order (1..6) on all 30 real perimeters + Fail-Fast & CSV enum audit
        expected_tiers = {"uccle_churchill": 1, "brussels": 2, "hainaut": 3, "eupen_aachen": 3, "arlon_luxembourg": 4, "lux_saar_lorraine_triborder": 4, "belgium": 5, "luxembourg": 5, "benelux_border_corridor": 6, "benelux_fr_de": 6}
        p_lines = [ln for ln in Path("config/csv/perimeters_toi_cfg.csv").read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        all_rows = list(csv.DictReader(p_lines))
        assert len(all_rows) == 30
        for row in all_rows:
            spec = resolve_toi_context(prod_cfg, toi_slug=row["toi_slug"].strip(), require_enabled=False)
            assert spec is not None and 1 <= int(spec["scale_order"]) <= 6
            if spec["toi_slug"] in expected_tiers: assert spec["scale_order"] == expected_tiers[spec["toi_slug"]]
        for bad_val in ("0", "7", "abc"):
            bad_csv = self.tmp_path / f"bad_scale_{bad_val}.csv"
            bad_csv.write_text("toi_slug,min_lon,min_lat,max_lon,max_lat,active_countries_pipe,default_country_iso2,default_region_scope,metric_crs,halo_buffer_km,central_hub_lat,central_hub_lon,valhalla_probe_origin_lat,valhalla_probe_origin_lon,valhalla_probe_target_lat,valhalla_probe_target_lon,osm_bundle_id,default_gtfs_profile,scale_order,enabled,contract_ref,code_entrypoint\n" f"bad_toi,4.34,50.80,4.37,50.82,*|BE,BE,BE-BRU,EPSG:3035,0.0,50.84,4.35,50.84,4.35,50.81,4.35,benelux_fr_de__osm,benelux_fr_de__gtfs_peak,{bad_val},true,NONE,core/utils/geometry/halo_envelope.py\n", encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[GLOBAL-DEF-TOI\]"):
                resolve_toi_context(dict(prod_cfg, **{"global.perimeters_toi_cfg_csv": bad_csv.as_posix()}), toi_slug="bad_toi", require_enabled=False)
        fk_issues: List[str] = CsvSovereigntyAuditorMixin._collect_csv_fk_issues(Path("."), {"perimeters_toi_cfg.csv": [{"toi_slug": "x", "scale_order": "9", "metric_crs": "EPSG:3035", "default_gtfs_profile": "benelux_fr_de__gtfs_peak", "osm_bundle_id": "benelux_fr_de__osm"}]})
        assert any("invalid scale_order values" in msg for msg in fk_issues)
