# tests/reg/super_entity/test_REG_SUPER_01_stage19_disk_spill_and_presorted_merge.py

from pathlib import Path
from typing import Any, Dict
import pyarrow.parquet as pq

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_build_daas_index_res12 import run as run_build_daas_index_res12
from executors.exec_overture_build_morphology_store import run as run_overture_build_morphology_store
from executors.exec_overture_build_road_network import run as run_overture_build_road_network
from executors.mixins.base_executor.mixin_export_audit import ExportAndAuditMixin
from tests.base_test import BaseGeoETLTest
from tests.reg.super_entity.mixin_super_entity import SuperEntitySuiteMixin


class TestRegSuper01Stage19DiskSpillAndPresortedMerge(SuperEntitySuiteMixin, BaseGeoETLTest):
    """
    [REG-SUPER-01], [GLOBAL-ARC-28], [GLOBAL-ARC-43] & [GLOBAL-ARC-50] Validates O(1) streaming
    ParquetWriter presorted chunk merge, ZSTD/contract/Z-Order compliance, and Stage 21 disk-vs-memory parity.
    """

    def test_REG_SUPER_01_stage19_disk_spill_and_presorted_merge(self) -> None:
        _, _ = self.setup_super_entity_run_inputs()
        ov_run = self.tmp_path / "data" / "runs" / "OVERTURE_SPILL_TEST"
        run_overture_build_road_network(self.config, ov_run, "overture_build_road_network", {})
        run_overture_build_morphology_store(self.config, ov_run, "overture_build_morphology_store", {})

        # 1) O(1) streaming ParquetWriter merge of pre-sorted ZSTD chunks
        ctr = ParquetContractValidator().get_contract("ov_division_lookup")
        chunks_dir = self.tmp_path / "presorted_chunks"
        chunks_dir.mkdir(parents=True, exist_ok=True)
        c1 = self.given_parquet("chk_1", ctr, [{"div_hash_id": "10::BIGINT", "country_iso2": "'BE'", "language_zone": "'FR'"}], filename="c1.parquet")
        c2 = self.given_parquet("chk_2", ctr, [{"div_hash_id": "20::BIGINT", "country_iso2": "'BE'", "language_zone": "'NL'"}], filename="c2.parquet")
        c3 = self.given_parquet("chk_3", ctr, [{"div_hash_id": "30::BIGINT", "country_iso2": "'LU'", "language_zone": "'FR_DE_LB'"}], filename="c3.parquet")
        chunk_paths = []
        for idx, src in enumerate((c1, c2, c3)):
            dst = chunks_dir / f"part_{idx:02d}.parquet"
            dst.write_bytes(src.read_bytes())
            chunk_paths.append(dst)
        merged_pq = self.tmp_path / "merged_div_lookup.parquet"
        ExportAndAuditMixin._stream_merge_presorted_chunks(ExportAndAuditMixin(), chunk_paths, merged_pq, 100000)
        assert merged_pq.is_file()
        assert ParquetContractValidator.validate_file(self.db, merged_pq, ctr, require_misc=False)
        meta = pq.read_metadata(merged_pq.as_posix())
        assert meta.num_row_groups >= 1 and all(meta.row_group(i).column(0).compression == "ZSTD" for i in range(meta.num_row_groups))
        merged_ids = [int(r[0]) for r in self.db.execute(f"SELECT div_hash_id FROM read_parquet('{merged_pq.as_posix()}')").fetchall()]
        assert merged_ids == [10, 20, 30]

        # 2) Stage 21 disk-vs-memory bit-for-bit parity & temp spill workspace cleanup
        run_mem, mem_tmp = self.tmp_path / "run_mem", self.tmp_path / "mem_spill_tmp"
        run_disk, disk_tmp = self.tmp_path / "run_disk", self.tmp_path / "disk_spill_tmp"
        cfg_mem: Dict[str, Any] = dict(self.config, **{"engine.mode": "memory", "engine.temp_dir": mem_tmp.as_posix(), "build_daas_index_res12.export_ascii_reports": False})
        cfg_disk: Dict[str, Any] = dict(self.config, **{"engine.mode": "disk", "engine.temp_dir": disk_tmp.as_posix(), "build_daas_index_res12.export_ascii_reports": False})
        run_build_daas_index_res12(cfg_mem, run_mem, "build_daas_index_res12", {})
        run_build_daas_index_res12(cfg_disk, run_disk, "build_daas_index_res12", {})

        pq_mem = get_stage_run_dir(cfg_mem, run_mem, "build_daas_index_res12") / "super_magnet_index.parquet"
        pq_disk = get_stage_run_dir(cfg_disk, run_disk, "build_daas_index_res12") / "super_magnet_index.parquet"
        assert ParquetContractValidator.validate_file(self.db, pq_disk, ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"), require_misc=False)
        cols_non_geom = [str(r[0]) for r in self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_disk.as_posix()}')").fetchall() if str(r[0]) != "geometry"]
        proj = ", ".join(cols_non_geom) + ", ST_AsText(geometry) AS geom_wkt"
        assert self.db.execute(f"SELECT COUNT(*) FROM (SELECT {proj} FROM read_parquet('{pq_disk.as_posix()}') EXCEPT SELECT {proj} FROM read_parquet('{pq_mem.as_posix()}'))").fetchone() == (0,)
        assert self.db.execute(f"SELECT COUNT(*) FROM (SELECT {proj} FROM read_parquet('{pq_mem.as_posix()}') EXCEPT SELECT {proj} FROM read_parquet('{pq_disk.as_posix()}'))").fetchone() == (0,)
        assert self.db.execute(f"SELECT BOOL_AND(ST_GeometryType(geometry) = 'MULTIPOINT') FROM read_parquet('{pq_disk.as_posix()}')").fetchone() == (True,)
        assert not list(Path(disk_tmp).glob("exec_build_daas_index_res12*"))
