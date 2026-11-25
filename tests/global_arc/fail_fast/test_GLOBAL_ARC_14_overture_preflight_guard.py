# tests/global_arc/fail_fast/test_GLOBAL_ARC_14_overture_preflight_guard.py

from contextlib import contextmanager
import json
import logging
import os
from typing import Any, Dict, Iterator, List
from unittest.mock import patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from core.logic_ingest_overture_transit import SemanticMappingProcessor
from core.utils.dag.overture_preflight_guard import overture_read_lock, verify_overture_preflight
from core.utils.execution.exec_overture_locks import overture_swap_lock
from core.utils.logging.parquet_telemetry_sink import ParquetRunEventHandler, _SINK_STATE
from executors.exec_ingest_overture_transit import IngestOvertureTransitExecutor
import main as main_mod
from tests.base_test import BaseGeoETLTest

_ACTIVE_8 = (
    "addresses_address",
    "base_land_use",
    "base_water",
    "buildings_building",
    "places_place",
    "transportation_segment",
    "divisions_division",
    "divisions_division_area",
)


class TestGlobalArc14OverturePreflightGuard(BaseGeoETLTest):
    """[GLOBAL-ARC-14], [GLOBAL-ARC-52] & [REG-DL-03] OVERTURE->ISO pre-flight guard, lock order & Stage 00 Fail-Fast."""

    def test_GLOBAL_ARC_14_overture_preflight_guard(self) -> None:
        ov_root = self.tmp_path / "overture"
        rel = "2026-10-21.0"
        ds = "brussels"
        ds_dir = ov_root / rel / ds
        ds_dir.mkdir(parents=True, exist_ok=True)
        man_path = ov_root / "manifests" / "overture_manifest.json"
        man_path.parent.mkdir(parents=True, exist_ok=True)

        tbl = pa.table({"id": ["e1", "e2"]})
        files_meta: Dict[str, Any] = {}
        for sk in _ACTIVE_8:
            pq_p = ds_dir / f"raw_{sk}_{ds}.parquet"
            pq.write_table(tbl, pq_p, compression="SNAPPY")
            files_meta[pq_p.name] = {"rows": 2, "size_bytes": pq_p.stat().st_size}

        cfg: Dict[str, Any] = dict(self.config)
        cfg.update({
            "global.output_base_dir": (self.tmp_path / "runs").as_posix(),
            "global.export_parquet": False,
            "global.overture_base_dir": ov_root.as_posix(),
            "global.overture_manifest_path": man_path.as_posix(),
            "global.valhalla_tiles_base_dir": (self.tmp_path / "valhalla_tiles").as_posix(),
            "ingest_overture_transit.enabled": True,
            "ingest_overture_transit.overture_release": rel,
            "ingest_overture_transit.overture_source_dataset": ds,
        })
        for sk in _ACTIVE_8:
            cfg[f"global.{sk}"] = True

        # 1. Bypass when Stage 00 is not active
        bypass = verify_overture_preflight(cfg, ["build_entity_store"])
        assert bypass == {"checked": False, "release": None, "dataset": None, "schemas_checked": []}

        # 2. Pre-bootstrap explicit release mode (no overture_manifest.json yet)
        pre_res = verify_overture_preflight(cfg, ["ingest_overture_transit"])
        assert pre_res["checked"] is True and pre_res["release"] == rel and pre_res["manifest_verified"] is False
        assert len(pre_res["schemas_checked"]) == 8

        # 3. Active mode requires overture_manifest.json + synchronized symlink
        cfg_active = dict(cfg, **{"ingest_overture_transit.overture_release": "active"})
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg_active, ["ingest_overture_transit"])

        os.symlink(rel, ov_root / "active")
        ds_man_p = ds_dir / "dataset_manifest.json"
        ds_man_doc = {"schema_version": "overture_v1", "contract_compatible": True, "diff_severity": "INFO", "files": files_meta}
        ds_man_p.write_text(json.dumps(ds_man_doc), encoding="utf-8")
        ov_man_doc = {
            "schema_version": "overture_v1",
            "active_release": rel,
            "revision_id": "OVERTURE_REV_20261125T120000_2026-10-21.0",
            "datasets": {ds: {"contract_compatible": True, "diff_severity": "INFO"}},
        }
        man_path.write_text(json.dumps(ov_man_doc), encoding="utf-8")

        act_res = verify_overture_preflight(cfg_active, ["ingest_overture_transit"])
        assert act_res["checked"] is True and act_res["release"] == rel and act_res["manifest_verified"] is True

        # 4. Fail-Fast ruptures: desync symlink, BREAKING, contract_compatible=False, missing/corrupt/mismatch/codec
        (ov_root / "active").unlink()
        os.symlink("2026-09-01.0", ov_root / "active")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg_active, ["ingest_overture_transit"])
        (ov_root / "active").unlink()
        os.symlink(rel, ov_root / "active")

        man_path.write_text(json.dumps(dict(ov_man_doc, datasets={ds: {"contract_compatible": True, "diff_severity": "BREAKING"}})), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg_active, ["ingest_overture_transit"])
        man_path.write_text(json.dumps(dict(ov_man_doc, datasets={ds: {"contract_compatible": False, "diff_severity": "INFO"}})), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg_active, ["ingest_overture_transit"])
        man_path.write_text(json.dumps(ov_man_doc), encoding="utf-8")

        target_pq = ds_dir / f"raw_places_place_{ds}.parquet"
        saved_bytes = target_pq.read_bytes()
        target_pq.unlink()
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg_active, ["ingest_overture_transit"])

        target_pq.write_bytes(b"corrupted_bytes")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg_active, ["ingest_overture_transit"])

        pq.write_table(tbl, target_pq, compression="GZIP")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg_active, ["ingest_overture_transit"])

        pq.write_table(pa.table({"id": ["e1"]}), target_pq, compression="SNAPPY")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg_active, ["ingest_overture_transit"])
        target_pq.write_bytes(saved_bytes)

        # 5. overture_read_lock blocks exclusive LOCK_EX
        with overture_read_lock(cfg_active):
            with pytest.raises(TimeoutError, match=r"\[GLOBAL-ARC-52\].*\[REG-DL-03\]"):
                with overture_swap_lock(cfg_active, exclusive=True, timeout_sec=0.1):
                    pass

        # 6. Strict lock ordering infra_swap_lock -> overture_swap_lock in main.main(dag_name='iso')
        lock_order: List[str] = []

        @contextmanager
        def _rec_lock(name: str) -> Iterator[None]:
            lock_order.append(f"enter:{name}")
            yield
            lock_order.append(f"exit:{name}")

        try:
            with (
                patch("main.freeze_run_artifacts"),
                patch("main.infra_read_lock", side_effect=lambda _c: _rec_lock("infra")),
                patch("main.overture_read_lock", side_effect=lambda _c: _rec_lock("overture")),
                patch("main.verify_infra_preflight", return_value={}),
                patch("main.verify_overture_preflight", return_value={"checked": True}),
                patch("main.execute_dag_stages"),
            ):
                main_mod.main(dag_name="iso", config=cfg_active)
        finally:
            for h in list(logging.getLogger().handlers):
                if isinstance(h, (logging.FileHandler, ParquetRunEventHandler)):
                    logging.getLogger().removeHandler(h)
                    h.close()
            _SINK_STATE["run_dir"] = None
        assert lock_order == ["enter:infra", "enter:overture", "exit:overture", "exit:infra"]

        # 7. Stage 00 Fail-Fast on missing Overture Parquet & 'active' resolution in Executor + RailFallbackMixin
        run_s00 = self.tmp_path / "data" / "runs" / "ISO_S00_OV_FAIL"
        run_s00.mkdir(parents=True, exist_ok=True)
        cfg_s00 = dict(cfg_active)
        for sk in _ACTIVE_8:
            cfg_s00[f"global.{sk}"] = sk == "places_place"
        cfg_s00["global.transit_stop"] = False
        cfg_s00["global.transit_route"] = False
        cfg_s00["ingest_overture_transit.divisions_division"] = False
        cfg_s00["ingest_overture_transit.divisions_division_area"] = False
        target_pq.unlink()
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            IngestOvertureTransitExecutor(cfg_s00, run_s00, "ingest_overture_transit", {}).execute()

        (ds_dir / f"raw_transportation_segment_{ds}.parquet").unlink()
        proc = SemanticMappingProcessor(self.db, cfg_active)
        with patch("core.mixins.ingest_overture_transit.mixin_ingest_rail_fallback.resolve_active_overture_release", return_value=rel) as m_rel:
            proc._inject_overture_rail_fallback_if_missing(run_s00 / "transit_route_baseline.parquet")
            assert m_rel.call_count == 1
