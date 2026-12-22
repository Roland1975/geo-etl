# tests/global_arc/fail_fast/test_GLOBAL_ARC_14_overture_v3_guard.py

import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any, Dict, Tuple
from unittest.mock import patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from core.utils.dag.dag_overture_derived import find_latest_overture_derived_run, materialize_derived_hardlinks, resolve_overture_derived_root
from core.utils.dag.overture_preflight_guard import verify_overture_preflight
from core.utils.dag.overture_v3_guard import compute_csv_content_sha256, compute_overture_v3_hashes, inspect_and_collect_overture_derived, verify_overture_v3_preflight_artifacts
from tests.base_test import BaseGeoETLTest
from tools.mixins.toggle_aliases.mixin_stage_resolver import StageFallbackResolverMixin
from tools.overture_admin import OvertureAdminTool

_ACTIVE_6 = ("addresses_address", "base_land_use", "base_water", "buildings_building", "places_place", "transportation_segment")
_DIV_FILES: Tuple[Tuple[str, str], ...] = (
    ("L1_country", "division_L1_country.parquet"), ("L2_region", "division_L2_region.parquet"),
    ("L3_admin", "division_L3_admin.parquet"), ("L4_locality", "division_L4_locality.parquet"),
    ("L5_neighborhood", "division_L5_neighborhood.parquet"), ("division_h3_res9_bridge", "division_h3_res9_bridge.parquet"),
    ("country_envelopes", "country_envelopes.parquet"),
)
_PROF_FILES: Tuple[Tuple[str, str], ...] = (
    ("address_profile_by_cell", "address_profile_by_cell.parquet"), ("address_unmatched_residuals", "address_unmatched_residuals.parquet"),
    ("building_3d_calibration", "building_3d_calibration.parquet"), ("poi_brand_catalog_full", "poi_brand_catalog_full.parquet"),
    ("poi_brand_chains", "poi_brand_chains.parquet"), ("places_quality_calibration", "places_quality_calibration.parquet"),
)
_MORPH_FILES: Tuple[Tuple[str, str, bool], ...] = (
    ("ov_road_topology_res12", "ov_road_topology_res12.parquet", True), ("ov_road_magnets_res12", "ov_road_magnets_res12.parquet", True),
    ("ov_building_3d_bosa_res12", "ov_building_3d_bosa_res12.parquet", True), ("ov_division_lookup", "ov_division_lookup.parquet", False),
    ("ov_highway_access_targets", "ov_highway_access_targets.parquet", False), ("ov_super_magnet_features", "ov_super_magnet_features.parquet", False),
    ("ov_magnet_bosa_stats_res12", "ov_magnet_bosa_stats_res12.parquet", False), ("ov_magnet_nuisances_res12", "ov_magnet_nuisances_res12.parquet", False),
    ("ov_road_canopy_res9", "ov_road_canopy_res9.parquet", False),
)
_ROUTING_FILES: Tuple[Tuple[str, str, bool], ...] = (
    ("ov_origins_res11", "ov_origins_res11.parquet", False), ("ov_origin_res12_to_res11_map", "ov_origin_res12_to_res11_map.parquet", False),
    ("targets_0d_overture_res11", "targets_0d_overture_res11.parquet", False), ("ov_targets_1d_line_res11", "ov_targets_1d_line_res11.parquet", False),
    ("ov_targets_2d_single_street", "ov_targets_2d_single_street.parquet", True), ("ov_targets_2d_multi_street", "ov_targets_2d_multi_street.parquet", True),
    ("ov_elected_nms_poles_res11", "ov_elected_nms_poles_res11.parquet", False), ("overture_n3_cell_masses_res9", "overture_n3_cell_masses_res9.parquet", False),
)


