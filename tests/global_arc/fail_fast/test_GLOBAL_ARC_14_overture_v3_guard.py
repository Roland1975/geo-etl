# tests/global_arc/fail_fast/test_GLOBAL_ARC_14_overture_v3_guard.py

import hashlib
import json
import os
from typing import Any, Dict, Tuple
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from core.utils.dag.overture_preflight_guard import verify_overture_preflight
from core.utils.dag.overture_v3_guard import (
    compute_csv_content_sha256,
    compute_overture_v3_hashes,
    inspect_and_collect_overture_derived,
    verify_overture_v3_preflight_artifacts,
)
from tests.base_test import BaseGeoETLTest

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
        assert pf_ok["schema_version"] == "overture_v3" and pf_ok["derived_morphology_checked"] == 9 and pf_ok["derived_routing_checked"] == 8
        assert pf_ok["overture_origins_hash"] == h_orig and pf_ok["overture_targets_hash"] == h_targ

        v2_doc = {"schema_version": "overture_v2"}
        assert verify_overture_v3_preflight_artifacts(ds_dir, rel, ds, None, v2_doc, config=cfg, require_v3=False)["v3_verified"] is False
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            verify_overture_v3_preflight_artifacts(ds_dir, rel, ds, None, v2_doc, config=cfg, require_v3=True)

        # 3. Fail-Fast O(1): CSV drift (origins & targets), QGIS WKB missing/geo/NULL, scalar leak, manifest tamper, missing & GZIP
        saved_road, saved_brands = road_csv.read_text(encoding="utf-8"), brands_csv.read_text(encoding="utf-8")
        road_csv.write_text(saved_road + "tertiary,true\n", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*overture_origins_hash"):
            verify_overture_preflight(cfg, ["build_daas_index_res12"])
        road_csv.write_text(saved_road, encoding="utf-8")

        brands_csv.write_text(saved_brands + "delhaize,0.9\n", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*overture_targets_hash"):
            verify_overture_preflight(cfg, ["build_daas_index_res12"])
        brands_csv.write_text(saved_brands, encoding="utf-8")

        mag_p, mm_p = ds_dir / "derived" / "morphology" / "ov_road_magnets_res12.parquet", ds_dir / "derived" / "morphology" / "morphology_manifest.json"
        saved_mag, saved_mm = mag_p.read_bytes(), mm_p.read_text(encoding="utf-8")
        for bad_tbl in (
            pa.table({"id": ["e1", "e2"]}),
            pa.table({"id": ["e1", "e2"], "geometry": pa.array([b"\x01\x01", b"\x01\x02"], type=pa.binary())}),
            pa.table({"id": ["e1", "e2"], "geometry": pa.array([b"\x01\x01", None], type=pa.binary())}).replace_schema_metadata({b"geo": b"{}"}),
        ):
            pq.write_table(bad_tbl, mag_p, compression="ZSTD")
            mm_doc = json.loads(saved_mm)
            mm_doc["artifacts"]["ov_road_magnets_res12"]["size_bytes"] = mag_p.stat().st_size
            mm_p.write_text(json.dumps(mm_doc, sort_keys=True), encoding="utf-8")
            m_sha = hashlib.sha256(mm_p.read_bytes()).hexdigest()
            ds_man_v3["derived_morphology"]["manifest_sha256"] = ov_man_v3["datasets"][ds]["derived_morphology"]["manifest_sha256"] = m_sha
            ds_man_p.write_text(json.dumps(ds_man_v3), encoding="utf-8"); man_path.write_text(json.dumps(ov_man_v3), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*QGIS WKB"):
                verify_overture_preflight(cfg, ["build_daas_index_res12"])
        mag_p.write_bytes(saved_mag); mm_p.write_text(saved_mm, encoding="utf-8")
        m_sha = hashlib.sha256(mm_p.read_bytes()).hexdigest()
        ds_man_v3["derived_morphology"]["manifest_sha256"] = ov_man_v3["datasets"][ds]["derived_morphology"]["manifest_sha256"] = m_sha
        ds_man_p.write_text(json.dumps(ds_man_v3), encoding="utf-8"); man_path.write_text(json.dumps(ov_man_v3), encoding="utf-8")

        can_p = ds_dir / "derived" / "morphology" / "ov_road_canopy_res9.parquet"
        saved_can = can_p.read_bytes()
        pq.write_table(tbl_wkb, can_p, compression="ZSTD")
        mm_doc = json.loads(saved_mm)
        mm_doc["artifacts"]["ov_road_canopy_res9"]["size_bytes"] = can_p.stat().st_size
        mm_p.write_text(json.dumps(mm_doc, sort_keys=True), encoding="utf-8")
        m_sha = hashlib.sha256(mm_p.read_bytes()).hexdigest()
        ds_man_v3["derived_morphology"]["manifest_sha256"] = ov_man_v3["datasets"][ds]["derived_morphology"]["manifest_sha256"] = m_sha
        ds_man_p.write_text(json.dumps(ds_man_v3), encoding="utf-8"); man_path.write_text(json.dumps(ov_man_v3), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*Scalar WKB"):
            verify_overture_preflight(cfg, ["build_daas_index_res12"])
        can_p.write_bytes(saved_can); mm_p.write_text(saved_mm, encoding="utf-8")
        m_sha = hashlib.sha256(mm_p.read_bytes()).hexdigest()
        ds_man_v3["derived_morphology"]["manifest_sha256"] = ov_man_v3["datasets"][ds]["derived_morphology"]["manifest_sha256"] = m_sha
        ds_man_p.write_text(json.dumps(ds_man_v3), encoding="utf-8"); man_path.write_text(json.dumps(ov_man_v3), encoding="utf-8")

        orig_p, rm_p = ds_dir / "derived" / "routing" / "ov_origins_res11.parquet", ds_dir / "derived" / "routing" / "routing_manifest.json"
        saved_orig, saved_rm = orig_p.read_bytes(), rm_p.read_text(encoding="utf-8")
        for bad_tbl, codec, err_re in ((tbl_wkb, "ZSTD", r"\[GLOBAL-ARC-14\].*Scalar WKB"), (tbl_scalar, "GZIP", r"\[GLOBAL-ARC-14\].*codec=GZIP")):
            pq.write_table(bad_tbl, orig_p, compression=codec)
            rm_doc = json.loads(saved_rm)
            rm_doc["artifacts"]["ov_origins_res11"]["size_bytes"] = orig_p.stat().st_size
            rm_p.write_text(json.dumps(rm_doc, sort_keys=True), encoding="utf-8")
            r_sha = hashlib.sha256(rm_p.read_bytes()).hexdigest()
            ds_man_v3["derived_routing"]["manifest_sha256"] = ov_man_v3["datasets"][ds]["derived_routing"]["manifest_sha256"] = r_sha
            ds_man_p.write_text(json.dumps(ds_man_v3), encoding="utf-8"); man_path.write_text(json.dumps(ov_man_v3), encoding="utf-8")
            with pytest.raises(ValueError, match=err_re):
                verify_overture_preflight(cfg, ["build_daas_index_res12"])

        orig_p.unlink()
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*ov_origins_res11"):
            verify_overture_preflight(cfg, ["build_daas_index_res12"])
        orig_p.write_bytes(saved_orig); rm_p.write_text(saved_rm, encoding="utf-8")
        mm_p.write_text(saved_mm + " ", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*manifest_sha256"):
            verify_overture_preflight(cfg, ["build_daas_index_res12"])
