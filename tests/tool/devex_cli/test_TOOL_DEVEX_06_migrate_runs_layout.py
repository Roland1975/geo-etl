# tests/tool/devex_cli/test_TOOL_DEVEX_06_migrate_runs_layout.py

import contextlib
import io
import json

import pytest

from tests.base_test import BaseGeoETLTest
from tools.base_tool import BaseCLITool
from tools.migrate_runs_layout import MigrateRunsLayoutTool, main as migrate_runs_main


class TestToolDevex06MigrateRunsLayout(BaseGeoETLTest):
    """[TOOL-DEVEX-06] & [GLOBAL-ARC-52] Validates idempotent N-DAG runs layout migration, stray purge & Fail-Fast collision guards."""

    def test_TOOL_DEVEX_06_migrate_runs_layout(self) -> None:
        assert issubclass(MigrateRunsLayoutTool, BaseCLITool)

        # 1. Build isolated runs directory with 4 DAGs (including synthetic 4th DAG 'custom'),
        #    already-partitioned ISO capsule, stray 'run_*' directories, unknown dir and '.gitkeep'.
        sim_runs = self.tmp_path / "data" / "runs"
        sim_runs.mkdir(parents=True, exist_ok=True)
        cfg_n_dag = dict(self.config)
        cfg_n_dag["global.output_base_dir"] = sim_runs.as_posix()
        cfg_n_dag["dags.registry"] = ["iso", "infra", "overture", "custom"]
        cfg_n_dag["dags.custom.prefix"] = "CUSTOM"
        cfg_n_dag["dags.custom.order_key"] = "custom_dag.execution_order"
        cfg_n_dag["dags.custom.run_id_fields"] = ["timestamp"]
        cfg_n_dag["dags.custom.requires_infra_preflight"] = False
        cfg_n_dag["dags.custom.requires_overture_preflight"] = False
        cfg_n_dag["dags.custom.requires_footprint_preflight"] = cfg_n_dag["dags.custom.requires_iso_parent_preflight"] = False
        cfg_n_dag["custom_dag.execution_order"] = []

        flat_runs = {
            "ISO_20261201T000001_2026-10-21.0_brussels_brussels": ("iso", "iso_1"),
            "ISO_20261201T000002_2026-10-21.0_brussels_brussels": ("iso", "iso_2"),
            "INFRA_20261201T000003_2026-11-26_benelux_fr_de__gtfs_peak": ("infra", "infra_1"),
            "OVERTURE_20261201T000004_2026-10-21.0_brussels": ("overture", "ov_1"),
            "CUSTOM_20261201T000005_synth": ("custom", "custom_1"),
        }
        for run_id, (_dag, marker) in flat_runs.items():
            r_dir = sim_runs / run_id
            r_dir.mkdir(parents=True, exist_ok=True)
            (r_dir / "sentinel.txt").write_text(marker, encoding="utf-8")

        existing_iso = sim_runs / "iso" / "ISO_EXISTING"
        existing_iso.mkdir(parents=True, exist_ok=True)
        (existing_iso / "sentinel.txt").write_text("existing_iso", encoding="utf-8")

        for stray_name in ("run_disk", "run_mem"):
            s_dir = sim_runs / stray_name
            s_dir.mkdir(parents=True, exist_ok=True)
            (s_dir / "tmp.log").write_text(stray_name, encoding="utf-8")

        manual_dir = sim_runs / "manual_notes"
        manual_dir.mkdir(parents=True, exist_ok=True)
        (manual_dir / "note.txt").write_text("keep_me", encoding="utf-8")
        gitkeep = sim_runs / ".gitkeep"
        gitkeep.write_text("", encoding="utf-8")

        # 2. CLI --dry-run --json invocation (standard 3-DAG config, no disk mutation)
        cli_buf = io.StringIO()
        with contextlib.redirect_stdout(cli_buf):
            rc = migrate_runs_main(["--runs-dir", sim_runs.as_posix(), "--dry-run", "--json"])
        assert rc == 0
        cli_payload = json.loads(cli_buf.getvalue())
        assert cli_payload["mode"] == "dry_run"
        assert cli_payload["moved"] == []
        assert cli_payload["purged_strays"] == []
        assert len(cli_payload["planned_moves"]) == 4
        assert cli_payload["already_partitioned"]["iso"] == 1

        # 3. N-DAG dry-run (with and without clean_strays) leaves disk strictly untouched
        tool = MigrateRunsLayoutTool(root_dir=self.tmp_path, config=cfg_n_dag)
        for clean_flag in (False, True):
            dry_res = tool.execute(runs_base_dir=sim_runs, dry_run=True, clean_strays=clean_flag)
            assert dry_res["mode"] == "dry_run"
            assert dry_res["moved"] == []
            assert dry_res["purged_strays"] == []
            assert len(dry_res["planned_moves"]) == 5
            assert dry_res["counts_by_dag"] == {"iso": 2, "infra": 1, "overture": 1, "custom": 1}
            assert dry_res["already_partitioned"] == {"iso": 1, "infra": 0, "overture": 0, "custom": 0}
            assert len(dry_res["strays"]) == 2
            assert len(dry_res["ignored"]) == 2
            for run_id in flat_runs:
                assert (sim_runs / run_id / "sentinel.txt").is_file()
            assert (sim_runs / "run_disk").is_dir() and (sim_runs / "run_mem").is_dir()

        # 4. Live migration without stray purge moves all 4 DAGs losslessly & keeps strays/ignored intact
        apply_res = tool.execute(runs_base_dir=sim_runs, dry_run=False, clean_strays=False)
        assert apply_res["mode"] == "apply"
        assert len(apply_res["moved"]) == 5
        assert apply_res["purged_strays"] == []
        for run_id, (dag, marker) in flat_runs.items():
            assert not (sim_runs / run_id).exists()
            dst_sentinel = sim_runs / dag / run_id / "sentinel.txt"
            assert dst_sentinel.is_file() and dst_sentinel.read_text(encoding="utf-8") == marker
        assert (existing_iso / "sentinel.txt").read_text(encoding="utf-8") == "existing_iso"
        assert (sim_runs / "run_disk").is_dir() and (sim_runs / "run_mem").is_dir()
        assert (manual_dir / "note.txt").read_text(encoding="utf-8") == "keep_me"
        assert gitkeep.is_file()

        # 5. Controlled stray purge + full idempotence on second run
        purge_res = tool.execute(runs_base_dir=sim_runs, dry_run=False, clean_strays=True)
        assert purge_res["moved"] == []
        assert purge_res["planned_moves"] == []
        assert len(purge_res["purged_strays"]) == 2
        assert not (sim_runs / "run_disk").exists() and not (sim_runs / "run_mem").exists()
        assert (manual_dir / "note.txt").is_file() and gitkeep.is_file()

        idem_res = tool.execute(runs_base_dir=sim_runs, dry_run=False, clean_strays=True)
        assert idem_res["planned_moves"] == []
        assert idem_res["moved"] == []
        assert idem_res["strays"] == []
        assert idem_res["purged_strays"] == []
        assert idem_res["already_partitioned"] == {"iso": 3, "infra": 1, "overture": 1, "custom": 1}

        # 6. Fail-Fast collision guard (non-empty target AND empty target) prevents any partial move
        flat_col = sim_runs / "ISO_COLLISION"
        part_col = sim_runs / "iso" / "ISO_COLLISION"
        flat_col.mkdir(parents=True, exist_ok=True)
        part_col.mkdir(parents=True, exist_ok=True)
        (flat_col / "sentinel.txt").write_text("flat_version", encoding="utf-8")
        (part_col / "sentinel.txt").write_text("partitioned_version", encoding="utf-8")

        peer_infra = sim_runs / "INFRA_PEER"
        peer_infra.mkdir(parents=True, exist_ok=True)
        (peer_infra / "sentinel.txt").write_text("peer_ok", encoding="utf-8")

        for dry_flag in (True, False):
            with pytest.raises(FileExistsError, match=r"\[TOOL-DEVEX-06\]"):
                tool.execute(runs_base_dir=sim_runs, dry_run=dry_flag, clean_strays=False)
            assert (part_col / "sentinel.txt").read_text(encoding="utf-8") == "partitioned_version"
            assert (flat_col / "sentinel.txt").read_text(encoding="utf-8") == "flat_version"
            assert (peer_infra / "sentinel.txt").is_file()
            assert not (sim_runs / "infra" / "INFRA_PEER").exists()

        # POSIX empty-directory target collision guard (os.replace would silently overwrite empty dir)
        empty_sim = self.tmp_path / "data" / "runs_empty_col"
        (empty_sim / "ISO_EMPTY_COLLISION").mkdir(parents=True, exist_ok=True)
        (empty_sim / "ISO_EMPTY_COLLISION" / "sentinel.txt").write_text("flat_non_empty", encoding="utf-8")
        (empty_sim / "iso" / "ISO_EMPTY_COLLISION").mkdir(parents=True, exist_ok=True)
        with pytest.raises(FileExistsError, match=r"\[TOOL-DEVEX-06\]"):
            tool.execute(runs_base_dir=empty_sim, dry_run=False, clean_strays=False)
        assert (empty_sim / "ISO_EMPTY_COLLISION" / "sentinel.txt").is_file()
        assert list((empty_sim / "iso" / "ISO_EMPTY_COLLISION").iterdir()) == []
