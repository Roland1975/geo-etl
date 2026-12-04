# tests/reg/valhalla/test_REG_VAL_11_h3_res6_migration_and_rollback.py

import json
from pathlib import Path
import subprocess
from typing import Any, Dict, List
import h3.api.basic_int as h3_int
import pyarrow.parquet as pq
import pytest

from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_valhalla_h3_partitions import build_h3_res6_tile_origins, list_h3_res6_partitions
from tests.base_test import BaseValhallaTest
from tools.migrate_infra_layout import MigrateInfraLayoutTool


class TestRegVal11H3Res6MigrationAndRollback(BaseValhallaTest):
    """[REG-VAL-11] & [GLOBAL-ARC-50] Validates reversible monolithic -> h3_res6_v1 migration, complete/partial tiles, idempotence & rollback."""

    def test_REG_VAL_11_h3_res6_migration_and_rollback(self) -> None:
        sb = self.tmp_path / "sb_h3r6"
        pbf = sb / "data/in/osm/2026-09-09/belgium.osm.pbf"
        pbf.parent.mkdir(parents=True, exist_ok=True)
        pbf.write_bytes(b"OSM_PBF_H3R6_" * 512)
        cfg: Dict[str, Any] = dict(self.config)
        cfg["global.valhalla_osm_pbf_path"] = pbf.as_posix()
        cfg["global.valhalla_tiles_base_dir"] = (sb / "data/infra/valhalla_tiles").as_posix()
        cfg["global.valhalla_cache_dir"] = (sb / "data/infra/valhalla_cache").as_posix()
        cfg["global.infra_manifest_path"] = (sb / "data/infra/manifests/infra_manifest.json").as_posix()
        cfg["global.active_gtfs_profile"] = "benelux_fr_de__gtfs_peak"
        tool = MigrateInfraLayoutTool(root_dir=sb, config=cfg)
        tiles_hash, fp_man = tool._compute_resolved_fingerprint()
        bh = str(fp_man["gtfs_bundle_hash"])
        vc_dir = sb / "data/infra/valhalla_cache" / tiles_hash
        p_peak, p_off = vc_dir / "profiles/benelux_fr_de__gtfs_peak", vc_dir / "profiles/benelux_fr_de__gtfs_offpeak"
        for d in (p_peak, p_off, sb / "data/infra/manifests/profiles", sb / "data/infra/manifests/revisions"):
            d.mkdir(parents=True, exist_ok=True)

        tile_a_int = int(h3_int.latlng_to_cell(50.8503, 4.3517, 6))
        tile_b_int = int(sorted(h3_int.grid_ring(tile_a_int, 1))[0])
        tile_a_hex, tile_b_hex = f"{tile_a_int:x}", f"{tile_b_int:x}"
        orig_a, orig_b = build_h3_res6_tile_origins(tile_a_hex), build_h3_res6_tile_origins(tile_b_hex)
        r11_a, r11_b = int(h3_int.cell_to_center_child(orig_a[9][0][0], 11)), int(h3_int.cell_to_center_child(orig_b[9][0][0], 11))
        r9_a, r9_b = int(orig_a[9][0][0]), int(orig_b[9][0][0])

        e_pq = self.given_parquet("m_e11", ParquetContractValidator.get_valhalla_edges_res11_cache_contract(), [
            {"origin_res11": f"{r11_a}::BIGINT", "target_res11": f"{r11_b}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "120::SMALLINT", "network_dist_m": "800::INTEGER"},
            {"origin_res11": f"{r11_b}::BIGINT", "target_res11": f"{r11_a}::BIGINT", "mode": "'auto'", "travel_time_sec": "60::SMALLINT", "network_dist_m": "900::INTEGER"},
        ], filename="edges_res11_cache.parquet")
        m_pq = self.given_parquet("m_m9", ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract(), [
            {"parent_res9": f"{r9_a}::BIGINT", "target_res11": f"{r11_b}::BIGINT", "mode": "'auto'", "travel_time_sec": "180::SMALLINT", "network_dist_m": "2500::INTEGER"},
            {"parent_res9": f"{r9_b}::BIGINT", "target_res11": f"{r11_a}::BIGINT", "mode": "'auto'", "travel_time_sec": "190::SMALLINT", "network_dist_m": "2600::INTEGER"},
        ], filename="macro_edges_res9_cache.parquet")
        pr_pq = self.given_parquet("m_pr9", ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract(), [
            {"parent_res9": f"{r9_a}::BIGINT", "hub_res11": f"{r11_b}::BIGINT", "tt_transit_hub_s": "300::SMALLINT", "tt_auto_hub_s": "240::SMALLINT", "tc_vs_car_ratio": "1.25::DOUBLE", "d_auto_m": "3000::INTEGER"},
        ], filename="transit_probes_res9_cache.parquet")
        iso_rows: List[Dict[str, str]] = [
            {"origin_h3": f"{c}::BIGINT", "origin_res": "8::SMALLINT", "target_res9": f"{r9_a}::BIGINT", "mode": "'auto'", "min_contour_min": "5::SMALLINT"} for c, _, _ in orig_a[8]
        ] + [
            {"origin_h3": f"{c}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{c}::BIGINT", "mode": "'pedestrian'", "min_contour_min": "5::SMALLINT"} for c, _, _ in orig_a[9]
        ] + [
            {"origin_h3": f"{orig_b[8][0][0]}::BIGINT", "origin_res": "8::SMALLINT", "target_res9": f"{r9_b}::BIGINT", "mode": "'auto'", "min_contour_min": "5::SMALLINT"},
            {"origin_h3": f"{r9_b}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{r9_b}::BIGINT", "mode": "'pedestrian'", "min_contour_min": "5::SMALLINT"},
        ]
        iso_pq = self.given_parquet("m_iso9", ParquetContractValidator.get_valhalla_isochrones_res9_contract(), iso_rows, filename="valhalla_isochrones_res9.parquet")

        (vc_dir / "edges_res11_cache.parquet").write_bytes(e_pq.read_bytes())
        (vc_dir / "macro_edges_res9_cache.parquet").write_bytes(m_pq.read_bytes())
        (p_peak / "transit_probes_res9_cache.parquet").write_bytes(pr_pq.read_bytes())
        (p_peak / "valhalla_isochrones_res9.parquet").write_bytes(iso_pq.read_bytes())
        (p_off / "valhalla_isochrones_res9.parquet").write_bytes(iso_pq.read_bytes())

        (vc_dir / "cache_manifest.json").write_text(json.dumps({"schema_version": "infra_v3", "tiles_hash": tiles_hash, "gtfs_bundle_hash": bh, "tables": {"edges_res11_cache": {"rows": 2}, "macro_edges_res9_cache": {"rows": 2}}, "profiles": {"benelux_fr_de__gtfs_peak": {}, "benelux_fr_de__gtfs_offpeak": {}}}), encoding="utf-8")
        iso_meta = {"file": "valhalla_isochrones_res9.parquet", "toi": "brussels", "total_rows": len(iso_rows), "transit_vs_pedestrian_ratio": 14.19, "modes": {"auto": {"rows": 50}}}
        (p_peak / "profile_cache_manifest.json").write_text(json.dumps({"schema_version": "infra_v3", "profile_id": "benelux_fr_de__gtfs_peak", "tiles_hash": tiles_hash, "gtfs_bundle_hash": bh, "tables": {"transit_probes_res9_cache": {"rows": 1}, "valhalla_isochrones_res9": iso_meta}}), encoding="utf-8")
        (p_off / "profile_cache_manifest.json").write_text(json.dumps({"schema_version": "infra_v3", "profile_id": "benelux_fr_de__gtfs_offpeak", "tiles_hash": tiles_hash, "gtfs_bundle_hash": bh, "tables": {"valhalla_isochrones_res9": iso_meta}}), encoding="utf-8")
        im_base = {"schema_version": "infra_v3", "revision_id": "REV_BASE", "active_gtfs_profile": "benelux_fr_de__gtfs_peak", "tiles_hash": tiles_hash, "gtfs_bundle_hash": bh, "isochrones_coverage_tois": ["brussels"]}
        (sb / "data/infra/manifests/infra_manifest.json").write_text(json.dumps(im_base), encoding="utf-8")
        for pid in ("benelux_fr_de__gtfs_peak", "benelux_fr_de__gtfs_offpeak"):
            (sb / f"data/infra/manifests/profiles/{pid}.json").write_text(json.dumps({**im_base, "active_gtfs_profile": pid}), encoding="utf-8")

        dry = tool.execute(to_h3_res6=True, dry_run=True)
        assert dry["mode"] == "dry_run_h3_res6" and len(dry["operations"]) == 5
        assert not (vc_dir / ".monolithic_backup").exists()
        assert not list((sb / "data/infra/manifests/revisions").glob("REV_MIGRATION_H3_RES6_*.json"))

        res = tool.execute(to_h3_res6=True)
        assert res["mode"] == "migrate_h3_res6" and res["already_migrated"] is False
        assert (vc_dir / ".monolithic_backup/edges_res11_cache.parquet").is_file()
        assert not (vc_dir / "edges_res11_cache.parquet").exists() and not (p_peak / "valhalla_isochrones_res9.parquet").exists()

        contracts = [
            (vc_dir / "edges_res11_cache", ParquetContractValidator.get_valhalla_edges_res11_cache_contract(), 2, "[REG-VAL-11]"),
            (vc_dir / "macro_edges_res9_cache", ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract(), 2, "[REG-VAL-11]"),
            (p_peak / "transit_probes_res9_cache", ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract(), 1, "[REG-VAL-11]"),
            (p_peak / "valhalla_isochrones_res9", ParquetContractValidator.get_valhalla_isochrones_res9_contract(), len(iso_rows), "[REG-VAL-12]"),
            (p_off / "valhalla_isochrones_res9", ParquetContractValidator.get_valhalla_isochrones_res9_contract(), len(iso_rows), "[REG-VAL-12]"),
        ]
        for tdir, contract, exp_rows, tag in contracts:
            parts = list_h3_res6_partitions(tdir)
            assert parts and sum(int(pq.read_metadata(p.as_posix()).num_rows) for p in parts.values()) == exp_rows
            for p in parts.values():
                ParquetContractValidator.validate_file(self.db, p, contract, require_misc=False, rule_tag=tag)

        cm_after = json.loads((vc_dir / "cache_manifest.json").read_text(encoding="utf-8"))
        pm_peak = json.loads((p_peak / "profile_cache_manifest.json").read_text(encoding="utf-8"))
        pm_off = json.loads((p_off / "profile_cache_manifest.json").read_text(encoding="utf-8"))
        im_after = json.loads((sb / "data/infra/manifests/infra_manifest.json").read_text(encoding="utf-8"))
        assert cm_after["cache_layout"] == pm_peak["cache_layout"] == pm_off["cache_layout"] == im_after["cache_layout"] == "h3_res6_v1"
        assert "file" not in pm_peak["tables"]["valhalla_isochrones_res9"] and pm_peak["tables"]["valhalla_isochrones_res9"]["transit_vs_pedestrian_ratio"] == 14.19
        tiles_m = pm_peak["tables"]["valhalla_isochrones_res9"]["tiles"]
        assert tiles_m[tile_a_hex]["status"] == "complete" and "covered_tois" not in tiles_m[tile_a_hex]
        assert tiles_m[tile_b_hex]["status"] == "partial" and tiles_m[tile_b_hex]["covered_tois"] == ["brussels"]
        assert im_after["isochrones_covered_h3_res6_count"] == 2 and im_after["isochrones_complete_h3_res6_count"] == 1
        assert list((sb / "data/infra/manifests/revisions").glob("REV_MIGRATION_H3_RES6_*.json"))
        for pid in ("benelux_fr_de__gtfs_peak", "benelux_fr_de__gtfs_offpeak"):
            sdoc = json.loads((sb / f"data/infra/manifests/profiles/{pid}.json").read_text(encoding="utf-8"))
            assert sdoc["cache_layout"] == "h3_res6_v1" and sdoc["isochrones_complete_h3_res6_count"] == 1

        idem = tool.execute(to_h3_res6=True)
        assert idem["already_migrated"] is True and (vc_dir / ".monolithic_backup/edges_res11_cache.parquet").is_file()

        rb = tool.execute(to_h3_res6=True, rollback=True)
        assert rb["mode"] == "rollback_h3_res6" and not (vc_dir / ".monolithic_backup").exists()
        assert (vc_dir / "edges_res11_cache.parquet").is_file() and (p_peak / "valhalla_isochrones_res9.parquet").is_file()
        assert not (vc_dir / "edges_res11_cache").exists() and not (p_off / "valhalla_isochrones_res9").exists()
        assert not list((sb / "data/infra/manifests/revisions").glob("REV_MIGRATION_H3_RES6_*.json"))
        assert json.loads((sb / "data/infra/manifests/infra_manifest.json").read_text(encoding="utf-8"))["revision_id"] == "REV_BASE"
        with pytest.raises(FileNotFoundError, match=r"\[REG-VAL-11\]"):
            tool.execute(to_h3_res6=True, rollback=True)

        mk_on = subprocess.run(["make", "-n", "infra-migrate", "to_h3_res6=1", "dry_run=1"], cwd=Path("/app"), capture_output=True, text=True, check=True)
        mk_off = subprocess.run(["make", "-n", "infra-migrate", "to_h3_res6=0"], cwd=Path("/app"), capture_output=True, text=True, check=True)
        assert "--to-h3-res6" in mk_on.stdout and "--dry-run" in mk_on.stdout and "--to-h3-res6" not in mk_off.stdout

        # 2. O(1) os.replace() h3_res6_v1 -> h3_res6_v2 migration, inode parity, idempotence & rollback
        tool.execute(to_h3_res6=True)
        dry_v2 = tool.execute(to_h3_res6_v2=True, dry_run=True)
        assert dry_v2["mode"] == "dry_run_h3_res6_v2" and dry_v2["file_renames_count"] > 0 and dry_v2["profile_renames_count"] == 2
        assert vc_dir.is_dir() and not Path(dry_v2["v2_dir"]).exists()
        pre_inodes: Dict[str, int] = {}
        for rel_d, kind, h8 in (
            ("edges_res11_cache", "edges_res11", tiles_hash[:8]),
            ("macro_edges_res9_cache", "macro_edges_res9", tiles_hash[:8]),
            ("profiles/benelux_fr_de__gtfs_peak/transit_probes_res9_cache", "transit_probes_res9", bh[:8]),
            ("profiles/benelux_fr_de__gtfs_peak/valhalla_isochrones_res9", "isochrones_res9", bh[:8]),
            ("profiles/benelux_fr_de__gtfs_offpeak/valhalla_isochrones_res9", "isochrones_res9", bh[:8]),
        ):
            for t_hex, p_v1 in list_h3_res6_partitions(vc_dir / rel_d).items():
                v2_rel = rel_d.replace("benelux_fr_de__gtfs_peak", f"benelux_fr_de__gtfs_peak__{bh}").replace("benelux_fr_de__gtfs_offpeak", f"benelux_fr_de__gtfs_offpeak__{bh}")
                pre_inodes[f"{v2_rel}/{t_hex}__{kind}__{h8}.parquet"] = p_v1.stat().st_ino
        res_v2 = tool.execute(to_h3_res6_v2=True)
        v2_dir = Path(res_v2["v2_dir"])
        assert res_v2["mode"] == "migrate_h3_res6_v2" and res_v2["already_migrated"] is False
        assert not vc_dir.exists() and v2_dir.is_dir() and v2_dir.name == f"{res_v2['osm_bundle_id']}__{tiles_hash}"
        assert (v2_dir / "migration_h3_res6_v2_rollback.json").is_file()
        for rel_v2, expected_ino in pre_inodes.items():
            p_v2 = v2_dir / rel_v2
            assert p_v2.is_file() and p_v2.stat().st_ino == expected_ino
        cm_v2 = json.loads((v2_dir / "cache_manifest.json").read_text(encoding="utf-8"))
        pm_pk_v2 = json.loads((v2_dir / f"profiles/benelux_fr_de__gtfs_peak__{bh}/profile_cache_manifest.json").read_text(encoding="utf-8"))
        pm_of_v2 = json.loads((v2_dir / f"profiles/benelux_fr_de__gtfs_offpeak__{bh}/profile_cache_manifest.json").read_text(encoding="utf-8"))
        im_v2 = json.loads((sb / "data/infra/manifests/infra_manifest.json").read_text(encoding="utf-8"))
        assert cm_v2["cache_layout"] == pm_pk_v2["cache_layout"] == pm_of_v2["cache_layout"] == im_v2["cache_layout"] == "h3_res6_v2"
        assert im_v2["active_artifacts"]["valhalla_cache"].endswith(v2_dir.name)
        assert im_v2["active_artifacts"]["valhalla_profile_cache"].endswith(f"profiles/benelux_fr_de__gtfs_peak__{bh}")
        assert list((sb / "data/infra/manifests/revisions").glob("REV_MIGRATION_H3_RES6_V2_*.json"))
        for pid in ("benelux_fr_de__gtfs_peak", "benelux_fr_de__gtfs_offpeak"):
            sdoc_v2 = json.loads((sb / f"data/infra/manifests/profiles/{pid}.json").read_text(encoding="utf-8"))
            assert sdoc_v2["cache_layout"] == "h3_res6_v2" and sdoc_v2["active_artifacts"]["valhalla_profile_cache"].endswith(f"profiles/{pid}__{bh}")
        idem_v2 = tool.execute(to_h3_res6_v2=True)
        assert idem_v2["already_migrated"] is True and (v2_dir / "migration_h3_res6_v2_rollback.json").is_file()
        rb_v2 = tool.execute(to_h3_res6_v2=True, rollback=True)
        assert rb_v2["mode"] == "rollback_h3_res6_v2" and vc_dir.is_dir() and not v2_dir.exists()
        assert not (vc_dir / "migration_h3_res6_v2_rollback.json").exists()
        assert not list((sb / "data/infra/manifests/revisions").glob("REV_MIGRATION_H3_RES6_V2_*.json"))
        assert json.loads((vc_dir / "cache_manifest.json").read_text(encoding="utf-8"))["cache_layout"] == "h3_res6_v1"
        assert json.loads((sb / "data/infra/manifests/infra_manifest.json").read_text(encoding="utf-8"))["cache_layout"] == "h3_res6_v1"
        for rel_d in ("edges_res11_cache", "macro_edges_res9_cache", "profiles/benelux_fr_de__gtfs_peak/transit_probes_res9_cache", "profiles/benelux_fr_de__gtfs_peak/valhalla_isochrones_res9", "profiles/benelux_fr_de__gtfs_offpeak/valhalla_isochrones_res9"):
            for p_restored in list_h3_res6_partitions(vc_dir / rel_d).values():
                assert p_restored.name.startswith("h3_res6=") and p_restored.stat().st_ino in set(pre_inodes.values())
        with pytest.raises(FileNotFoundError, match=r"\[REG-VAL-11\]"):
            tool.execute(to_h3_res6_v2=True, rollback=True)
        mk_v2_on = subprocess.run(["make", "-n", "infra-migrate", "to_h3_res6_v2=1", "dry_run=1"], cwd=Path("/app"), capture_output=True, text=True, check=True)
        mk_v2_off = subprocess.run(["make", "-n", "infra-migrate", "to_h3_res6_v2=0"], cwd=Path("/app"), capture_output=True, text=True, check=True)
        assert "--to-h3-res6-v2" in mk_v2_on.stdout and "--dry-run" in mk_v2_on.stdout and "--to-h3-res6-v2" not in mk_v2_off.stdout
