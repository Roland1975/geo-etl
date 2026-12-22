# tests/global_arc/fail_fast/test_GLOBAL_ARC_14_overture_preflight_guard.py

from contextlib import contextmanager
import hashlib
import json
import os
from typing import Any, Dict, Iterator, List
from unittest.mock import patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from core.utils.dag.overture_preflight_guard import overture_read_lock, verify_overture_preflight
from core.utils.execution.exec_overture_locks import overture_swap_lock
import main as main_mod
from tests.base_test import BaseGeoETLTest

_ACTIVE_6 = (
    "addresses_address",
    "base_land_use",
    "base_water",
    "buildings_building",
    "places_place",
    "transportation_segment",
)
_DIV_ARTIFACTS = (
    ("L1_country", "division_L1_country.parquet"),
    ("L2_region", "division_L2_region.parquet"),
    ("L3_admin", "division_L3_admin.parquet"),
    ("L4_locality", "division_L4_locality.parquet"),
    ("L5_neighborhood", "division_L5_neighborhood.parquet"),
    ("division_h3_res9_bridge", "division_h3_res9_bridge.parquet"),
    ("country_envelopes", "country_envelopes.parquet"),
)
_PROF_ARTIFACTS = (
    ("address_profile_by_cell", "address_profile_by_cell.parquet"),
    ("address_unmatched_residuals", "address_unmatched_residuals.parquet"),
    ("building_3d_calibration", "building_3d_calibration.parquet"),
    ("poi_brand_chains", "poi_brand_chains.parquet"),
    ("places_quality_calibration", "places_quality_calibration.parquet"),
)


