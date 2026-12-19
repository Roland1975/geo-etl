# tests/tool/devex_cli/test_GLOBAL_ARC_32_infra_prepare_config_sync.py

import csv
import io
from pathlib import Path
import shutil
import subprocess
from typing import Any, Dict, List
from unittest.mock import patch
import pytest

from tests.base_test import BaseGeoETLTest
from tests.global_arc.config.mixin_config import ConfigSuiteMixin
from tools.mixins.prepare_infra_sources.mixin_infra_config_sync import InfraConfigSyncMixin
from tools.prepare_infra_sources import PrepareInfraSourcesTool, main as prepare_infra_main


class TestGlobalArc32InfraPrepareConfigSync(ConfigSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-32] [REG-GTFS-01] [GLOBAL-ARC-25] [GLOBAL-ARC-27] Validates atomic 4-file INFRA config sync."""

    def test_GLOBAL_ARC_32_infra_prepare_config_sync(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        rel_files = (
            "config/ini/global_crossborder_perimeters.ini",
            "config/ini/global_routing_cube.ini",
            "config/csv/gtfs_sources_cfg.csv",
            "config/csv/gtfs_profiles_cfg.csv",
        )
        sb = self.tmp_path / "sync_sb"
        for rel in rel_files:
            dst = sb / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(repo_root / rel, dst)

        # Append one disabled operator row to verify disabled rows remain untouched
        src_path = sb / "config/csv/gtfs_sources_cfg.csv"
        src_orig_lines = src_path.read_text(encoding="utf-8").splitlines()
        src_comments_before = [ln for ln in src_orig_lines if ln.lstrip().startswith("#")]
        disabled_row = "Legacy_Op,BE,legacy_op,LEGACY_,false,stop_bus,route_bus,NONE,NONE,2025-01-01,NONE,2025-01-01,2025-12-31,INHERIT,legacy_op,NONE,NONE,config/contracts/ingest_overture_transit/07_transit_stop.yaml,tools/build_transit_baseline.py"
        src_path.write_text("\n".join([*src_orig_lines, disabled_row]) + "\n", encoding="utf-8")

        prof_path = sb / "config/csv/gtfs_profiles_cfg.csv"
        prof_comments_before = [ln for ln in prof_path.read_text(encoding="utf-8").splitlines() if ln.lstrip().startswith("#")]

        # Build normalized_gtfs_sources with lowercase keys (including mobiliteit_lu for mixed-case Mobiliteit_LU)
        reader = csv.DictReader(io.StringIO("\n".join(ln for ln in src_orig_lines if not ln.lstrip().startswith("#"))))
        norm_sources: Dict[str, Dict[str, Any]] = {}
        for row in reader:
            if row["enabled"].strip().lower() == "true":
                norm_sources[row["folder_name"].strip().lower()] = {
                    "source_key": row["raw_source_key"].strip(),
                    "valid_from": "2026-12-05",
                    "valid_to": "2027-06-30",
                    "txt_files": 7,
                }
        assert "mobiliteit_lu" in norm_sources and len(norm_sources) >= 13

        cfg: Dict[str, Any] = {
            **self.config,
            "global.gtfs_sources_cfg_csv": "config/csv/gtfs_sources_cfg.csv",
            "global.gtfs_profiles_cfg_csv": "config/csv/gtfs_profiles_cfg.csv",
            "global.active_osm_bundle": "benelux_fr_de__osm",
        }
        payload: Dict[str, Any] = {
            "drop_id": "2026-12-09",
            "elected_reference_date": "2026-12-10",
            "normalized_gtfs_sources": norm_sources,
        }

        # 1. Full atomic 4-config sync on sandbox copy of real configs
        res = InfraConfigSyncMixin.sync_infra_configs_from_manifest(sb, cfg, payload)
        assert res["status"] == "synced" and res["drop_id"] == "2026-12-09" and res["elected_reference_date"] == "2026-12-10"
        assert "Mobiliteit_LU" in res["updated_operators"] and len(res["updated_operators"]) == len(norm_sources)
        assert set(res["updated_profiles"]) == {"benelux_fr_de__gtfs_peak", "benelux_fr_de__gtfs_offpeak"}

        perim_txt = (sb / rel_files[0]).read_text(encoding="utf-8")
        cube_txt = (sb / rel_files[1]).read_text(encoding="utf-8")
        assert 'active_infra_drop = "2026-12-09"' in perim_txt and "; [GLOBAL-ARC-32]" in perim_txt
        assert 'osm_release = "2026-12-09"' in cube_txt and 'gtfs_release = "2026-12-09"' in cube_txt and "; [REG-GTFS-01]" in cube_txt
        for ini_txt in (perim_txt, cube_txt):
            for ln in ini_txt.splitlines():
                if ln.strip() and not ln.lstrip().startswith((";", "#")):
                    assert not self.has_inline_comment(ln), f"Inline INI comment detected: {ln}"

        src_after_lines = src_path.read_text(encoding="utf-8").splitlines()
        assert [ln for ln in src_after_lines if ln.lstrip().startswith("#")] == src_comments_before
        src_after_rows = list(csv.DictReader(io.StringIO("\n".join(ln for ln in src_after_lines if not ln.lstrip().startswith("#")))))
        by_folder = {r["folder_name"]: r for r in src_after_rows}
        assert by_folder["Mobiliteit_LU"]["operator_release_tag"] == "2026-12-09"
        assert by_folder["Mobiliteit_LU"]["valid_from"] == "2026-12-05" and by_folder["Mobiliteit_LU"]["valid_to"] == "2027-06-30"
        assert by_folder["legacy_op"]["operator_release_tag"] == "2025-01-01" and by_folder["legacy_op"]["valid_to"] == "2025-12-31"

        prof_after_lines = prof_path.read_text(encoding="utf-8").splitlines()
        assert [ln for ln in prof_after_lines if ln.lstrip().startswith("#")] == prof_comments_before
        prof_after_rows = list(csv.DictReader(io.StringIO("\n".join(ln for ln in prof_after_lines if not ln.lstrip().startswith("#")))))
        for r in prof_after_rows:
            if r["enabled"] == "true" and r["osm_bundle_id"] == "benelux_fr_de__osm":
                assert r["transit_reference_date"] == "2026-12-10"
            else:
                assert r["transit_reference_date"] != "2026-12-10" or r["profile_id"] in {
                    "be_fr_nord_peak_0800", "be_nl_limburg_peak_0800", "be_de_aachen_peak_0800", "benelux_corridor_peak_0800",
                }
        assert not list((sb / "config/ini").glob("*.tmp.*")) and not list((sb / "config/csv").glob("*.tmp.*"))

        # 2. --no-sync-configs CLI flag & Makefile dry-run (force=0 vs no_sync=1)
        with patch.object(PrepareInfraSourcesTool, "execute", return_value=0) as mock_exec:
            assert prepare_infra_main(["--build", "--drop", "2026-12-09", "--no-sync-configs"]) == 0
            mock_exec.assert_called_once_with(
                build=True, status=False, audit=False, drop="2026-12-09", profile=None, force=False, sync_configs=False,
            )
        mk_def = subprocess.run(["make", "-n", "infra-prepare", "force=0"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "tools/prepare_infra_sources.py --build" in mk_def and "--no-sync-configs" not in mk_def
        mk_nosync = subprocess.run(["make", "-n", "infra-prepare", "no_sync=1"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "tools/prepare_infra_sources.py --build --no-sync-configs" in mk_nosync

        # 3. Hermetic sandbox (0/4 -> skip with allow_missing_config_tree=True, 0/4 -> Fail-Fast direct, 3/4 -> Fail-Fast)
        empty_sb = self.tmp_path / "empty_sb"
        empty_sb.mkdir(parents=True, exist_ok=True)
        skip_res = InfraConfigSyncMixin.sync_infra_configs_from_manifest(empty_sb, cfg, payload, allow_missing_config_tree=True)
        assert skip_res == {"status": "skipped_no_config_tree", "files": []}
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-32\] \[GLOBAL-ARC-27\]"):
            InfraConfigSyncMixin.sync_infra_configs_from_manifest(empty_sb, cfg, payload, allow_missing_config_tree=False)

        partial_sb = self.tmp_path / "partial_sb"
        for rel in rel_files[:3]:
            dst = partial_sb / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(repo_root / rel, dst)
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-32\] \[GLOBAL-ARC-27\]"):
            InfraConfigSyncMixin.sync_infra_configs_from_manifest(partial_sb, cfg, payload, allow_missing_config_tree=True)

        # 4. Fail-Fast [GLOBAL-ARC-32] [REG-GTFS-01]: elected_reference_date outside [valid_from..valid_to] -> 0/4 mutated
        snap_before: List[bytes] = [(sb / rel).read_bytes() for rel in rel_files]
        bad_window_norm = {**norm_sources, "mobiliteit_lu": {**norm_sources["mobiliteit_lu"], "valid_from": "2026-12-01", "valid_to": "2026-12-09"}}
        bad_payload_win = {"drop_id": "2026-12-15", "elected_reference_date": "2026-12-16", "normalized_gtfs_sources": bad_window_norm}
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-32\] \[REG-GTFS-01\]"):
            InfraConfigSyncMixin.sync_infra_configs_from_manifest(sb, cfg, bad_payload_win)
        assert [(sb / rel).read_bytes() for rel in rel_files] == snap_before

        # 5. Fail-Fast [GLOBAL-ARC-32] [REG-GTFS-01]: missing enabled operator or missing active profile -> 0/4 mutated
        missing_op_norm = {k: v for k, v in norm_sources.items() if k != "mobiliteit_lu"}
        bad_payload_op = {"drop_id": "2026-12-15", "elected_reference_date": "2026-12-16", "normalized_gtfs_sources": missing_op_norm}
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-32\] \[REG-GTFS-01\]"):
            InfraConfigSyncMixin.sync_infra_configs_from_manifest(sb, cfg, bad_payload_op)
        assert [(sb / rel).read_bytes() for rel in rel_files] == snap_before

        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-32\] \[REG-GTFS-01\]"):
            InfraConfigSyncMixin.sync_infra_configs_from_manifest(sb, {**cfg, "global.active_osm_bundle": "unknown_bundle"}, payload)
        assert [(sb / rel).read_bytes() for rel in rel_files] == snap_before

        # 6. Fail-Fast KeyError on missing mandatory config[...] keys ([GLOBAL-ARC-25])
        for req_k in ("global.gtfs_sources_cfg_csv", "global.gtfs_profiles_cfg_csv", "global.active_osm_bundle"):
            broken_cfg = {k: v for k, v in cfg.items() if k != req_k}
            with pytest.raises(KeyError, match=req_k.replace(".", r"\.")):
                InfraConfigSyncMixin.sync_infra_configs_from_manifest(sb, broken_cfg, payload)

        # 7. Atomic LF normalization and .tmp.<pid> cleanup on os.replace failure ([GLOBAL-ARC-32] [GLOBAL-ARC-27])
        lf_target = self.tmp_path / "atomic_lf" / "sync_target.ini"
        InfraConfigSyncMixin._write_text_atomic(lf_target, "line1\r\nline2\rline3\n")
        raw_lf = lf_target.read_bytes()
        assert raw_lf == b"line1\nline2\nline3\n" and b"\r" not in raw_lf
        assert list(lf_target.parent.iterdir()) == [lf_target]

        with patch("tools.base_tool.os.replace", side_effect=OSError("simulated atomic replace failure")):
            with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-32\] \[GLOBAL-ARC-27\]"):
                InfraConfigSyncMixin._write_text_atomic(lf_target, "corrupted\r\n")
        assert lf_target.read_bytes() == raw_lf
        assert list(lf_target.parent.iterdir()) == [lf_target]
