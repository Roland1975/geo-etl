# tests/reg/super_entity/test_REG_SUPER_01_stage19_disk_spill_and_presorted_merge.py

from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch
import h3.api.basic_int as h3_int
import pyarrow.parquet as pq

from core.logic_snap_facade_entities_res12 import SnapFacadeEntitiesRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_build_road_magnets_res12 import run as run_build_road_magnets_res12
from executors.exec_snap_facade_entities_res12 import run as run_snap_facade_entities_res12
from executors.mixins.base_executor.mixin_export_audit import ExportAndAuditMixin
from tests.base_test import BaseGeoETLTest
from tests.reg.super_entity.mixin_super_entity import SuperEntitySuiteMixin


class TestRegSuper01Stage19DiskSpillAndPresortedMerge(SuperEntitySuiteMixin, BaseGeoETLTest):
    """
    [REG-SUPER-01], [GLOBAL-ARC-28], [GLOBAL-ARC-43] & [GLOBAL-ARC-50] Validates Stage 19 disk-spill
    8-quantile pre-sorted partitioning, O(1) streaming ParquetWriter merge, disk-vs-memory parity,
    ZSTD/contract/Z-Order compliance, and snap_final_spill workspace cleanup.
    """

    def test_REG_SUPER_01_stage19_disk_spill_and_presorted_merge(self) -> None:
        register_core_spatial_udfs(self.db)
        run_dir, stage_dirs = self.setup_super_entity_run_inputs()
        ent_dir = get_stage_run_dir(self.config, run_dir, "build_entity_store")
        clip_dir = get_stage_run_dir(self.config, run_dir, "build_entity_clipped_store")
        for d in (ent_dir, clip_dir):
            d.mkdir(parents=True, exist_ok=True)

        h3_row = self.db.execute(
            "SELECT h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 9)::BIGINT, "
            "h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 8)::BIGINT, "
            "h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 10)::BIGINT "
            "FROM (SELECT ST_Transform(ST_Point(3924030, 3093010), 'EPSG:3035', 'OGC:CRS84', true) AS w)"
        ).fetchone()
        assert h3_row is not None
        true_c9, true_c8, true_c10 = int(h3_row[0]), int(h3_row[1]), int(h3_row[2])
        nb_r8 = [int(c) for c in sorted(h3_int.grid_disk(true_c8, 1)) if int(c) != true_c8][:3]
        h3_base = {"h3_cell": f"{true_c9}::BIGINT", "h3_res8": f"[{true_c8}]::BIGINT[]", "h3_res9": f"[{true_c9}]::BIGINT[]", "h3_res10": f"[{true_c10}]::BIGINT[]"}
        h3_multi = {"h3_cell": f"{true_c9}::BIGINT", "h3_res8": f"[{true_c8}]::BIGINT[]", "h3_res9": f"[{true_c9}]::BIGINT[]", "h3_res10": f"[{true_c10}, {true_c10 + 1}]::BIGINT[]"}
        unsnapped_rows = [
            {
                "id": f"'bld_unsnapped_{idx}'", "entity_id": f"'bld_unsnapped_{idx}'", "has_name": "FALSE",
                "geometry": f"ST_Multi(ST_GeomFromText('POLYGON(({3924400 + idx * 30} 3093400, {3924400 + idx * 30} 3093420, {3924420 + idx * 30} 3093420, {3924420 + idx * 30} 3093400, {3924400 + idx * 30} 3093400))'))::GEOMETRY('EPSG:3035')",
                "theme": "'buildings'", "type": "'building'", "misc": "{'name': '', 'subtype': 'residential', 'class': 'house'}",
                "h3_cell": f"{int(h3_int.cell_to_center_child(r8_val, 9))}::BIGINT",
                "h3_res8": f"[{r8_val}]::BIGINT[]",
                "h3_res9": f"[{int(h3_int.cell_to_center_child(r8_val, 9))}]::BIGINT[]",
                "h3_res10": f"[{int(h3_int.cell_to_center_child(r8_val, 10))}]::BIGINT[]",
            }
            for idx, r8_val in enumerate(nb_r8, start=1)
        ]

        self.db.execute("DROP TABLE IF EXISTS flt_bld; DROP TABLE IF EXISTS flt_road;")
        self.given_master_table(
            "flt_bld",
            rows=[
                {"id": "'bld_comm_1'", "entity_id": "'bld_comm'", "has_name": "FALSE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924000 3093000, 3924000 3093020, 3924020 3093020, 3924020 3093000, 3924000 3093000))'))::GEOMETRY('EPSG:3035')", "theme": "'buildings'", "type": "'building'", "misc": "{'name': '', 'subtype': '', 'class': ''}", **h3_multi},
                {"id": "'bld_edu_1'", "entity_id": "'bld_edu'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924020 3093000, 3924020 3093030, 3924050 3093030, 3924050 3093000, 3924020 3093000))'))::GEOMETRY('EPSG:3035')", "theme": "'buildings'", "type": "'building'", "misc": "{'name': 'Collège Saint-Pierre', 'subtype': 'education', 'class': 'school'}", **h3_multi},
                {"id": "'bld_north_1'", "entity_id": "'bld_north_1'", "has_name": "FALSE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924010 3093055, 3924010 3093070, 3924025 3093070, 3924025 3093055, 3924010 3093055))'))::GEOMETRY('EPSG:3035')", "theme": "'buildings'", "type": "'building'", "misc": "{'name': '', 'subtype': 'residential', 'class': 'house'}", **h3_multi},
                {"id": "'bld_north_2'", "entity_id": "'bld_north_2'", "has_name": "FALSE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924010 3093080, 3924010 3093095, 3924025 3093095, 3924025 3093080, 3924010 3093080))'))::GEOMETRY('EPSG:3035')", "theme": "'buildings'", "type": "'building'", "misc": "{'name': '', 'subtype': 'residential', 'class': 'house'}", **h3_multi},
                *unsnapped_rows,
            ],
            resolutions=[8, 9, 10], include_siblings=True, metric_crs="EPSG:3035",
        )
        self.given_master_table(
            "flt_road",
            rows=[
                {"id": "'seg_stalle_1'", "entity_id": "'seg_stalle'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(3924030 3093000, 3924030 3093100)'))::GEOMETRY('EPSG:3035')", "theme": "'transportation'", "type": "'segment'", "misc": "{'name': 'Rue de Stalle - Stallestraat', 'name_fr': 'Rue de Stalle', 'name_nl': 'Stallestraat', 'class': 'secondary', 'subclass': 'street'}", **h3_base},
                {"id": "'seg_cross_1'", "entity_id": "'seg_cross'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(3924030 3093005, 3924031 3093025)'))::GEOMETRY('EPSG:3035')", "theme": "'transportation'", "type": "'segment'", "misc": "{'name': 'Rue Croisée - Kruisstraat', 'name_fr': 'Rue Croisée', 'name_nl': 'Kruisstraat', 'class': 'residential', 'subclass': 'street'}", **h3_base},
            ],
            resolutions=[8, 9, 10], include_siblings=True, metric_crs="EPSG:3035",
        )
        self.db.execute(f"COPY flt_bld TO '{(stage_dirs['filter_entity_store'] / 'buildings_building.parquet').as_posix()}' (FORMAT PARQUET)")
        for tbl, fname in (
            ("flt_lu", "base_land_use.parquet"), ("flt_addr", "addresses_address.parquet"),
            ("flt_poi", "places_place.parquet"), ("flt_road", "transportation_segment.parquet"),
            ("flt_route", "transit_route.parquet"),
        ):
            self.db.execute(f"UPDATE {tbl} SET h3_cell = {true_c9}::BIGINT, h3_res8 = [{true_c8}]::BIGINT[], h3_res9 = [{true_c9}]::BIGINT[]")
            self.db.execute(f"COPY {tbl} TO '{(stage_dirs['filter_entity_store'] / fname).as_posix()}' (FORMAT PARQUET)")

        self.db.execute(f"UPDATE div_bridge SET h3_cell = {true_c9}::BIGINT, parent_h3_cell = {true_c8}::BIGINT")
        self.db.execute(f"COPY div_bridge TO '{(stage_dirs['derived_divisions'] / 'division_h3_res9_bridge.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY flt_bld TO '{(ent_dir / 'buildings_building.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY flt_road TO '{(clip_dir / 'transportation_segment.parquet').as_posix()}' (FORMAT PARQUET)")
        stage_dirs["build_entity_store"] = ent_dir
        stage_dirs["build_entity_clipped_store"] = clip_dir

        run_build_road_magnets_res12(self.config, run_dir, "build_road_magnets_res12", stage_dirs)
        stage_dirs["build_road_magnets_res12"] = get_stage_run_dir(self.config, run_dir, "build_road_magnets_res12")

        orig_merge = ExportAndAuditMixin._stream_merge_presorted_chunks
        run_mem, mem_tmp = self.tmp_path / "run_mem", self.tmp_path / "mem_spill_tmp"
        cfg_mem: Dict[str, Any] = dict(self.config, **{"engine.mode": "memory", "engine.temp_dir": mem_tmp.as_posix(), "global.cpu_max_workers": 1, "snap_facade_entities_res12.export_ascii_reports": False})
        with patch.object(ExportAndAuditMixin, "_stream_merge_presorted_chunks", autospec=True, side_effect=orig_merge) as spy_mem:
            run_snap_facade_entities_res12(cfg_mem, run_mem, "snap_facade_entities_res12", stage_dirs)
            assert spy_mem.call_count == 0

        run_sp_mem, sp_mem_tmp = self.tmp_path / "run_sp_mem", self.tmp_path / "sp_mem_spill_tmp"
        cfg_sp_mem: Dict[str, Any] = dict(self.config, **{"engine.mode": "memory", "engine.temp_dir": sp_mem_tmp.as_posix(), "global.cpu_max_workers": 2, "snap_facade_entities_res12.export_ascii_reports": False})
        with patch.object(ExportAndAuditMixin, "_stream_merge_presorted_chunks", autospec=True, side_effect=orig_merge) as spy_sp_mem:
            run_snap_facade_entities_res12(cfg_sp_mem, run_sp_mem, "snap_facade_entities_res12", stage_dirs)
            assert spy_sp_mem.call_count == 0

        run_disk, disk_tmp = self.tmp_path / "run_disk", self.tmp_path / "disk_spill_tmp"
        cfg_disk: Dict[str, Any] = dict(self.config, **{"engine.mode": "disk", "engine.temp_dir": disk_tmp.as_posix(), "global.cpu_max_workers": 2, "snap_facade_entities_res12.export_ascii_reports": False})
        with patch.object(ExportAndAuditMixin, "_stream_merge_presorted_chunks", autospec=True, side_effect=orig_merge) as spy_disk:
            run_snap_facade_entities_res12(cfg_disk, run_disk, "snap_facade_entities_res12", stage_dirs)
            assert spy_disk.call_count == 3
            assert {c.args[1][0].parent.name for c in spy_disk.call_args_list} == {"out_super_magnet_features", "out_magnet_bosa_stats_res12", "out_building_3d_bosa_res12"}
            feat_chunks: List[Path] = [c.args[1] for c in spy_disk.call_args_list if c.args[1][0].parent.name == "out_super_magnet_features"][0]
            assert [p.name for p in feat_chunks][0] == "part_00.parquet" and len(feat_chunks) >= 3 and not (feat_chunks[0].parent.parent / "_u_branches").exists()

        mem_dir = get_stage_run_dir(cfg_mem, run_mem, "snap_facade_entities_res12")
        sp_mem_dir = get_stage_run_dir(cfg_sp_mem, run_sp_mem, "snap_facade_entities_res12")
        disk_dir = get_stage_run_dir(cfg_disk, run_disk, "snap_facade_entities_res12")
        non_geom_cols = [str(r[0]) for r in self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{(disk_dir / 'building_3d_bosa_res12.parquet').as_posix()}')").fetchall() if str(r[0]) != "geometry"]
        proj_sql = ", ".join(non_geom_cols) + ", ST_AsText(geometry) AS geom_wkt"
        for cmp_dir in (sp_mem_dir, disk_dir):
            for fname in ("super_magnet_features.parquet", "magnet_bosa_stats_res12.parquet"):
                pq_m, pq_c = (mem_dir / fname).as_posix(), (cmp_dir / fname).as_posix()
                c_m, c_c = self.db.execute(f"SELECT COUNT(*) FROM read_parquet('{pq_m}')").fetchone(), self.db.execute(f"SELECT COUNT(*) FROM read_parquet('{pq_c}')").fetchone()
                assert c_m is not None and c_c is not None and int(c_c[0]) > 0 and int(c_c[0]) == int(c_m[0])
                assert self.db.execute(f"SELECT COUNT(*) FROM (SELECT * FROM read_parquet('{pq_c}') EXCEPT SELECT * FROM read_parquet('{pq_m}'))").fetchone() == (0,)
                assert self.db.execute(f"SELECT COUNT(*) FROM (SELECT * FROM read_parquet('{pq_m}') EXCEPT SELECT * FROM read_parquet('{pq_c}'))").fetchone() == (0,)
            pq_bm, pq_bc = (mem_dir / "building_3d_bosa_res12.parquet").as_posix(), (cmp_dir / "building_3d_bosa_res12.parquet").as_posix()
            assert self.db.execute(f"SELECT COUNT(*) FROM (SELECT {proj_sql} FROM read_parquet('{pq_bc}') EXCEPT SELECT {proj_sql} FROM read_parquet('{pq_bm}'))").fetchone() == (0,)
            assert self.db.execute(f"SELECT COUNT(*) FROM (SELECT {proj_sql} FROM read_parquet('{pq_bm}') EXCEPT SELECT {proj_sql} FROM read_parquet('{pq_bc}'))").fetchone() == (0,)

        feat_stats = self.db.execute(f"SELECT COUNT(*) FILTER (WHERE h3_res12 = 0), COUNT(DISTINCT h3_res12) FILTER (WHERE h3_res12 > 0) FROM read_parquet('{(disk_dir / 'super_magnet_features.parquet').as_posix()}')").fetchone()
        b_mp = self.db.execute(f"SELECT COUNT(*), BOOL_AND(ST_GeometryType(geometry) = 'MULTIPOINT') FROM read_parquet('{(disk_dir / 'building_3d_bosa_res12.parquet').as_posix()}')").fetchone()
        assert feat_stats is not None and int(feat_stats[0]) >= 1 and int(feat_stats[1]) >= 3 and b_mp is not None and int(b_mp[0]) >= 5 and bool(b_mp[1])
        for fname, contract in (("super_magnet_features.parquet", ParquetContractValidator.get_super_magnet_features_contract()), ("magnet_bosa_stats_res12.parquet", ParquetContractValidator.get_magnet_bosa_stats_res12_contract()), ("building_3d_bosa_res12.parquet", ParquetContractValidator.get_building_3d_bosa_res12_contract(metric_crs="EPSG:3035"))):
            pq_path = disk_dir / fname
            assert ParquetContractValidator.validate_file(self.db, pq_path, contract, require_misc=False, metric_crs="EPSG:3035")
            meta = pq.read_metadata(pq_path.as_posix())
            assert meta.num_row_groups >= 1 and all(meta.row_group(i).column(0).compression == "ZSTD" for i in range(meta.num_row_groups))

        # Micro-TOI (< 4 h3_res8 cells -> mono-worker) x (disk, memory) + DuckDB catalog cleanup of tmp_road_magnets
        self.db.execute(f"DELETE FROM flt_bld WHERE h3_cell != {true_c9}")
        self.db.execute(f"COPY flt_bld TO '{(stage_dirs['filter_entity_store'] / 'buildings_building.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY flt_bld TO '{(ent_dir / 'buildings_building.parquet').as_posix()}' (FORMAT PARQUET)")
        run_md, md_tmp = self.tmp_path / "run_micro_disk", self.tmp_path / "micro_disk_tmp"
        run_mm, mm_tmp = self.tmp_path / "run_micro_mem", self.tmp_path / "micro_mem_tmp"
        cfg_md: Dict[str, Any] = dict(self.config, **{"engine.mode": "disk", "engine.temp_dir": md_tmp.as_posix(), "global.cpu_max_workers": 2, "snap_facade_entities_res12.export_ascii_reports": False})
        cfg_mm: Dict[str, Any] = dict(self.config, **{"engine.mode": "memory", "engine.temp_dir": mm_tmp.as_posix(), "global.cpu_max_workers": 2, "snap_facade_entities_res12.export_ascii_reports": False})
        with patch.object(ExportAndAuditMixin, "_stream_merge_presorted_chunks", autospec=True, side_effect=orig_merge) as spy_md:
            run_snap_facade_entities_res12(cfg_md, run_md, "snap_facade_entities_res12", stage_dirs)
            assert spy_md.call_count == 3
        with patch.object(ExportAndAuditMixin, "_stream_merge_presorted_chunks", autospec=True, side_effect=orig_merge) as spy_mm:
            run_snap_facade_entities_res12(cfg_mm, run_mm, "snap_facade_entities_res12", stage_dirs)
            assert spy_mm.call_count == 0
        md_dir, mm_dir = get_stage_run_dir(cfg_md, run_md, "snap_facade_entities_res12"), get_stage_run_dir(cfg_mm, run_mm, "snap_facade_entities_res12")
        for fname, sel in (("super_magnet_features.parquet", "*"), ("magnet_bosa_stats_res12.parquet", "*"), ("building_3d_bosa_res12.parquet", proj_sql)):
            assert self.db.execute(f"SELECT COUNT(*) FROM (SELECT {sel} FROM read_parquet('{(md_dir / fname).as_posix()}') EXCEPT SELECT {sel} FROM read_parquet('{(mm_dir / fname).as_posix()}'))").fetchone() == (0,)
            assert self.db.execute(f"SELECT COUNT(*) FROM (SELECT {sel} FROM read_parquet('{(mm_dir / fname).as_posix()}') EXCEPT SELECT {sel} FROM read_parquet('{(md_dir / fname).as_posix()}'))").fetchone() == (0,)

        proc_cat = SnapFacadeEntitiesRes12Processor(self.db, config=cfg_md)
        try:
            proc_cat.process_snap_facade_entities_res12(
                {"buildings_building": f"read_parquet('{(stage_dirs['filter_entity_store'] / 'buildings_building.parquet').as_posix()}')"},
                f"read_parquet('{(ent_dir / 'buildings_building.parquet').as_posix()}')",
                f"read_parquet('{(stage_dirs['build_road_magnets_res12'] / 'road_magnets_res12.parquet').as_posix()}')",
                f"read_parquet('{(stage_dirs['build_road_magnets_res12'] / 'road_topology_res12.parquet').as_posix()}')",
                "o_cat_feat", "o_cat_stats", "o_cat_b3d",
            )
            assert self.db.execute("SELECT COUNT(*) FROM duckdb_views() WHERE view_name = 'tmp_road_magnets'").fetchone() == (0,)
            assert self.db.execute("SELECT COUNT(*) FROM duckdb_tables() WHERE table_name = 'tmp_road_magnets'").fetchone() == (0,)
        finally:
            proc_cat.cleanup()

        for tmp_d in (sp_mem_tmp, disk_tmp, md_tmp, mm_tmp):
            assert list(tmp_d.glob("snap_final_spill*")) == [] and list(tmp_d.glob("snap_r8_chunks*")) == []