class TestGlobalArc14OverturePreflightGuard(BaseGeoETLTest):
    """[GLOBAL-ARC-14], [GLOBAL-ARC-52] & [REG-DL-03] Strict overture_v2 pre-flight guard, derived SHA-256 & Stage 00 Fail-Fast."""

    def test_GLOBAL_ARC_14_overture_preflight_guard(self) -> None:
        ov_root, rel, ds = self.tmp_path / "overture", "2026-10-21.0", "brussels"
        ds_dir = ov_root / rel / ds
        ds_dir.mkdir(parents=True, exist_ok=True)
        ov_cap = self.tmp_path / "runs" / "overture" / f"OVERTURE_20261128T180000_{rel}_{ds}"
        div_dir, prof_dir = ov_cap / "derived" / "divisions", ov_cap / "derived" / "profiles"
        div_dir.mkdir(parents=True, exist_ok=True)
        prof_dir.mkdir(parents=True, exist_ok=True)
        man_path = ov_root / "manifests" / "overture_manifest.json"
        man_path.parent.mkdir(parents=True, exist_ok=True)

        tbl = pa.table({"id": ["e1", "e2"]})
        files_meta: Dict[str, Any] = {}
        for sk in _ACTIVE_6:
            pq_p = ds_dir / f"raw_{sk}_{ds}.parquet"
            pq.write_table(tbl, pq_p, compression="SNAPPY")
            files_meta[pq_p.name] = {"rows": 2, "size_bytes": pq_p.stat().st_size}

        div_arts: Dict[str, Any] = {}
        for key, fn in _DIV_ARTIFACTS:
            p = div_dir / fn
            pq.write_table(tbl, p, compression="ZSTD")
            div_arts[key] = {"filename": fn, "row_count": 2, "size_bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
        div_man_p = div_dir / "divisions_manifest.json"
        div_man_p.write_text(json.dumps({"manifest_schema": "overture_divisions_v1", "artifacts": div_arts}), encoding="utf-8")
        div_sec = {"manifest": div_man_p.as_posix(), "manifest_sha256": hashlib.sha256(div_man_p.read_bytes()).hexdigest(), "artifacts": div_arts}

        prof_arts: Dict[str, Any] = {}
        for key, fn in _PROF_ARTIFACTS:
            p = prof_dir / fn
            pq.write_table(tbl, p, compression="ZSTD")
            prof_arts[key] = {"filename": fn, "row_count": 2, "size_bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
        prof_man_p = prof_dir / "profiles_manifest.json"
        prof_man_p.write_text(json.dumps({"manifest_schema": "overture_profiles_v1", "artifacts": prof_arts}), encoding="utf-8")
        prof_sec = {"manifest": prof_man_p.as_posix(), "manifest_sha256": hashlib.sha256(prof_man_p.read_bytes()).hexdigest(), "artifacts": prof_arts}

        cfg: Dict[str, Any] = dict(self.config)
        cfg.update({
            "global.output_base_dir": (self.tmp_path / "runs").as_posix(),
            "global.export_parquet": False,
            "global.overture_base_dir": ov_root.as_posix(),
            "global.overture_manifest_path": man_path.as_posix(),
            "global.valhalla_tiles_base_dir": (self.tmp_path / "valhalla_tiles").as_posix(),
            "enrich_gtfs_layer_res12.enabled": True,
            "build_daas_index_res12.enabled": True,
            "global.overture_release": rel,
            "global.overture_source_dataset": ds,
        })
        for sk in _ACTIVE_6:
            cfg[f"global.{sk}"] = True

        # 1. Bypass when no Overture-consuming stage is active (including purged V1/V2 stage names)
        bypass = verify_overture_preflight(cfg, ["infra_prep_gtfs"])
        assert bypass == {"checked": False, "release": None, "dataset": None, "schemas_checked": []}
        cfg_leg = dict(cfg, **{"ingest_overture_transit.enabled": True, "build_entity_store.enabled": True, "build_road_magnets_res12.enabled": True})
        assert verify_overture_preflight(cfg_leg, ["ingest_overture_transit", "build_entity_store", "build_road_magnets_res12"]) == bypass

        # 2. Strict overture_v2: missing overture_manifest.json rejected even in explicit release mode
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg, ["build_daas_index_res12"])

        # 3. Reject legacy overture_v1 in overture_manifest.json, capsule ds_entry & legacy dataset_manifest.json
        os.symlink(rel, ov_root / "active")
        ds_man_p = ds_dir / "dataset_manifest.json"
        ds_man_v1 = {"schema_version": "overture_v1", "contract_compatible": True, "diff_severity": "INFO", "files": files_meta}
        ds_ent_v2 = {
            "schema_version": "overture_v2", "contract_compatible": True, "diff_severity": "INFO",
            "derived_run_id": ov_cap.name, "derived_dir": (ov_cap / "derived").as_posix(),
            "derived_divisions": div_sec, "derived_profiles": prof_sec,
        }
        ov_man_v2 = {
            "schema_version": "overture_v2", "active_release": rel,
            "revision_id": "OVERTURE_REV_20261128T180000_2026-10-21.0",
            "datasets": {ds: ds_ent_v2},
        }
        ds_man_p.write_text(json.dumps(ds_man_v1), encoding="utf-8")
        man_path.write_text(json.dumps(dict(ov_man_v2, schema_version="overture_v1")), encoding="utf-8")
        cfg_active = dict(cfg, **{"global.overture_release": "active"})
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\].*overture_v2"):
            verify_overture_preflight(cfg_active, ["build_daas_index_res12"])

        man_path.write_text(json.dumps(dict(ov_man_v2, datasets={ds: dict(ds_ent_v2, schema_version="overture_v1")})), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\].*overture_v2"):
            verify_overture_preflight(cfg_active, ["build_daas_index_res12"])

        ds_ent_no_cap = {k: v for k, v in ds_ent_v2.items() if k not in ("derived_run_id", "derived_dir")}
        man_path.write_text(json.dumps(dict(ov_man_v2, datasets={ds: ds_ent_no_cap})), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\].*overture_v2"):
            verify_overture_preflight(cfg_active, ["build_daas_index_res12"])
        man_path.write_text(json.dumps(ov_man_v2), encoding="utf-8")

        # 4. Valid overture_v2 passes in capsule mode (Stage 21 + Stage 15 + Stage 55) & missing derived_run_id fails fast
        act_res = verify_overture_preflight(cfg_active, ["build_daas_index_res12"])
        assert act_res["checked"] is True and act_res["schema_version"] == "overture_v2"
        assert act_res["derived_run_id"] == ov_cap.name and act_res["derived_root"] == (ov_cap / "derived").as_posix()
        assert not (ds_dir / "derived").exists()
        assert len(act_res["schemas_checked"]) == 6 and act_res["derived_divisions_checked"] == 7 and act_res["derived_profiles_checked"] == 5
        s15_res = verify_overture_preflight(cfg_active, ["enrich_gtfs_layer_res12"])
        assert s15_res["checked"] is True and s15_res["schemas_checked"] == [] and s15_res["derived_divisions_checked"] == 7
        s55_res = verify_overture_preflight(dict(cfg_active, **{"infra_build_transit_probes.enabled": True}), ["infra_build_transit_probes"])
        assert s55_res["checked"] is True and s55_res["schemas_checked"] == []
        man_path.write_text(json.dumps(dict(ov_man_v2, datasets={ds: dict(ds_ent_v2, derived_run_id="OVERTURE_MISSING_CAPSULE")})), encoding="utf-8")
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg_active, ["build_daas_index_res12"])
        man_path.write_text(json.dumps(ov_man_v2), encoding="utf-8")

        # 5. Derived Fail-Fast: missing, empty, corrupted, SHA-256 tampered, incomplete manifest
        env_pq = div_dir / "country_envelopes.parquet"
        saved_env = env_pq.read_bytes()
        env_pq.unlink()
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg_active, ["enrich_gtfs_layer_res12"])
        env_pq.write_bytes(b"")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg_active, ["enrich_gtfs_layer_res12"])
        env_pq.write_bytes(b"corrupt_derived")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg_active, ["enrich_gtfs_layer_res12"])
        pq.write_table(pa.table({"id": ["e1", "e9"]}), env_pq, compression="ZSTD")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg_active, ["enrich_gtfs_layer_res12"])
        env_pq.write_bytes(saved_env)

        saved_prof_man = prof_man_p.read_text(encoding="utf-8")
        incomplete_prof = {"manifest_schema": "overture_profiles_v1", "artifacts": {k: v for k, v in prof_arts.items() if k != "poi_brand_chains"}}
        prof_man_p.write_text(json.dumps(incomplete_prof), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg_active, ["build_daas_index_res12"])
        prof_man_p.write_text(saved_prof_man, encoding="utf-8")

        # 6. Raw Parquet & symlink Fail-Fast + lock ordering infra -> overture
        target_pq = ds_dir / f"raw_places_place_{ds}.parquet"
        saved_raw = target_pq.read_bytes()
        pq.write_table(tbl, target_pq, compression="GZIP")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg_active, ["build_daas_index_res12"])
        target_pq.write_bytes(saved_raw)

        with overture_read_lock(cfg_active):
            with pytest.raises(TimeoutError, match=r"\[GLOBAL-ARC-52\].*\[REG-DL-03\]"):
                with overture_swap_lock(cfg_active, exclusive=True, timeout_sec=0.1):
                    pass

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
            self.reset_telemetry_singletons()
        assert lock_order == ["enter:infra", "enter:overture", "exit:overture", "exit:infra"]

        target_pq.unlink()
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg_active, ["build_daas_index_res12"])
