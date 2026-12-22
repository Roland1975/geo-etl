# tests/reg/datalake/test_REG_DL_03_overture_promote_and_rollback.py

import hashlib
import json
import os
from pathlib import Path
import subprocess
from typing import Any, Dict
from unittest.mock import patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tests.base_test import BaseGeoETLTest
from tools.mixins.batch_scheduler.mixin_batch_runs import BatchRunsMixin
from tools.overture_admin import OvertureAdminTool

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
_DERIVED_SEED = (
    ("divisions", "divisions_manifest.json", ("L1_country", "L2_region", "L3_admin", "L4_locality", "L5_neighborhood", "division_h3_res9_bridge", "country_envelopes")),
    ("profiles", "profiles_manifest.json", ("address_profile_by_cell", "address_unmatched_residuals", "building_3d_calibration", "poi_brand_chains", "places_quality_calibration")),
)


class TestRegDl03OverturePromoteAndRollback(BaseGeoETLTest):
    """[REG-DL-03], [GLOBAL-ARC-52] & [TOOL-DEVEX-01] Overture bootstrap, status, check, diff, promote, rollback & Makefile."""

    def test_REG_DL_03_overture_promote_and_rollback(self) -> None:
        ov_root = self.tmp_path / "overture"
        man_path = ov_root / "manifests" / "overture_manifest.json"
        rel1, rel2, ds = "2026-10-21.0", "2026-11-18.0", "brussels"
        tbl1 = pa.table({"id": ["a1", "a2"]})
        tbl2 = pa.table({"id": ["b1", "b2", "b3"]})

        for rel, tbl in ((rel1, tbl1), (rel2, tbl2)):
            d = ov_root / rel / ds
            d.mkdir(parents=True, exist_ok=True)
            for sk in _ACTIVE_8:
                pq.write_table(tbl, d / f"raw_{sk}_{ds}.parquet", compression="SNAPPY")

        cfg: Dict[str, Any] = dict(self.config)
        cfg.update({
            "global.output_base_dir": (self.tmp_path / "runs").as_posix(),
            "global.overture_base_dir": ov_root.as_posix(),
            "global.overture_manifest_path": man_path.as_posix(),
            "global.overture_release": rel1,
            "global.overture_source_dataset": ds,
            "overture_fetch_raw.candidate_release": rel2,
            "overture_fetch_raw.candidate_dataset": ds,
        })
        tool = OvertureAdminTool(config=cfg)

        # 1. Bootstrap dry-run (0 disk mutations) then live bootstrap
        dry_res = tool.execute(overture_bootstrap=True, release=rel1, dry_run=True)
        assert dry_res["dry_run"] is True and not man_path.exists() and not (ov_root / "active").exists()

        boot_res = tool.execute(overture_bootstrap=True, release=rel1, dry_run=False)
        assert boot_res["dry_run"] is False and boot_res["release"] == rel1
        assert boot_res["revision_id"].startswith("OVERTURE_REV_")
        assert man_path.is_file() and (ov_root / rel1 / ds / "dataset_manifest.json").is_file()
        assert os.readlink(ov_root / "active") == rel1
        rev1 = boot_res["revision_id"]
        rm_boot = json.loads((ov_root / rel1 / "release_manifest.json").read_text(encoding="utf-8"))
        assert rm_boot["release"] == rel1 and rm_boot["producer_action"] == "bootstrap" and rm_boot["revision_id"] == rev1
        assert ds in rm_boot["datasets"] and rm_boot["build_id"] and rm_boot["git_commit"]
        for doc_p in (man_path, ov_root / rel1 / ds / "dataset_manifest.json"):
            tdoc = json.loads(doc_p.read_text(encoding="utf-8"))
            assert str(tdoc["build_id"]).strip().lower() not in ("", "unknown")
            assert str(tdoc["git_commit"]).strip().lower() not in ("", "unknown")

        # 2. Status & Check (nominal + Fail-Fast on desync symlink)
        st = tool.execute(overture_status=True)
        assert st["manifest_status"] == "OK" and st["active_release"] == rel1 and st["revision_id"] == rev1
        chk = tool.execute(overture_check=True)
        assert chk["status"] == "OK" and chk["release"] == rel1

        (ov_root / "active").unlink()
        with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            tool.execute(overture_check=True)
        os.symlink(rel1, ov_root / "active")

        # 3. Diff summary (computes overture_diff_report.json when absent)
        diff_res = tool.execute(overture_diff=True, release=rel2, baseline=rel1, dataset=ds)
        assert diff_res["candidate_release"] == rel2 and diff_res["baseline_release"] == rel1
        assert (ov_root / rel2 / ds / "overture_diff_report.json").is_file()

        # 4. Promote matrix: BREAKING always blocked, WARN blocked without --force-warn, INFO/force-warn OK + --sync-ini
        ds2_man = ov_root / rel2 / ds / "dataset_manifest.json"
        ds2_man.write_text(json.dumps({"schema_version": "overture_v1", "contract_compatible": True, "diff_severity": "BREAKING"}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[REG-DL-03\].*BREAKING"):
            tool.execute(overture_promote=True, release=rel2, force_warn=True)

        ds2_man.write_text(json.dumps({"schema_version": "overture_v1", "contract_compatible": False, "diff_severity": "INFO"}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[REG-DL-03\].*contract_compatible"):
            tool.execute(overture_promote=True, release=rel2, force_warn=True)

        ds2_man.write_text(json.dumps({"schema_version": "overture_v1", "contract_compatible": True, "diff_severity": "WARN"}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[REG-DL-03\].*WARN"):
            tool.execute(overture_promote=True, release=rel2, force_warn=False)

        cap_v2 = self.tmp_path / "runs" / "overture" / f"OVERTURE_20261128T100000_{rel2}_{ds}"
        for sub, m_fn, keys in _DERIVED_SEED:
            sd = cap_v2 / "derived" / sub
            sd.mkdir(parents=True, exist_ok=True)
            arts: Dict[str, Any] = {}
            for k in keys:
                fp = sd / f"{k}.parquet"
                pq.write_table(tbl2, fp, compression="ZSTD")
                with fp.open("rb") as fh:
                    arts[k] = {"filename": fp.name, "row_count": 3, "size_bytes": fp.stat().st_size, "sha256": hashlib.file_digest(fh, "sha256").hexdigest()}
            (sd / m_fn).write_text(json.dumps({"manifest_schema": f"overture_{sub}_v1", "artifacts": arts}), encoding="utf-8")

        tmp_ini = self.tmp_path / "ingest_overture_transit.ini"
        tmp_ini.write_text("[ingest_overture_transit]\noverture_release = 2026-10-21.0\n", encoding="utf-8")
        prom_warn = tool.execute(overture_promote=True, release=rel2, force_warn=True, sync_ini=True, ini_path=tmp_ini)
        assert prom_warn["release"] == rel2 and prom_warn["previous_revision_id"] == rev1 and prom_warn["ini_synced"] is True
        assert not (ov_root / rel2 / ds / "derived").exists()
        ov_doc_v2, ds2_doc_v2 = json.loads(man_path.read_text(encoding="utf-8")), json.loads(ds2_man.read_text(encoding="utf-8"))
        assert ov_doc_v2["schema_version"] == "overture_v2" and ov_doc_v2["datasets"][ds]["derived_run_id"] == cap_v2.name and ov_doc_v2["datasets"][ds]["derived_dir"] == (cap_v2 / "derived").as_posix()
        assert ds2_doc_v2["schema_version"] == "overture_v1" and not any(k.startswith("derived_") for k in ds2_doc_v2)
        assert os.readlink(ov_root / "active") == rel2
        assert f"overture_release = {rel2}" in tmp_ini.read_text(encoding="utf-8")
        assert tmp_ini.with_name("ingest_overture_transit.ini.bak").is_file()
        rev2 = prom_warn["revision_id"]
        rm_p2 = json.loads((ov_root / rel2 / "release_manifest.json").read_text(encoding="utf-8"))
        assert rm_p2["release"] == rel2 and rm_p2["producer_action"] == "promote" and rm_p2["revision_id"] == rev2 and ds in rm_p2["datasets"]
        assert rm_p2["build_id"] and rm_p2["git_commit"] and rm_p2["git_commit"].lower() != "unknown"

        # 5. Rollback implicit (previous_revision_id) & explicit (--rev OVERTURE_REV_*)
        rb_imp = tool.execute(overture_rollback=True, sync_ini=True, ini_path=tmp_ini)
        assert rb_imp["action"] == "rollback" and rb_imp["release"] == rel1 and rb_imp["rolled_back_to_revision"] == rev1
        assert os.readlink(ov_root / "active") == rel1
        assert f"overture_release = {rel1}" in tmp_ini.read_text(encoding="utf-8")
        rm_rb1 = json.loads((ov_root / rel1 / "release_manifest.json").read_text(encoding="utf-8"))
        assert rm_rb1["release"] == rel1 and rm_rb1["producer_action"] == "rollback" and rm_rb1["revision_id"] == rb_imp["revision_id"]

        rb_exp = tool.execute(overture_rollback=True, rev=rev2)
        assert rb_exp["release"] == rel2 and rb_exp["rolled_back_to_revision"] == rev2
        assert os.readlink(ov_root / "active") == rel2
        rm_rb2 = json.loads((ov_root / rel2 / "release_manifest.json").read_text(encoding="utf-8"))
        assert rm_rb2["release"] == rel2 and rm_rb2["producer_action"] == "rollback" and rm_rb2["revision_id"] == rb_exp["revision_id"]

        # 6. Zero hardcoded release literal in mixin_batch_runs.py & concrete release preservation
        repo_root = Path(__file__).resolve().parents[3]
        mbr_src = (repo_root / "tools/mixins/batch_scheduler/mixin_batch_runs.py").read_text(encoding="utf-8")
        assert "2026-10-21.0" not in mbr_src
        fake_run = self.tmp_path / "ISO_20261125T120000_2026-11-18.0_brussels_brussels"
        fake_run.mkdir(parents=True)
        (fake_run / "settings.ini").write_text("[ingest_overture_transit]\noverture_release = active\noverture_source_dataset = brussels\n[global]\nactive_toi = brussels\n", encoding="utf-8")
        assert BatchRunsMixin.extract_run_triplet(fake_run, repo_root) == ("2026-11-18.0", "brussels", "brussels")

        # 7. Makefile dry-run checks (safe booleans & deprecated fetch-overture)
        for make_args, must_have, must_not in (
            (["overture"], ("main.py --dag overture",), ()),
            (["overture-activate", "aliases=0-20", "release=2026-11-18.0", "dataset=brussels", "lean=0"], ("--dag overture",), ("--lean",)),
            (["overture-status"], ("tools/overture_admin.py --overture-status",), ()),
            (["overture-check", "release=2026-11-18.0"], ("--overture-check",), ()),
            (["overture-diff", "release=2026-11-18.0"], ("--overture-diff",), ()),
            (["overture-promote", "release=2026-11-18.0", "force_warn=0", "sync_ini=0"], ("--overture-promote",), ("--force-warn", "--sync-ini")),
            (["overture-promote", "release=2026-11-18.0", "run=OVERTURE_TEST"], ("--overture-promote", '--run \\"OVERTURE_TEST\\"'), ()),
            (["overture-rollback", "sync_ini=0"], ("--overture-rollback",), ("--sync-ini",)),
            (["overture-bootstrap", "dry_run=0"], ("--overture-bootstrap",), ("--dry-run",)),
            (["fetch-overture", "lean=0", "all=0"], ("DEPRECATED", "overture-activate"), ("--lean", "--all")),
        ):
            out = subprocess.run(["make", "-n", *make_args], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
            for token in must_have:
                assert token in out, f"Missing '{token}' in make -n {make_args}: {out}"
            for token in must_not:
                assert token not in out, f"Unexpected '{token}' in make -n {make_args}: {out}"

        # 8. overture_v3 promote (4 derived dirs in capsule, SANS sync_ini), partial-v3 Fail-Fast, check/status/bootstrap & rollback v3->v2
        cap_v3 = self.tmp_path / "runs" / "overture" / f"OVERTURE_20261128T120000_{rel2}_{ds}"
        for sub, m_fn, keys in _DERIVED_SEED:
            sd3 = cap_v3 / "derived" / sub; sd3.mkdir(parents=True, exist_ok=True); arts3: Dict[str, Any] = {}
            for k in keys:
                fp = sd3 / f"{k}.parquet"; pq.write_table(tbl2, fp, compression="ZSTD")
                arts3[k] = {"filename": fp.name, "row_count": 3, "size_bytes": fp.stat().st_size, "sha256": hashlib.sha256(fp.read_bytes()).hexdigest()}
            (sd3 / m_fn).write_text(json.dumps({"manifest_schema": f"overture_{sub}_v1", "artifacts": arts3}), encoding="utf-8")
        morph_keys = ("ov_road_topology_res12", "ov_road_magnets_res12", "ov_building_3d_bosa_res12", "ov_division_lookup", "ov_highway_access_targets", "ov_super_magnet_features", "ov_magnet_bosa_stats_res12", "ov_magnet_nuisances_res12", "ov_road_canopy_res9")
        rout_keys = ("ov_origins_res11", "ov_origin_res12_to_res11_map", "targets_0d_overture_res11", "ov_targets_1d_line_res11", "ov_targets_2d_single_street", "ov_targets_2d_multi_street", "ov_elected_nms_poles_res11", "overture_n3_cell_masses_res9")
        wkb_keys = {"ov_road_topology_res12", "ov_road_magnets_res12", "ov_building_3d_bosa_res12", "ov_targets_2d_single_street", "ov_targets_2d_multi_street"}
        tbl2_wkb = pa.table({"id": ["b1", "b2", "b3"], "geometry": pa.array([b"\x01", b"\x02", b"\x03"], type=pa.binary())}).replace_schema_metadata({b"geo": b'{"primary_column":"geometry"}'})
        morph_dir = cap_v3 / "derived" / "morphology"; morph_dir.mkdir(parents=True, exist_ok=True); m_arts: Dict[str, Any] = {}
        for k in morph_keys:
            fp = morph_dir / f"{k}.parquet"; pq.write_table(tbl2_wkb if k in wkb_keys else tbl2, fp, compression="ZSTD")
            m_arts[k] = {"filename": fp.name, "row_count": 3, "size_bytes": fp.stat().st_size, "sha256": hashlib.sha256(fp.read_bytes()).hexdigest()}
        (morph_dir / "morphology_manifest.json").write_text(json.dumps({"manifest_schema": "overture_morphology_v1", "artifacts": m_arts}), encoding="utf-8")
        with pytest.raises(FileNotFoundError, match=r"\[REG-DL-03\].*\[GLOBAL-ARC-14\]"):
            tool.execute(overture_promote=True, release=rel2, force_warn=True, sync_ini=False, run_id=cap_v3.name)

        rout_dir = cap_v3 / "derived" / "routing"; rout_dir.mkdir(parents=True, exist_ok=True); r_arts: Dict[str, Any] = {}
        for k in rout_keys:
            fp = rout_dir / f"{k}.parquet"; pq.write_table(tbl2_wkb if k in wkb_keys else tbl2, fp, compression="ZSTD")
            r_arts[k] = {"filename": fp.name, "row_count": 3, "size_bytes": fp.stat().st_size, "sha256": hashlib.sha256(fp.read_bytes()).hexdigest()}
        (rout_dir / "routing_manifest.json").write_text(json.dumps({"manifest_schema": "overture_routing_v1", "artifacts": r_arts}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[REG-DL-03\].*\[GLOBAL-ARC-14\]"):
            tool.execute(overture_promote=True, release=rel2, force_warn=True, sync_ini=False, run_id=cap_v3.name)
        p_cat = cap_v3 / "derived" / "profiles" / "poi_brand_catalog_full.parquet"; pq.write_table(tbl2, p_cat, compression="ZSTD")
        pm_p = cap_v3 / "derived" / "profiles" / "profiles_manifest.json"; pm_doc = json.loads(pm_p.read_text(encoding="utf-8"))
        pm_doc["artifacts"]["poi_brand_catalog_full"] = {"filename": p_cat.name, "row_count": 3, "size_bytes": p_cat.stat().st_size, "sha256": hashlib.sha256(p_cat.read_bytes()).hexdigest()}
        pm_p.write_text(json.dumps(pm_doc), encoding="utf-8")
        prom_v3 = tool.execute(overture_promote=True, release=rel2, force_warn=True, sync_ini=False, run_id=cap_v3.name)
        assert prom_v3["schema_version"] == "overture_v3" and prom_v3["ini_synced"] is False
        ov_doc_v3, ds_doc_v3 = json.loads(man_path.read_text(encoding="utf-8")), json.loads(ds2_man.read_text(encoding="utf-8"))
        ds_ent_v3 = ov_doc_v3["datasets"][ds]
        assert ov_doc_v3["schema_version"] == "overture_v3" and ds_ent_v3["schema_version"] == "overture_v3" and len(ds_ent_v3["derived_profiles"]["artifacts"]) == 6
        assert ds_ent_v3["derived_run_id"] == cap_v3.name and ds_ent_v3["derived_dir"] == (cap_v3 / "derived").as_posix()
        assert ds_doc_v3["schema_version"] == "overture_v1" and not any(k.startswith("derived_") for k in ds_doc_v3) and not (ov_root / rel2 / ds / "derived").exists()
        rm_p3 = json.loads((ov_root / rel2 / "release_manifest.json").read_text(encoding="utf-8"))
        assert rm_p3["schema_version"] == "overture_v3" and rm_p3["producer_action"] == "promote" and rm_p3["revision_id"] == prom_v3["revision_id"]
        assert all(sec in ds_ent_v3 for sec in ("derived_divisions", "derived_profiles", "derived_morphology", "derived_routing"))
        assert len(ds_ent_v3["overture_origins_hash"]) == 16 and len(ds_ent_v3["overture_targets_hash"]) == 16
        assert tool.execute(overture_status=True)["schema_version"] == "overture_v3" and tool.execute(overture_check=True, release=rel2, dataset=ds)["status"] == "OK"
        assert tool.execute(overture_bootstrap=True, release=rel2, dry_run=True)["schema_version"] == "overture_v3"
        rb_v2 = tool.execute(overture_rollback=True, rev=rev2)
        rb_doc = json.loads(man_path.read_text(encoding="utf-8"))
        assert rb_v2["rolled_back_to_revision"] == rev2 and rb_doc["schema_version"] == "overture_v2" and rb_doc["datasets"][ds]["derived_run_id"] == cap_v2.name

        # 9. Fail-Fast traceability guard (empty build_id / unknown git_commit) on bootstrap, promote & rollback
        bad_tr = {"build_id": "", "git_commit": "unknown", "lot_id": "manual", "batch_id": "manual"}
        with patch("tools.mixins.overture_admin.mixin_overture_bootstrap.resolve_run_traceability", return_value=bad_tr):
            with pytest.raises(ValueError, match=r"\[REG-DL-03\].*\[GLOBAL-ARC-27\]"):
                tool.execute(overture_bootstrap=True, release=rel1, dry_run=True)
        with patch("tools.mixins.overture_admin.mixin_overture_lifecycle.resolve_run_traceability", return_value=bad_tr):
            with pytest.raises(ValueError, match=r"\[REG-DL-03\].*\[GLOBAL-ARC-27\]"):
                tool.execute(overture_promote=True, release=rel2, force_warn=True, sync_ini=False)
            with pytest.raises(ValueError, match=r"\[REG-DL-03\].*\[GLOBAL-ARC-27\]"):
                tool.execute(overture_rollback=True, rev=rev2)
