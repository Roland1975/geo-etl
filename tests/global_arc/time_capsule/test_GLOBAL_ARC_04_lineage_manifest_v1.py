# tests/global_arc/time_capsule/test_GLOBAL_ARC_04_lineage_manifest_v1.py

import ast
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any, Dict
from unittest.mock import patch
import yaml

from core.mixins.infra_build_isochrones_res9.mixin_infra_manifest_publisher import InfraManifestPublisherMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths
from core.utils.execution.exec_valhalla_h3_coverage import compute_toi_required_h3_res6
from core.utils.utils_time_capsule import (
    build_lineage_manifest, compute_cache_res6_hash, compute_valhalla_graph_hash,
    extract_capsule_traceability_fields, freeze_run_artifacts, resolve_git_commit_sha,
    resolve_run_traceability, resolve_v3_lineage_hashes,
)
from tests.base_test import BaseValhallaTest
from tests.global_arc.time_capsule.mixin_time_capsule import TimeCapsuleSuiteMixin


class TestGlobalArc04LineageManifestV1(TimeCapsuleSuiteMixin, BaseValhallaTest):
    """[GLOBAL-ARC-4] & [REG-VAL-11] Hermetic tests for lineage_v1 manifest, graph/cache hashes and infra_v3 parity."""

    def test_GLOBAL_ARC_04_lineage_manifest_v1(self) -> None:
        # 1. Determinism & sensitivity of compute_valhalla_graph_hash()
        t_a, t_b = "861fa4407ffffff", "861fa4417ffffff"
        gh_1 = compute_valhalla_graph_hash("aaaa1111bbbb2222", "pbf_sha_1", "gtfs_sha_1", [t_b, t_a])
        gh_2 = compute_valhalla_graph_hash("aaaa1111bbbb2222", "pbf_sha_1", "gtfs_sha_1", [t_a, t_b, t_a])
        assert len(gh_1) == 16 and gh_1 == gh_2
        assert compute_valhalla_graph_hash("aaaa1111bbbb2223", "pbf_sha_1", "gtfs_sha_1", [t_a, t_b]) != gh_1
        assert compute_valhalla_graph_hash("aaaa1111bbbb2222", "pbf_sha_2", "gtfs_sha_1", [t_a, t_b]) != gh_1
        assert compute_valhalla_graph_hash("aaaa1111bbbb2222", "pbf_sha_1", "gtfs_sha_2", [t_a, t_b]) != gh_1
        assert compute_valhalla_graph_hash("aaaa1111bbbb2222", "pbf_sha_1", "gtfs_sha_1", [t_a]) != gh_1

        # 2. Scope isolation & O(1) metadata sensitivity of compute_cache_res6_hash()
        iso_contract = ParquetContractValidator.get_valhalla_isochrones_res9_contract()
        iso_rel = f"cache_iso/{t_a}__isochrones_res9__deadbeef.parquet"
        self.given_parquet("t_iso_a1", iso_contract, rows=[{"mode": "'walk'", "origin_h3": 1, "target_res9": 2, "min_contour_min": 5, "origin_res": 9}], filename=iso_rel)
        tbl_dirs = {"valhalla_isochrones_res9": self.tmp_path / "cache_iso"}
        ch_base = compute_cache_res6_hash("aaaa1111bbbb2222", "gtfs_sha_1", "prof_a", [t_a], tbl_dirs)
        assert len(ch_base) == 16
        self.given_parquet("t_iso_b1", iso_contract, rows=[{"mode": "'walk'", "origin_h3": 3, "target_res9": 4, "min_contour_min": 10, "origin_res": 9}], filename=f"cache_iso/{t_b}__isochrones_res9__deadbeef.parquet")
        assert compute_cache_res6_hash("aaaa1111bbbb2222", "gtfs_sha_1", "prof_a", [t_a], tbl_dirs) == ch_base
        self.given_parquet("t_iso_a2", iso_contract, rows=[{"mode": "'walk'", "origin_h3": 1, "target_res9": 2, "min_contour_min": 5, "origin_res": 9}, {"mode": "'bike'", "origin_h3": 1, "target_res9": 5, "min_contour_min": 10, "origin_res": 9}], filename=iso_rel)
        assert compute_cache_res6_hash("aaaa1111bbbb2222", "gtfs_sha_1", "prof_a", [t_a], tbl_dirs) != ch_base

        # 3. osm_pbf_hash priority (infra_prepared_v1) vs mono-PBF & multi-PBF fallbacks
        cfg: Dict[str, Any] = dict(self.config)
        prep_dir = self.tmp_path / "infra_prepared" / "2026-11-26"
        prep_dir.mkdir(parents=True, exist_ok=True)
        (prep_dir / "benelux_fr_de__osm.osm.pbf").write_bytes(b"prepared-pbf-payload-01")
        prep_sha = hashlib.sha256(b"prepared-pbf-payload-01").hexdigest()
        (prep_dir / "infra_prepared_manifest.json").write_text(
            json.dumps({"schema_version": "infra_prepared_v1", "drop_id": "2026-11-26", "pbf_output_sha256": prep_sha}),
            encoding="utf-8",
        )
        cfg["global.infra_prepared_dir"] = (self.tmp_path / "infra_prepared").as_posix()
        cfg["global.active_infra_drop"] = "2026-11-26"
        cfg["global.active_gtfs_profile"] = "benelux_fr_de__gtfs_peak"
        cfg["global.active_osm_bundle"] = "benelux_fr_de__osm"
        cfg["global.active_toi"] = "uccle_churchill"
        cfg["global.infra_manifest_path"] = (self.tmp_path / "infra_manifests" / "infra_manifest.json").as_posix()
        cfg["global.valhalla_tiles_base_dir"] = (self.tmp_path / "valhalla_tiles").as_posix()
        cfg["global.gtfs_patched_base_dir"] = (self.tmp_path / "gtfs_patched").as_posix()
        cfg["global.transit_baseline_dir"] = (self.tmp_path / "transit_baseline").as_posix()
        cfg["global.overture_release"] = "2026-10-21.0"
        cfg["global.overture_source_dataset"] = "uccle_churchill"
        cfg["overture_fetch_raw.candidate_release"] = "2026-11-18.0"
        cfg["overture_fetch_raw.candidate_dataset"] = "uccle_churchill"

        cache_info = resolve_valhalla_cache_paths(cfg)
        req_tiles = compute_toi_required_h3_res6(cfg, toi_slug="uccle_churchill")
        assert len(req_tiles) >= 1
        iso_dir = Path(cache_info["isochrones_res9_dir"])
        gtfs_h8 = str(cache_info["gtfs_bundle_hash"])[:8]
        tiles_meta: Dict[str, Any] = {}
        for idx, t_hex in enumerate(req_tiles):
            rel_pq = (iso_dir / f"{t_hex}__isochrones_res9__{gtfs_h8}.parquet").relative_to(self.tmp_path).as_posix()
            self.given_parquet(
                f"t_req_iso_{idx}",
                iso_contract,
                rows=[{"mode": "'walk'", "origin_h3": idx + 1, "target_res9": idx + 2, "min_contour_min": 5, "origin_res": 9}],
                filename=rel_pq,
            )
            tiles_meta[t_hex] = {"status": "complete", "covered_tois": ["uccle_churchill"]}
        pm_path = Path(cache_info["profile_manifest_path"])
        pm_path.parent.mkdir(parents=True, exist_ok=True)
        pm_path.write_text(
            json.dumps({"schema_version": "infra_v3", "cache_layout": "h3_res6_v2", "tables": {"valhalla_isochrones_res9": {"tiles": tiles_meta}}}),
            encoding="utf-8",
        )

        # Prepared manifest priority check
        lin_prep = build_lineage_manifest(self.make_run_dir("ISO_PREP_CHECK"), cfg, dag_name="iso")
        assert lin_prep["osm_pbf_hash"] == prep_sha and lin_prep["drop_date"] == "2026-11-26"

        # Mono-PBF fallback without prepared manifest
        cfg_mono = dict(cfg)
        cfg_mono["global.infra_prepared_dir"] = (self.tmp_path / "missing_prep").as_posix()
        cfg_mono["global.active_infra_drop"] = ""
        mono_info = dict(cache_info)
        mono_info["osm_bundle_id"] = "legacy_mono"
        mono_info["manifest"] = {"osm_pbf": {"sample_sha256": "mono_sample_sha_99"}}
        with patch("core.utils.time_capsule.capsule_lineage.resolve_valhalla_cache_paths", return_value=mono_info):
            lin_mono = build_lineage_manifest(self.make_run_dir("ISO_MONO_CHECK"), cfg_mono, dag_name="iso")
        assert lin_mono["osm_pbf_hash"] == "mono_sample_sha_99"

        # Multi-PBF deterministic fallback without prepared manifest
        multi_info = dict(cache_info)
        multi_info["osm_bundle_id"] = "legacy_multi"
        multi_info["manifest"] = {"osm_pbfs": [{"sample_sha256": "sha_b"}, {"sample_sha256": "sha_a"}]}
        expected_multi_sha = hashlib.sha256(json.dumps(["sha_a", "sha_b"], separators=(",", ":")).encode("utf-8")).hexdigest()
        with patch("core.utils.time_capsule.capsule_lineage.resolve_valhalla_cache_paths", return_value=multi_info):
            lin_multi = build_lineage_manifest(self.make_run_dir("ISO_MULTI_CHECK"), cfg_mono, dag_name="iso")
        assert lin_multi["osm_pbf_hash"] == expected_multi_sha

        # 4. Backward-compatible infra_manifest.json (infra_v3) publication + 9 hashes & traceability in revisions/profiles copies
        infra_man_path = InfraManifestPublisherMixin.publish_infra_manifest_atomic(
            cfg, str(cache_info["tiles_hash"]), "uccle_churchill", "INFRA_TEST_RUN"
        )
        infra_doc = json.loads(infra_man_path.read_text(encoding="utf-8"))
        for legacy_k in ("schema_version", "tiles_hash", "graph_hash", "gtfs_bundle_hash", "active_gtfs_profile", "active_artifacts", "isochrones_coverage_tois"):
            assert legacy_k in infra_doc
        canonical_9_hashes = ("osm_pbf_hash", "gtfs_bundle_hash", "tiles_hash", "valhalla_graph_hash", "cache_res6_hash", "osm_graph_hash", "overture_origins_hash", "overture_targets_hash", "routing_cfg_hash")
        trace_4_keys = ("build_id", "lot_id", "batch_id", "git_commit")
        for new_k in ("drop_date", "compiled_h3_res6_tiles", *canonical_9_hashes, *trace_4_keys):
            assert new_k in infra_doc
        assert infra_doc["schema_version"] == "infra_v3" and infra_doc["drop_date"] == "2026-11-26"
        assert infra_doc["osm_pbf_hash"] == prep_sha and infra_doc["compiled_h3_res6_tiles"] == sorted(req_tiles)
        prof_copy = json.loads((infra_man_path.parent / "profiles" / "benelux_fr_de__gtfs_peak.json").read_text(encoding="utf-8"))
        rev_copy = json.loads((infra_man_path.parent / "revisions" / f"{infra_doc['revision_id']}.json").read_text(encoding="utf-8"))
        for hk in (*canonical_9_hashes, *trace_4_keys):
            assert prof_copy[hk] == infra_doc[hk] == rev_copy[hk]

        # 5. Exact parity infra_manifest.json <-> lineage_manifest.json (28 keys) + traceability batch/manual/historical fallback
        expected_28_keys = {
            "schema_version", "build_id", "lot_id", "batch_id", "git_commit", "run_id", "dag_name", "created_at_utc",
            "overture_release", "overture_dataset", "overture_run_id", "drop_date", "osm_bundle_id", *canonical_9_hashes,
            "profile", "active_toi", "res6_scope", "pinned_baseline_run", "pinned_graph_hash", "pinned_res6_scope",
        }
        p_yml, s_yml, c_yml = self.mock_yaml_payloads()
        head_sha = resolve_git_commit_sha()
        v3_h = resolve_v3_lineage_hashes(cfg)
        assert set(v3_h.keys()) == {"osm_graph_hash", "overture_origins_hash", "overture_targets_hash", "routing_cfg_hash", "overture_run_id"}
        with (
            patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "b211-lot144.1", "GEO_ETL_BATCH_ID": "ISO_20261207_222631_lot144.1"}),
            patch("core.utils.time_capsule.capsule_artifact_freezer.build_consolidated_yaml", side_effect=[p_yml, s_yml, p_yml, s_yml, p_yml, s_yml]),
            patch.object(ParquetContractValidator, "_load_yaml", return_value=c_yml),
        ):
            for dag_id, r_name in (("iso", "ISO_LINEAGE_TEST"), ("infra", "INFRA_LINEAGE_TEST"), ("overture", "OVERTURE_LINEAGE_TEST")):
                r_dir = self.make_run_dir(r_name)
                freeze_run_artifacts(r_dir, cfg, "v1.62", dag_name=dag_id)
                lin_path = r_dir / "lineage_manifest.json"
                assert lin_path.is_file() and not (r_dir / "html").exists() and (r_dir / "md" / "README.md").is_file() and not list(r_dir.glob("*.tmp.*"))
                lin_doc = json.loads(lin_path.read_text(encoding="utf-8"))
                assert set(lin_doc.keys()) == expected_28_keys and lin_doc["schema_version"] == "lineage_v1"
                assert lin_doc["build_id"] == "b211-lot144.1" and lin_doc["lot_id"] == "lot144.1" and lin_doc["batch_id"] == "ISO_20261207_222631_lot144.1" and lin_doc["git_commit"] == head_sha
                assert extract_capsule_traceability_fields(r_dir) == {k: lin_doc[k] for k in trace_4_keys}
                assert lin_doc["run_id"] == r_name and lin_doc["dag_name"] == dag_id
                assert yaml.safe_load((r_dir / "yaml" / "pipeline.yaml").read_text(encoding="utf-8"))["document"]["build_id"] == "b211-lot144.1"
                if dag_id == "iso":
                    assert lin_doc["overture_release"] == "2026-10-21.0" and lin_doc["valhalla_graph_hash"] == infra_doc["valhalla_graph_hash"] and lin_doc["cache_res6_hash"] == infra_doc["cache_res6_hash"]
                elif dag_id == "overture":
                    assert lin_doc["overture_release"] == "2026-11-18.0" and lin_doc["overture_run_id"] == r_name
        with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "b211-lot144.1", "GEO_ETL_BATCH_ID": ""}):
            manual_t = resolve_run_traceability()
            assert manual_t["batch_id"] == (f"manual@{head_sha}" if head_sha else "manual") and manual_t["lot_id"] == "lot144.1"
        hist_dir = self.make_run_dir("ISO_HISTORICAL_NO_LIN")
        (hist_dir / "yaml").mkdir(parents=True, exist_ok=True)
        (hist_dir / "yaml" / "pipeline.yaml").write_text("document:\n  title: Test\n  build_id: 'b199-lot120.2'\n", encoding="utf-8")
        assert extract_capsule_traceability_fields(hist_dir) == {"build_id": "b199-lot120.2", "lot_id": "lot120.2", "batch_id": "", "git_commit": ""}
        # Cross-release isolation & manifest priority: overture_manifest.json wins over stale dataset_manifest.json
        om_p = self.tmp_path / "ov_iso" / "overture_manifest.json"
        om_p.parent.mkdir(parents=True, exist_ok=True)
        ov_cap_id = "OVERTURE_20261222T120000_2026-11-18.0_uccle_churchill"
        om_p.write_text(json.dumps({"active_release": "2026-11-18.0", "datasets": {"uccle_churchill": {"overture_origins_hash": "aaaa000011112222", "overture_targets_hash": "bbbb000011112222", "derived_run_id": ov_cap_id}}}), encoding="utf-8")
        stale_ds_dir = self.tmp_path / "ov_iso" / "2026-11-18.0" / "uccle_churchill"
        stale_ds_dir.mkdir(parents=True, exist_ok=True)
        (stale_ds_dir / "dataset_manifest.json").write_text(json.dumps({"overture_origins_hash": "0000stale11112222", "overture_targets_hash": "9999stale11112222", "derived_run_id": "OVERTURE_STALE"}), encoding="utf-8")
        cfg_iso = dict(cfg, **{"global.overture_base_dir": (self.tmp_path / "ov_iso").as_posix(), "global.overture_manifest_path": om_p.as_posix()})
        h_other = resolve_v3_lineage_hashes(cfg_iso, overture_release="2026-10-21.0", overture_dataset="uccle_churchill")
        assert h_other["overture_origins_hash"] == "" and h_other["overture_targets_hash"] == "" and h_other["overture_run_id"] == ""
        h_match = resolve_v3_lineage_hashes(cfg_iso, overture_release="2026-11-18.0", overture_dataset="uccle_churchill")
        assert h_match["overture_origins_hash"] == "aaaa000011112222" and h_match["overture_targets_hash"] == "bbbb000011112222" and h_match["overture_run_id"] == ov_cap_id

        # 6. Decoupled exports lineage (standalone CSV defaults, explicit CSV overrides, parent ISO overture_run_id inheritance, non-ISO parent rejection, AST guard)
        cfg_exp_base = {k: v for k, v in cfg.items() if not k.startswith("exp_build_canonical_packs.commercial_")}
        m_exp_std = build_lineage_manifest(self.make_run_dir("EXP_STD_CHECK"), cfg_exp_base, dag_name="exports")
        assert len(m_exp_std) == 33
        parent_iso_dir = self.make_run_dir("ISO_20261222T120000_PARENT_OV")
        (parent_iso_dir / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "dag_name": "iso", "overture_release": "2026-11-18.0", "overture_dataset": "uccle_churchill", "overture_run_id": ov_cap_id}), encoding="utf-8")
        m_exp_inh = build_lineage_manifest(self.make_run_dir("EXP_INH_OV"), dict(cfg_exp_base, **{"exp_build_canonical_packs.parent_iso_run": parent_iso_dir.as_posix()}), dag_name="exports")
        assert len(m_exp_inh) == 33 and m_exp_inh["overture_run_id"] == ov_cap_id
        assert re.fullmatch(r"[0-9a-f]{64}", m_exp_std["territories_cfg_sha256"]) and re.fullmatch(r"[0-9a-f]{64}", m_exp_std["commercial_catalog_sha256"])
        ovr_dir = self.tmp_path / "exp_csv_override"
        ovr_dir.mkdir(parents=True, exist_ok=True)
        for fn, body in (("t.csv", "territory_slug\ncustom_a\n"), ("r.csv", "route_id\nr_a\n"), ("c.csv", "col_name\nc_a\n")):
            (ovr_dir / fn).write_text(body, encoding="utf-8")
        cfg_exp_ovr = dict(cfg_exp_base, **{
            "exp_build_canonical_packs.commercial_territories_cfg_csv": (ovr_dir / "t.csv").as_posix(),
            "exp_build_canonical_packs.commercial_portal_routing_cfg_csv": (ovr_dir / "r.csv").as_posix(),
            "exp_build_canonical_packs.commercial_columns_cfg_csv": (ovr_dir / "c.csv").as_posix(),
        })
        m_exp_ovr = build_lineage_manifest(self.make_run_dir("EXP_OVR_CHECK"), cfg_exp_ovr, dag_name="exports")
        assert m_exp_ovr["territories_cfg_sha256"] != m_exp_std["territories_cfg_sha256"]
        assert m_exp_ovr["commercial_catalog_sha256"] != m_exp_std["commercial_catalog_sha256"]
        bad_infra = self.make_run_dir("INFRA_20261219T000000_NON_ISO")
        (bad_infra / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "dag_name": "infra", "overture_dataset": "contaminated_ds", "active_toi": "contaminated_toi"}), encoding="utf-8")
        m_exp_bad = build_lineage_manifest(self.make_run_dir("EXP_BAD_PARENT"), dict(cfg_exp_base, **{"exp_build_canonical_packs.parent_iso_run": bad_infra.as_posix()}), dag_name="exports")
        assert m_exp_bad["parent_iso_run_id"] == bad_infra.name and m_exp_bad["overture_dataset"] == "uccle_churchill" and m_exp_bad["active_toi"] == "uccle_churchill"
        lin_ast = ast.parse(Path("core/utils/time_capsule/capsule_lineage.py").read_text(encoding="utf-8"))
        lin_imps = {n.module or "" for n in ast.walk(lin_ast) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(lin_ast) if isinstance(n, ast.Import) for a in n.names}
        assert not any("exports_catalog_loader" in m or "exports_preflight_guard" in m for m in lin_imps)