class TestGlobalArc14OvertureV3Guard(BaseGeoETLTest):
    """[GLOBAL-ARC-14], [REG-DL-03] & [GLOBAL-ARC-52] O(1) overture_v3 pre-flight guard, hashes & WKB double-guard."""

    def test_GLOBAL_ARC_14_overture_v3_guard(self) -> None:
        ov_root, rel, ds = self.tmp_path / "overture", "2026-11-18.0", "brussels"
        ds_dir, man_path = ov_root / rel / ds, ov_root / "manifests" / "overture_manifest.json"
        man_path.parent.mkdir(parents=True, exist_ok=True)
        for sub in ("divisions", "profiles", "morphology", "routing"):
            (ds_dir / "derived" / sub).mkdir(parents=True, exist_ok=True)

        road_csv, brands_csv = self.tmp_path / "road_magnets_cfg.csv", self.tmp_path / "brands_affluence_cfg.csv"
        road_csv.write_text("# comment a\nroad_class,is_habitable_magnet\nresidential,true\n", encoding="utf-8")
        brands_csv.write_text("# comment b\nbrand_pattern,affluence_score\n*,0.5\n", encoding="utf-8")

        # 1. CSV content hash determinism (insensitive to '#' comments, sensitive to data)
        h_road_1 = compute_csv_content_sha256(road_csv)
        road_csv.write_text("# another comment\n\nroad_class,is_habitable_magnet\nresidential,true\n# trailing\n", encoding="utf-8")
        assert compute_csv_content_sha256(road_csv) == h_road_1 and len(h_road_1) == 64
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            compute_csv_content_sha256(self.tmp_path / "missing.csv")

        tbl_scalar = pa.table({"id": ["e1", "e2"]})
        tbl_wkb = pa.table({"id": ["e1", "e2"], "geometry": pa.array([b"\x01\x01", b"\x01\x02"], type=pa.binary())}).replace_schema_metadata({b"geo": b'{"primary_column":"geometry"}'})
        files_meta: Dict[str, Any] = {}
        for sk in _ACTIVE_6:
            pq_p = ds_dir / f"raw_{sk}_{ds}.parquet"
            pq.write_table(tbl_scalar, pq_p, compression="SNAPPY")
            files_meta[pq_p.name] = {"rows": 2, "size_bytes": pq_p.stat().st_size}

        for sub, m_fn, m_schema, items in (
            ("divisions", "divisions_manifest.json", "overture_divisions_v1", [(k, fn, False) for k, fn in _DIV_FILES]),
            ("profiles", "profiles_manifest.json", "overture_profiles_v1", [(k, fn, False) for k, fn in _PROF_FILES]),
            ("morphology", "morphology_manifest.json", "overture_morphology_v1", list(_MORPH_FILES)),
            ("routing", "routing_manifest.json", "overture_routing_v1", list(_ROUTING_FILES)),
        ):
            sd, arts = ds_dir / "derived" / sub, {}
            for k, fn, is_wkb in items:
                p = sd / fn
                pq.write_table(tbl_wkb if is_wkb else tbl_scalar, p, compression="ZSTD")
                arts[k] = {"filename": fn, "row_count": 2, "size_bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
            (sd / m_fn).write_text(json.dumps({"manifest_schema": m_schema, "artifacts": arts}, sort_keys=True), encoding="utf-8")

        cfg: Dict[str, Any] = dict(self.config)
        cfg.update({
            "global.overture_base_dir": ov_root.as_posix(), "global.overture_manifest_path": man_path.as_posix(),
            "global.overture_release": "active", "global.overture_source_dataset": ds,
            "enrich_gtfs_layer_res12.enabled": True,
            "overture_build_routing_targets.road_magnets_cfg_csv": road_csv.as_posix(),
            "overture_build_routing_targets.brands_affluence_cfg_csv": brands_csv.as_posix(),
            **{f"global.{sk}": True for sk in _ACTIVE_6},
        })

        # 2. Collect derived V3 + deterministic 16-hex hashes + nominal preflight V3 & retro-compat V2
        collected = inspect_and_collect_overture_derived(ds_dir, rel, ds, config=cfg, require_v3=True)
        h_orig, h_targ = collected["overture_origins_hash"], collected["overture_targets_hash"]
        assert collected["schema_version"] == "overture_v3" and len(h_orig) == 16 and len(h_targ) == 16 and h_orig != h_targ
        recomputed = compute_overture_v3_hashes(rel, ds, collected["sections"]["derived_routing"]["artifacts"], config=cfg)
        assert recomputed["overture_origins_hash"] == h_orig and recomputed["overture_targets_hash"] == h_targ

        os.symlink(rel, ov_root / "active")
        ds_man_p = ds_dir / "dataset_manifest.json"
        ds_man_v3: Dict[str, Any] = {
            "schema_version": "overture_v3", "contract_compatible": True, "diff_severity": "INFO", "files": files_meta,
            **collected["sections"], "overture_origins_hash": h_orig, "overture_targets_hash": h_targ,
            "road_magnets_cfg_sha256": collected["road_magnets_cfg_sha256"], "brands_cfg_sha256": collected["brands_cfg_sha256"],
        }
        ov_man_v3: Dict[str, Any] = {
            "schema_version": "overture_v3", "active_release": rel, "revision_id": f"OVERTURE_REV_20261205T190000_{rel}",
            "datasets": {ds: {"schema_version": "overture_v3", "contract_compatible": True, "diff_severity": "INFO", **collected["sections"], "overture_origins_hash": h_orig, "overture_targets_hash": h_targ}},
        }
        ds_man_p.write_text(json.dumps(ds_man_v3), encoding="utf-8")
        man_path.write_text(json.dumps(ov_man_v3), encoding="utf-8")

        pf_ok = verify_overture_preflight(cfg, ["build_daas_index_res12"])
        assert pf_ok["schema_version"] == "overture_v3" and pf_ok["derived_profiles_checked"] == 6 and pf_ok["derived_morphology_checked"] == 9 and pf_ok["derived_routing_checked"] == 8
        assert pf_ok["overture_origins_hash"] == h_orig and pf_ok["overture_targets_hash"] == h_targ
        with pytest.raises(FileNotFoundError, match=r'\[GLOBAL-ARC-14\].*stages="0-60"'):
            verify_overture_preflight(dict(cfg, **{"global.overture_source_dataset": "missing_ds"}), ["build_daas_index_res12"])

        v2_dir = ov_root / "2026-10-21.0" / ds
        for sub, m_fn, v2_items in (("divisions", "divisions_manifest.json", _DIV_FILES), ("profiles", "profiles_manifest.json", tuple(x for x in _PROF_FILES if x[0] != "poi_brand_catalog_full"))):
            sd = v2_dir / "derived" / sub
            sd.mkdir(parents=True, exist_ok=True)
            v2_arts: Dict[str, Any] = {}
            for k, fn in v2_items:
                p = sd / fn
                pq.write_table(tbl_scalar, p, compression="ZSTD")
                v2_arts[k] = {"filename": fn, "row_count": 2, "size_bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
            (sd / m_fn).write_text(json.dumps({"manifest_schema": f"overture_{sub}_v1", "artifacts": v2_arts}), encoding="utf-8")
        assert inspect_and_collect_overture_derived(v2_dir, "2026-10-21.0", ds, config=cfg, require_v3=False)["schema_version"] == "overture_v2"
        v2_doc = {"schema_version": "overture_v2"}
        v2_pf = verify_overture_v3_preflight_artifacts(ds_dir, rel, ds, None, v2_doc, config=cfg, require_v3=False)
        assert v2_pf["v3_verified"] is False and v2_pf["derived_profiles_v3_checked"] == 0
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_v3_preflight_artifacts(ds_dir, rel, ds, None, v2_doc, config=cfg, require_v3=True)

        # 3. Fail-Fast O(1): CSV drift, QGIS/Scalar WKB, GZIP, poi_brand_catalog_full v3, missing & manifest tamper
        saved_road, saved_brands = road_csv.read_text(encoding="utf-8"), brands_csv.read_text(encoding="utf-8")
        road_csv.write_text(saved_road + "tertiary,true\n", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*overture_origins_hash"):
            verify_overture_preflight(cfg, ["build_daas_index_res12"])
        road_csv.write_text(saved_road, encoding="utf-8")
        brands_csv.write_text(saved_brands + "delhaize,0.9\n", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*overture_targets_hash"):
            verify_overture_preflight(cfg, ["build_daas_index_res12"])
        brands_csv.write_text(saved_brands, encoding="utf-8")

        tamper_cases = (
            ("derived_morphology", "morphology", "morphology_manifest.json", "ov_road_magnets_res12", pa.table({"id": ["e1", "e2"]}), "ZSTD", r"\[GLOBAL-ARC-14\].*QGIS WKB"),
            ("derived_morphology", "morphology", "morphology_manifest.json", "ov_road_magnets_res12", pa.table({"id": ["e1", "e2"], "geometry": pa.array([b"\x01\x01", b"\x01\x02"], type=pa.binary())}), "ZSTD", r"\[GLOBAL-ARC-14\].*QGIS WKB"),
            ("derived_morphology", "morphology", "morphology_manifest.json", "ov_road_magnets_res12", pa.table({"id": ["e1", "e2"], "geometry": pa.array([b"\x01\x01", None], type=pa.binary())}).replace_schema_metadata({b"geo": b"{}"}), "ZSTD", r"\[GLOBAL-ARC-14\].*QGIS WKB"),
            ("derived_morphology", "morphology", "morphology_manifest.json", "ov_road_canopy_res9", tbl_wkb, "ZSTD", r"\[GLOBAL-ARC-14\].*Scalar WKB"),
            ("derived_profiles", "profiles", "profiles_manifest.json", "poi_brand_catalog_full", tbl_wkb, "ZSTD", r"\[GLOBAL-ARC-14\].*Scalar WKB"),
            ("derived_profiles", "profiles", "profiles_manifest.json", "poi_brand_catalog_full", tbl_scalar, "GZIP", r"\[GLOBAL-ARC-14\].*codec=GZIP"),
            ("derived_routing", "routing", "routing_manifest.json", "ov_origins_res11", tbl_wkb, "ZSTD", r"\[GLOBAL-ARC-14\].*Scalar WKB"),
            ("derived_routing", "routing", "routing_manifest.json", "ov_origins_res11", tbl_scalar, "GZIP", r"\[GLOBAL-ARC-14\].*codec=GZIP"),
        )
        for sec_k, sub_d, m_fn, art_k, bad_tbl, codec, err_re in tamper_cases:
            art_p, m_p = ds_dir / "derived" / sub_d / f"{art_k}.parquet", ds_dir / "derived" / sub_d / m_fn
            saved_b, saved_m = art_p.read_bytes(), m_p.read_text(encoding="utf-8")
            pq.write_table(bad_tbl, art_p, compression=codec)
            m_doc = json.loads(saved_m)
            m_doc["artifacts"][art_k]["size_bytes"] = art_p.stat().st_size
            m_p.write_text(json.dumps(m_doc, sort_keys=True), encoding="utf-8")
            m_sha = hashlib.sha256(m_p.read_bytes()).hexdigest()
            ds_man_v3[sec_k]["manifest_sha256"] = ov_man_v3["datasets"][ds][sec_k]["manifest_sha256"] = m_sha
            ds_man_p.write_text(json.dumps(ds_man_v3), encoding="utf-8"); man_path.write_text(json.dumps(ov_man_v3), encoding="utf-8")
            with pytest.raises(ValueError, match=err_re):
                verify_overture_preflight(cfg, ["build_daas_index_res12"])
            art_p.write_bytes(saved_b); m_p.write_text(saved_m, encoding="utf-8")
            orig_sha = hashlib.sha256(m_p.read_bytes()).hexdigest()
            ds_man_v3[sec_k]["manifest_sha256"] = ov_man_v3["datasets"][ds][sec_k]["manifest_sha256"] = orig_sha
            ds_man_p.write_text(json.dumps(ds_man_v3), encoding="utf-8"); man_path.write_text(json.dumps(ov_man_v3), encoding="utf-8")

        pm_p, cat_p = ds_dir / "derived" / "profiles" / "profiles_manifest.json", ds_dir / "derived" / "profiles" / "poi_brand_catalog_full.parquet"
        saved_pm, saved_cat = pm_p.read_text(encoding="utf-8"), cat_p.read_bytes()
        pm_no_cat = json.loads(saved_pm); pm_no_cat["artifacts"].pop("poi_brand_catalog_full")
        pm_p.write_text(json.dumps(pm_no_cat, sort_keys=True), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[REG-DL-03\].*\[GLOBAL-ARC-14\]"):
            inspect_and_collect_overture_derived(ds_dir, rel, ds, config=cfg, require_v3=True)
        pm_sha = hashlib.sha256(pm_p.read_bytes()).hexdigest()
        ds_man_v3["derived_profiles"]["manifest_sha256"] = ov_man_v3["datasets"][ds]["derived_profiles"]["manifest_sha256"] = pm_sha
        ds_man_p.write_text(json.dumps(ds_man_v3), encoding="utf-8"); man_path.write_text(json.dumps(ov_man_v3), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_preflight(cfg, ["build_daas_index_res12"])
        pm_p.write_text(saved_pm, encoding="utf-8")
        ds_man_v3["derived_profiles"]["manifest_sha256"] = ov_man_v3["datasets"][ds]["derived_profiles"]["manifest_sha256"] = hashlib.sha256(pm_p.read_bytes()).hexdigest()
        ds_man_p.write_text(json.dumps(ds_man_v3), encoding="utf-8"); man_path.write_text(json.dumps(ov_man_v3), encoding="utf-8")

        cat_p.unlink()
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*poi_brand_catalog_full"):
            verify_overture_preflight(cfg, ["build_daas_index_res12"])
        cat_p.write_bytes(saved_cat)

        orig_p, mm_p = ds_dir / "derived" / "routing" / "ov_origins_res11.parquet", ds_dir / "derived" / "morphology" / "morphology_manifest.json"
        saved_orig, saved_mm = orig_p.read_bytes(), mm_p.read_text(encoding="utf-8")
        orig_p.unlink()
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*ov_origins_res11"):
            verify_overture_preflight(cfg, ["build_daas_index_res12"])
        orig_p.write_bytes(saved_orig); mm_p.write_text(saved_mm + " ", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*manifest_sha256"):
            verify_overture_preflight(cfg, ["build_daas_index_res12"])
        mm_p.write_text(saved_mm, encoding="utf-8")

        # 4. Capsule-first derived/, os.link hardlinks/EXDEV, promote --run, Fail-Fast & incremental fallback
        runs_root = Path(cfg["global.output_base_dir"])
        cap_old, cap_new = runs_root / "overture" / f"OVERTURE_20261221T100000_{rel}_{ds}", runs_root / "overture" / f"OVERTURE_20261222T120000_{rel}_{ds}"
        res_link = materialize_derived_hardlinks(ds_dir / "derived", cap_old / "derived")
        assert res_link["linked"] > 0 and res_link["copied"] == 0 and res_link["skipped"] == 0 and (ds_dir / "derived/divisions/division_L1_country.parquet").stat().st_ino == (cap_old / "derived/divisions/division_L1_country.parquet").stat().st_ino
        assert materialize_derived_hardlinks(ds_dir / "derived", cap_old / "derived") == {"linked": 0, "copied": 0, "skipped": res_link["linked"]}
        with patch("core.utils.dag.dag_overture_derived.os.link", side_effect=OSError(errno.EXDEV, "cross-device")):
            assert materialize_derived_hardlinks(ds_dir / "derived", cap_new / "derived") == {"linked": 0, "copied": res_link["linked"], "skipped": 0}
        with patch("core.utils.dag.dag_overture_derived.os.link", side_effect=OSError(errno.EACCES, "denied")), pytest.raises(OSError, match=r"\[REG-DL-03\].*\[GLOBAL-ARC-27\]"):
            materialize_derived_hardlinks(ds_dir / "derived", self.tmp_path / "fail_hl")
        assert find_latest_overture_derived_run(cfg, rel, ds) == cap_new

        for extra_sk in ("divisions_division", "divisions_division_area"): pq.write_table(tbl_scalar, ds_dir / f"raw_{extra_sk}_{ds}.parquet", compression="SNAPPY")
        ds_man_p.write_text(json.dumps({"schema_version": "overture_v1", "contract_compatible": True, "diff_severity": "INFO", "files": files_meta}, sort_keys=True), encoding="utf-8")
        tool = OvertureAdminTool(config=cfg)
        assert tool.execute(overture_promote=True, release=rel, dataset=ds, run_id=cap_old.name)["schema_version"] == "overture_v3"
        ov_cap_doc, ds_after_prom = json.loads(man_path.read_text(encoding="utf-8")), json.loads(ds_man_p.read_text(encoding="utf-8"))
        assert ov_cap_doc["datasets"][ds]["derived_run_id"] == cap_old.name and ov_cap_doc["datasets"][ds]["derived_dir"] == (cap_old / "derived").as_posix()
        assert ds_after_prom["schema_version"] == "overture_v1" and not any(k.startswith("derived_") for k in ds_after_prom)
        assert tool.execute(overture_promote=True, release=rel, dataset=ds)["schema_version"] == "overture_v3" and json.loads(man_path.read_text(encoding="utf-8"))["datasets"][ds]["derived_run_id"] == cap_new.name

        legacy_backup = self.tmp_path / "legacy_derived_bak"
        shutil.move((ds_dir / "derived").as_posix(), legacy_backup.as_posix())
        pf_cap = verify_overture_preflight(cfg, ["build_daas_index_res12"])
        assert pf_cap["schema_version"] == "overture_v3" and pf_cap["derived_run_id"] == cap_new.name and tool.execute(overture_check=True, release=rel, dataset=ds)["status"] == "OK"
        mk_out = subprocess.run(["make", "-n", "overture-promote", f"release={rel}", f"dataset={ds}", f"run={cap_new.name}"], cwd=str(Path(__file__).resolve().parents[3]), capture_output=True, text=True, check=True).stdout
        assert f'--run \\"{cap_new.name}\\"' in mk_out

        shutil.move(legacy_backup.as_posix(), (ds_dir / "derived").as_posix())
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            resolve_overture_derived_root(cfg, release=rel, dataset=ds, ds_entry={"derived_run_id": f"OVERTURE_20990101T000000_{rel}_{ds}"})
        with patch("core.utils.dag.dag_overture_derived.logger.warning") as mock_warn:
            assert resolve_overture_derived_root(cfg, release=rel, dataset=ds, ds_entry={}) == ds_dir / "derived" and any("[GLOBAL-ARC-14]" in str(c.args[0]) for c in mock_warn.call_args_list)
        cfg_no_pf = {k: v for k, v in cfg.items() if k not in ("overture_build_division_store.persistent_fallback_dir", "dags.overture.persistent_fallback_dirs")}
        assert StageFallbackResolverMixin._resolve_stage_fallback("overture_build_division_store", cfg_no_pf, runs_root, f"OVERTURE_*_{rel}_{ds}", {}) == cap_new / "derived" / "divisions"
