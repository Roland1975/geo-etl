# tests/tool/devex_cli/test_TOOL_DEVEX_02_infra_maps_geojson.py

import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, Dict
from unittest.mock import patch
import pytest

from config.settings import load_config
from core.logic_infra_build_isochrones_res9 import InfraBuildIsochronesRes9Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths
from core.utils.execution.exec_valhalla_h3_coverage import compute_profile_required_h3_res6
from core.utils.execution.exec_valhalla_h3_partitions import compute_required_h3_res6
from core.utils.execution.exec_valhalla_manifest_refs import format_h3_res6_partition_filename
from core.utils.execution.exec_valhalla_v3_layout import format_h3_res6_v3_partition_filename, resolve_valhalla_v3_cache_paths
from core.utils.geometry.infra_maps_geojson import build_profile_coverage_geojson
import main as etl_main
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.base_tool import BaseCLITool
from tools.export_infra_maps import ExportInfraMapsTool, export_infra_maps


class TestToolDevex02InfraMapsGeojson(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-02] Validates the 4 geojson.io infra diagnostic maps, atomic writes, guards & 3 triggers."""

    def test_TOOL_DEVEX_02_infra_maps_geojson(self) -> None:
        prod_cfg = load_config(apply_override=False)
        assert prod_cfg["global.infra_maps_dir"] == "data/infra/maps"
        assert issubclass(ExportInfraMapsTool, BaseCLITool)

        # Build isolated sandbox in self.tmp_path
        prep_dir = self.tmp_path / "infra_prepared" / "2026-11-26"
        prep_dir.mkdir(parents=True, exist_ok=True)
        pbf_path = prep_dir / "benelux_fr_de__osm.osm.pbf"
        pbf_path.write_bytes(b"FAKE_OSM_PBF_HEADER_PAYLOAD_" * 16)
        (prep_dir / "infra_prepared_manifest.json").write_text(
            json.dumps({
                "schema_version": "infra_prepared_v1", "drop_id": "2026-11-26",
                "osm_bundle_id": "benelux_fr_de__osm", "elected_reference_date": "2026-12-03",
                "bbox": [1.8, 49.3, 6.95, 51.8],
            }),
            encoding="utf-8",
        )
        ov_ds = self.tmp_path / "overture" / "active" / "brussels"
        ov_ds.mkdir(parents=True, exist_ok=True)
        (ov_ds / "dataset_manifest.json").write_text(
            json.dumps({"release": "2026-10-21.0", "dataset": "brussels", "bbox": [4.22, 50.70, 4.52, 50.93], "total_rows": 1234}),
            encoding="utf-8",
        )
        maps_dir, cache_root = self.tmp_path / "maps", self.tmp_path / "valhalla_cache"
        cfg: Dict[str, Any] = dict(prod_cfg, **{
            "global.active_countries": ["*", "BE", "LU"], "global.active_toi": "uccle_churchill",
            "global.active_gtfs_profile": "benelux_fr_de__gtfs_peak", "global.active_osm_bundle": "benelux_fr_de__osm",
            "global.valhalla_osm_pbf_path": pbf_path.as_posix(), "global.infra_prepared_dir": (self.tmp_path / "infra_prepared").as_posix(),
            "global.active_infra_drop": "2026-11-26", "global.valhalla_cache_dir": cache_root.as_posix(),
            "global.overture_base_dir": (self.tmp_path / "overture").as_posix(), "global.infra_maps_dir": maps_dir.as_posix(),
            "global.overture_datalake_bbox": [1.8, 49.3, 6.95, 51.8],
        })

        cache_info = resolve_valhalla_cache_paths(cfg)
        pid, th, gh = str(cache_info["profile_id"]), str(cache_info["tiles_hash"]), str(cache_info["gtfs_bundle_hash"])
        iso_dir = Path(cache_info["isochrones_res9_dir"])
        iso_dir.mkdir(parents=True, exist_ok=True)
        sample_tile = compute_required_h3_res6([4.34, 50.808, 4.375, 50.818])[0]
        tile_file = iso_dir / format_h3_res6_partition_filename(sample_tile, "isochrones_res9", gh)
        self.given_parquet(
            "valhalla_isochrones_res9",
            ParquetContractValidator.get_valhalla_isochrones_res9_contract(),
            [{"mode": "'pedestrian'", "origin_h3": 1, "target_res9": 2, "min_contour_min": 5, "origin_res": 9}],
            filename=tile_file.relative_to(self.tmp_path).as_posix(),
        )
        Path(cache_info["profile_manifest_path"]).write_text(
            json.dumps({
                "schema_version": "infra_v3", "cache_layout": "h3_res6_v2",
                "profile_id": pid, "tiles_hash": th, "gtfs_bundle_hash": gh,
                "tables": {"valhalla_isochrones_res9": {"tiles": {
                    sample_tile: {"status": "complete", "rows": 42, "size_bytes": 1024, "origins_r8": 3, "origins_r9": 12}
                }}},
            }),
            encoding="utf-8",
        )

        # 2. Export 4 maps and verify RFC 7946 + simplestyle-spec + atomic writes
        res = ExportInfraMapsTool(config=cfg).execute()
        assert res["maps_dir"] == maps_dir and res["profile_id"] == pid and res["tiles_hash"] == th
        assert not list(maps_dir.glob("*.tmp.*"))
        f1 = maps_dir / "01_profiles_bboxes.geojson"
        f2 = maps_dir / "02_toi_perimeters_crescendo.geojson"
        f3 = maps_dir / f"03_{pid}__{th}_coverage.geojson"
        f4 = maps_dir / "04_osm_and_overture_footprints.geojson"
        for fp in (f1, f2, f3, f4):
            assert fp.is_file() and fp.stat().st_size > 0
            fc = json.loads(fp.read_text(encoding="utf-8"))
            assert fc["type"] == "FeatureCollection" and len(fc["features"]) >= 1
            for feat in fc["features"]:
                props = feat["properties"]
                assert all(k in props for k in ("fill", "fill-opacity", "stroke", "stroke-width"))
                coords = feat["geometry"]["coordinates"][0]
                assert coords[0] == coords[-1] and len(coords) >= 4

        fc1 = json.loads(f1.read_text(encoding="utf-8"))
        assert len(fc1["features"]) >= 2
        assert fc1["features"][0]["properties"]["fill-opacity"] == 0.10
        assert fc1["features"][0]["properties"]["stroke-width"] == 2.5
        assert all(f["properties"]["fill-opacity"] == 0.0 and f["properties"]["stroke-width"] == 2.0 for f in fc1["features"][1:])

        fc2 = json.loads(f2.read_text(encoding="utf-8"))
        scale_colors = {f["properties"]["scale_order"]: f["properties"]["stroke"] for f in fc2["features"] if f["properties"]["layer"] == "toi_bbox"}
        assert len(scale_colors) >= 3 and len(set(scale_colors.values())) == len(scale_colors)

        fc3 = json.loads(f3.read_text(encoding="utf-8"))
        frame = [f for f in fc3["features"] if f["properties"]["layer"] == "profile_frame"][0]
        assert frame["properties"]["stroke"] == "#1f77b4" and frame["properties"]["cache_layout"] == "h3_res6_v2"
        cached_fs = [f for f in fc3["features"] if "h3_res6" in f["properties"] and f["properties"]["h3_res6"] == sample_tile]
        cached_f = cached_fs[0] if cached_fs else None
        assert cached_f is not None and cached_f["properties"]["fill"] == "#2ca02c" and cached_f["properties"]["rows"] == 42 and cached_f["properties"]["size_bytes"] == 1024
        assert cached_f["properties"]["origins_r8"] == 3 and cached_f["properties"]["origins_r9"] == 12
        assert cached_f["properties"]["iso_r9"] is True and cached_f["properties"]["edges_r11"] is False and cached_f["properties"]["macro_r9"] is False and cached_f["properties"]["probes_r9"] is False
        missing_fs = [f for f in fc3["features"] if f["properties"]["layer"] == "h3_res6_missing"]
        assert missing_fs and all(f["properties"]["fill"] == "#d62728" for f in missing_fs)
        exp_prof_tiles = set(compute_profile_required_h3_res6(cfg, profile_id_override=pid))
        h3_hexes = {f["properties"]["h3_res6"] for f in fc3["features"] if "h3_res6" in f["properties"]}
        assert len(exp_prof_tiles) == 2682 and h3_hexes == exp_prof_tiles and len(missing_fs) == 2681
        belgium_phantoms = set(compute_required_h3_res6(cfg["global.toi_belgium"])) - exp_prof_tiles
        assert len(belgium_phantoms) == 110 and h3_hexes.isdisjoint(belgium_phantoms)

        # 2b. v3-first coverage resolution (shared_isochrones + transit_isochrones + shared_routing/{edges,macro} + transit_probes)
        v3_info = resolve_valhalla_v3_cache_paths(cfg)
        for d_k, kind, sh_h in (("shared_isochrones_dir", "isochrones_shared", v3_info["osm_graph_hash"]), ("transit_isochrones_dir", "isochrones_transit", gh), ("edges_res11_dir", "edges_res11", v3_info["osm_graph_hash"]), ("macro_edges_res9_dir", "macro_edges_res9", v3_info["osm_graph_hash"]), ("transit_probes_res9_dir", "transit_probes_res9", gh)):
            Path(v3_info[d_k]).mkdir(parents=True, exist_ok=True)
            (Path(v3_info[d_k]) / format_h3_res6_v3_partition_filename(sample_tile, kind, str(sh_h))).write_bytes(tile_file.read_bytes())
        Path(v3_info["manifest_path"]).write_text(json.dumps({"cache_layout": "h3_res6_v3", "tables": {"shared_isochrones": {"tiles": {sample_tile: {"status": "complete", "rows": 30, "size_bytes": 700, "origins_r8": 4, "origins_r9": 10}}}}}), encoding="utf-8")
        Path(v3_info["profile_manifest_path"]).write_text(json.dumps({"cache_layout": "h3_res6_v3", "tables": {"transit_isochrones": {"tiles": {sample_tile: {"status": "complete", "rows": 12, "size_bytes": 324, "origins_r8": 2, "origins_r9": 15}}}}}), encoding="utf-8")
        fc3_v3 = build_profile_coverage_geojson(cfg, profile_id_override=pid)
        v3_frame = [f for f in fc3_v3["features"] if f["properties"]["layer"] == "profile_frame"][0]
        assert v3_frame["properties"]["cache_layout"] == "h3_res6_v3" and v3_frame["properties"]["osm_graph_hash"] == str(v3_info["osm_graph_hash"])
        v3_tile = [f for f in fc3_v3["features"] if "h3_res6" in f["properties"] and f["properties"]["h3_res6"] == sample_tile][0]["properties"]
        assert v3_tile["fill"] == "#2ca02c" and v3_tile["status"] == "complete" and v3_tile["fill-opacity"] == 0.45
        assert v3_tile["rows"] == 42 and v3_tile["size_bytes"] == 1024 and v3_tile["origins_r8"] == 4 and v3_tile["origins_r9"] == 15
        assert all(v3_tile[k] is True for k in ("iso_r9", "shared_iso", "transit_iso", "edges_r11", "macro_r9", "probes_r9"))

        fc4 = json.loads(f4.read_text(encoding="utf-8"))
        layer_seq4 = [f["properties"]["layer"] for f in fc4["features"]]
        bbox_layers4 = {"osm_prepared_bbox", "overture_datalake_bbox", "overture_dataset_bbox"}
        assert (bbox_layers4 | {"toi_admin_polygon", "toi_halo_envelope"}).issubset(set(layer_seq4))
        halo_idxs = [i for i, lyr in enumerate(layer_seq4) if lyr == "toi_halo_envelope"]
        admin_idxs = [i for i, lyr in enumerate(layer_seq4) if lyr == "toi_admin_polygon"]
        bbox_idxs = [i for i, lyr in enumerate(layer_seq4) if lyr in bbox_layers4]
        assert max(halo_idxs) < min(admin_idxs) and max(admin_idxs) < min(bbox_idxs)
        assert all(f["properties"]["fill-opacity"] == 0.05 for f in fc4["features"] if f["properties"]["layer"] == "toi_halo_envelope")
        assert all(f["properties"]["fill-opacity"] == 0.12 for f in fc4["features"] if f["properties"]["layer"] == "toi_admin_polygon")
        assert all(f["properties"]["fill-opacity"] == 0.0 for f in fc4["features"] if f["properties"]["layer"] in bbox_layers4)

        # 3. Fail-Fast guards [TOOL-DEVEX-02]
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-02\]"):
            export_infra_maps(cfg, profile_override="unknown_profile_xyz")
        bad_cfg = dict(cfg)
        bad_cfg["global.infra_maps_dir"] = "   "
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-02\]"):
            export_infra_maps(bad_cfg)

        # 4. Trigger #1 (InfraBuildIsochronesRes9Processor): fires when isolated, skips when relative vs abs manifest
        abs_manifest = self.tmp_path / "manifests" / "infra_manifest.json"
        for maps_val, expect_calls in ((maps_dir.as_posix(), 1), ("data/infra/maps", 0)):
            t1_cfg = dict(cfg)
            t1_cfg["global.infra_maps_dir"] = maps_val
            t1_cfg["infra_build_isochrones_res9.force_rebuild_isochrones"] = False
            t1_cfg["infra_build_isochrones_res9.prune_obsolete_cache"] = False
            t1_cfg["infra_build_isochrones_res9.export_ascii_reports"] = False
            proc = InfraBuildIsochronesRes9Processor(self.db, config=t1_cfg)
            with (
                patch.object(proc, "_inspect_pyramid_coverage", return_value=([], [sample_tile], [], 2.5, True)),
                patch.object(proc, "publish_infra_manifest_atomic", return_value=abs_manifest),
                patch("core.logic_infra_build_isochrones_res9.export_infra_maps", return_value={"maps_dir": maps_dir}) as m_exp,
            ):
                summ = proc.process_build_isochrones_res9(self.tmp_path / "INFRA_run", self.tmp_path / "out")
            assert m_exp.call_count == expect_calls
            assert summ["infra_maps_dir"] == (maps_dir.as_posix() if expect_calls else "skipped")

        # 5. Trigger #2 (main.main): fires on ISO DAG for real TOI in tmp_path, skips on test_toi
        for toi_val, expect_calls in (("uccle_churchill", 1), ("test_toi", 0)):
            m_cfg = dict(cfg)
            m_cfg["global.active_toi"] = toi_val
            m_cfg["global.output_base_dir"] = (self.tmp_path / f"runs_{toi_val}").as_posix()
            m_cfg["dags.iso.requires_infra_preflight"] = False
            m_cfg["dags.iso.requires_overture_preflight"] = False
            m_cfg["dags.iso.requires_footprint_preflight"] = False
            with (
                patch.object(etl_main, "freeze_run_artifacts"),
                patch.object(etl_main, "execute_dag_stages"),
                patch.object(etl_main, "clean_temp_spill"),
                patch.object(etl_main, "export_infra_maps", return_value={"maps_dir": maps_dir}) as m_iso_exp,
            ):
                etl_main.main(dag_name="iso", config=m_cfg)
            assert m_iso_exp.call_count == expect_calls

        # 6. Trigger #3 (CLI standalone without PYTHONPATH + Makefile dry-run)
        no_py_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        cli_help = subprocess.run([sys.executable, "tools/export_infra_maps.py", "--help"], capture_output=True, text=True, check=False, env=no_py_env)
        assert cli_help.returncode == 0 and "--profile" in cli_help.stdout
        mk_dry = subprocess.run(["make", "-n", "infra-map", "profile=benelux_fr_de__gtfs_peak"], capture_output=True, text=True, check=False)
        assert mk_dry.returncode == 0 and '--profile \\"benelux_fr_de__gtfs_peak\\"' in mk_dry.stdout
