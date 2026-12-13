# tests/global_arc/time_capsule/test_GLOBAL_ARC_52_runs_dag_partitioning.py

import ast
import json
from pathlib import Path
import shutil
from typing import Any, Dict
from unittest.mock import patch

import pytest

from core.utils.dag import (
    get_dag_run_dir as pkg_get_dag_run_dir,
    infer_run_dag as pkg_infer_run_dag,
    iter_dag_run_dirs as pkg_iter_dag_run_dirs,
    resolve_run_dir as pkg_resolve_run_dir,
)
from core.utils.dag.dag_dep_resolver import resolve_dependencies
from core.utils.dag.dag_run_paths import get_dag_run_dir, infer_run_dag, iter_dag_run_dirs, resolve_run_dir
from core.utils.dag.lineage_pinning_guard import _load_baseline_lineage_context
from core.utils.logging.cli_dag_audit_lines import format_dag_routing_lines
from core.utils.logging.crescendo_matrix_store import build_default_crescendo_cells, reconcile_crescendo_matrix_from_runs
from core.utils.logging.metrics_registry_sink import record_run_metrics
from executors.base_executor import BaseExecutor
import main as main_mod
from core.utils.utils_dag_routing import (
    get_dag_run_dir as fac_get_dag_run_dir,
    get_stage_dir_name,
    infer_run_dag as fac_infer_run_dag,
    iter_dag_run_dirs as fac_iter_dag_run_dirs,
    resolve_run_dir as fac_resolve_run_dir,
)
from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest
from tools.batch_scheduler import BatchSchedulerTool
from tools.generate_docs import GenerateDocsTool
from tools.inspect_capsule import InspectCapsuleTool
from tools.mixins.export_validate import ValidationRunResolverMixin
from tools.mixins.metrics_forecast.mixin_metrics_matrix import MetricsMatrixMixin
from tools.mixins.toggle_aliases.mixin_lineage_pinning import LineagePinningMixin
from tools.mixins.toggle_aliases.mixin_stage_resolver import StageFallbackResolverMixin


class TestGlobalArc52RunsDagPartitioning(BaseGeoETLTest):
    """[GLOBAL-ARC-52] [GLOBAL-ARC-4] [TOOL-DEVEX-06] [TOOL-DEVEX-08] Dual-read N-DAG run path resolver and CLI tools."""

    def test_GLOBAL_ARC_52_runs_dag_partitioning(self) -> None:
        # 1. Re-export identity across micro-module, package, and facade + AST def budgets
        assert infer_run_dag is pkg_infer_run_dag is fac_infer_run_dag
        assert get_dag_run_dir is pkg_get_dag_run_dir is fac_get_dag_run_dir
        assert iter_dag_run_dirs is pkg_iter_dag_run_dirs is fac_iter_dag_run_dirs
        assert resolve_run_dir is pkg_resolve_run_dir is fac_resolve_run_dir
        fac_ast = ast.parse(Path("core/utils/utils_dag_routing.py").read_text(encoding="utf-8"))
        mod_ast = ast.parse(Path("core/utils/dag/dag_run_paths.py").read_text(encoding="utf-8"))
        assert sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in ast.walk(fac_ast)) == 0
        assert sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in ast.walk(mod_ast)) == 4

        # 2. infer_run_dag: iso, infra, overture, synthetic 4th DAG, paths, non-prefixed, duplicate prefix Fail-Fast
        cfg: Dict[str, Any] = dict(self.config)
        assert infer_run_dag(cfg, "ISO_20261203T010600_2026-10-21.0_brussels_brussels") == "iso"
        assert infer_run_dag(cfg, "INFRA_20261201T000000_2026-11_be_brussels") == "infra"
        assert infer_run_dag(cfg, Path("/data/runs/overture/OVERTURE_20261201T000000_2026-10-21.0")) == "overture"
        assert infer_run_dag(cfg, "data/runs/ISO_20261203T010600_2026-10-21.0_brussels_brussels/") == "iso"
        assert infer_run_dag(cfg, "run_disk") is None
        assert infer_run_dag(cfg, "test_audit_run") is None
        assert infer_run_dag(cfg, "") is None

        cfg_4dag: Dict[str, Any] = {
            **cfg, "dags.registry": [*list(cfg["dags.registry"]), "custom"],
            "dags.custom.prefix": "CUSTOM", "dags.custom.order_key": "custom_dag.execution_order",
            "dags.custom.run_id_fields": ["global.active_toi"], "custom_dag.execution_order": [{"idx": 0, "id": "custom_stage"}],
            "dags.custom.requires_infra_preflight": False, "dags.custom.requires_overture_preflight": False, "dags.custom.requires_footprint_preflight": False, "dags.custom.requires_iso_parent_preflight": False,
        }
        assert infer_run_dag(cfg_4dag, "CUSTOM_20261203T100000_brussels") == "custom"

        cfg_dup: Dict[str, Any] = dict(cfg_4dag)
        cfg_dup["dags.custom.prefix"] = "ISO"
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-52\].*Duplicate DAG prefix"):
            infer_run_dag(cfg_dup, "ISO_20261203T100000_x")

        # 3. get_dag_run_dir: canonical path + Fail-Fast unknown DAG & invalid run_id
        runs_base = self.tmp_path / "sim_root" / "data" / "runs"
        assert get_dag_run_dir(cfg, "iso", "ISO_20261203T100000_a", runs_base_dir=runs_base) == runs_base / "iso" / "ISO_20261203T100000_a"
        assert get_dag_run_dir(cfg_4dag, "custom", "CUSTOM_20261203T100000_a", runs_base_dir=runs_base) == runs_base / "custom" / "CUSTOM_20261203T100000_a"
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-52\]"):
            get_dag_run_dir(cfg, "nonexistent_dag", "ISO_20261203T100000_a", runs_base_dir=runs_base)
        for bad_id in ("", "a/b", "..", "."):
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-52\]"):
                get_dag_run_dir(cfg, "iso", bad_id, runs_base_dir=runs_base)

        # 4. iter_dag_run_dirs & resolve_run_dir on mixed partitioned + legacy flat layout
        sim_root = self.tmp_path / "sim_root"
        iso_part = runs_base / "iso" / "ISO_20261203T120000_2026-10-21.0_brussels_brussels"
        iso_flat = runs_base / "ISO_20261201T080000_2026-10-21.0_brussels_brussels"
        infra_part = runs_base / "infra" / "INFRA_20261202T090000_2026-11_be_brussels"
        ov_flat = runs_base / "OVERTURE_20261130T070000_2026-10-21.0_brussels"
        noise_dir = runs_base / "run_disk"
        for d in (iso_part, iso_flat, infra_part, ov_flat, noise_dir):
            d.mkdir(parents=True, exist_ok=True)

        all_runs = iter_dag_run_dirs(cfg, runs_base_dir=runs_base)
        assert [d.name for d in all_runs] == [iso_part.name, infra_part.name, iso_flat.name, ov_flat.name]
        assert noise_dir not in all_runs
        assert [d.name for d in iter_dag_run_dirs(cfg, runs_base_dir=runs_base, dag_name="iso")] == [iso_part.name, iso_flat.name]
        assert [d.name for d in iter_dag_run_dirs(cfg, runs_base_dir=runs_base, dag_name="infra")] == [infra_part.name]
        assert [d.name for d in iter_dag_run_dirs(cfg, runs_base_dir=runs_base, dag_name="iso", glob_pattern="*20261203*")] == [iso_part.name]

        assert resolve_run_dir(cfg, run_override=iso_part.name, runs_base_dir=runs_base) == iso_part
        assert resolve_run_dir(cfg, run_override=f"data/runs/{iso_part.name}", runs_base_dir=runs_base, root_dir=sim_root) == iso_part
        assert resolve_run_dir(cfg, run_override=iso_flat.name, runs_base_dir=runs_base) == iso_flat
        assert resolve_run_dir(cfg, runs_base_dir=runs_base, dag_name="iso") == iso_part
        assert resolve_run_dir(cfg, runs_base_dir=runs_base, dag_name="overture") == ov_flat
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-08\].*\[GLOBAL-ARC-52\]"):
            resolve_run_dir(cfg, run_override="ISO_99990101T000000_missing", runs_base_dir=runs_base, error_tag="[TOOL-DEVEX-08]")
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-52\]"):
            resolve_run_dir(cfg, run_override=iso_part.name, runs_base_dir=runs_base, dag_name="bad_dag")

        # Fail-Fast dual-layout collision on both resolve_run_dir and iter_dag_run_dirs
        coll_flat = runs_base / iso_part.name
        coll_flat.mkdir(parents=True, exist_ok=True)
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-52\].*collision"):
            resolve_run_dir(cfg, run_override=iso_part.name, runs_base_dir=runs_base)
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-52\].*collision"):
            iter_dag_run_dirs(cfg, runs_base_dir=runs_base, dag_name="iso")
        shutil.rmtree(coll_flat)

        # 5. Dual-read integration across all 7 migrated CLI tools
        # 5a. InspectCapsuleTool
        insp = InspectCapsuleTool(root_dir=sim_root)
        assert insp.resolve_run_dir(iso_part.name, runs_base_dir=runs_base) == iso_part
        assert insp.resolve_run_dir(iso_flat.name, runs_base_dir=runs_base) == iso_flat
        assert insp.resolve_run_dir(None, runs_base_dir=runs_base, dag_name="iso") == iso_part

        # 5b. ValidationRunResolverMixin
        assert ValidationRunResolverMixin.resolve_validation_run_dir(iso_part.name, runs_base_dir=runs_base, config=cfg) == iso_part
        assert ValidationRunResolverMixin.resolve_validation_run_dir(None, runs_base_dir=runs_base, dag_name="infra", config=cfg) == infra_part
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-27\]"):
            ValidationRunResolverMixin.resolve_validation_run_dir("ISO_MISSING_RUN", runs_base_dir=runs_base, config=cfg)

        # 5c. GenerateDocsTool with bare RUN_ID + Fail-Fast on missing bare RUN_ID
        (sim_root / "docs").symlink_to(Path("docs").resolve())
        (sim_root / "README.md").symlink_to(Path("README.md").resolve())
        latest_ver = get_latest_doc_version()
        GenerateDocsTool(root_dir=sim_root).execute(iso_part.name, latest_ver, refresh_yaml=True)
        assert (iso_part / "yaml" / "pipeline.yaml").is_file()
        assert (iso_part / "md" / "README.md").is_file()
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-4\]"):
            GenerateDocsTool(root_dir=sim_root).execute("ISO_99990101T000000_missing", latest_ver, refresh_yaml=False)

        # 5d. StageFallbackResolverMixin on partitioned Parquet
        stg_dir = iso_part / get_stage_dir_name(cfg, "enrich_gtfs_layer_res12")
        stg_dir.mkdir(parents=True, exist_ok=True)
        (stg_dir / "gtfs_magnet_features.parquet").write_bytes(b"PAR1")
        fb_dir = StageFallbackResolverMixin._resolve_stage_fallback(
            "enrich_gtfs_layer_res12", cfg, runs_base, "ISO_*_2026-10-21.0_brussels_brussels", {},
        )
        assert fb_dir == stg_dir

        # 5e. LineagePinningMixin & 5f. MetricsMatrixMixin on partitioned lineage_manifest.json
        mf_payload = {
            "active_toi": "brussels", "overture_dataset": "brussels", "overture_release": "2026-10-21.0",
            "profile": "be_v1", "drop_date": "2026-11", "tiles_hash": "a1b2c3d4e5f6",
            "valhalla_graph_hash": "a1b2c3d4e5f6", "cache_res6_hash": "112233445566",
            "res6_scope": ["861fa4047ffffff"],
        }
        (iso_part / "lineage_manifest.json").write_text(json.dumps(mf_payload), encoding="utf-8")
        meta = LineagePinningMixin._load_baseline_run_metadata(iso_part.name, cfg, runs_base)
        assert meta["source"] == "lineage_manifest" and meta["toi"] == "brussels" and meta["graph_hash"] == "a1b2c3d4e5f6"
        cells = MetricsMatrixMixin.apply_cell_override(build_default_crescendo_cells(), f"P1_A1:DONE:{iso_part.name}", runs_dir=runs_base)
        p1_a1 = next(c for c in cells if c["cell_id"] == "P1_A1")
        assert p1_a1["status"] == "DONE" and p1_a1["tiles_hash"] == "a1b2c3d4e5f6" and p1_a1["res6_tiles_count"] == 1

        # 5g. BatchSchedulerTool.resolve_target_runs (partitioned vs legacy flat relative run_dir)
        sched = BatchSchedulerTool(root_dir=sim_root)
        t_part = sched.resolve_target_runs(iso_part.name)
        t_flat = sched.resolve_target_runs(iso_flat.name)
        assert t_part[0]["run_dir"] == f"data/runs/iso/{iso_part.name}"
        assert t_flat[0]["run_dir"] == f"data/runs/{iso_flat.name}"

        # 6. Core writer (main.py) & 5 core dual-read consumers (deps, routing, pinning, crescendo)
        w_base = self.tmp_path / "writer_runs"
        w_cfg = {**cfg, "global.output_base_dir": w_base.as_posix(), "global.metrics_dir": "data/metrics"}
        for k in list(w_cfg.keys()):
            if k.endswith(".enabled"):
                w_cfg[k] = False
        with patch.object(main_mod, "freeze_run_artifacts"), patch.object(main_mod, "verify_active_footprint_preflight"), patch.object(main_mod, "verify_infra_preflight"), patch.object(main_mod, "verify_overture_preflight"), patch.object(main_mod, "verify_lineage_pinning"), patch.object(main_mod, "execute_dag_stages"), patch.object(main_mod, "export_infra_maps"):
            main_mod.main(dag_name="iso", config=w_cfg)
            main_mod.main(dag_name="infra", config=w_cfg)
        assert len(list((w_base / "iso").glob("ISO_*"))) == 1 and list(w_base.glob("ISO_*")) == []
        assert len(list((w_base / "infra").glob("INFRA_*"))) == 1 and list(w_base.glob("INFRA_*")) == []

        dep_cfg = {**cfg, "global.output_base_dir": runs_base.as_posix(), "build_daas_index_res12.enabled": True, "build_daas_index_res12.load_enrich_gtfs_layer_res12_current_run": False, "build_daas_index_res12.fallback_enrich_gtfs_layer_res12_run_id": iso_part.name}
        assert resolve_dependencies(dep_cfg, iso_part, "build_daas_index_res12")["enrich_gtfs_layer_res12"] == stg_dir
        assert any("[✅ OK]" in ln and stg_dir.as_posix() in ln for ln in format_dag_routing_lines(dep_cfg))
        mig_cfg = {**dep_cfg, "build_daas_index_res12.fallback_enrich_gtfs_layer_res12_run_id": "", "build_daas_index_res12.fallback_enrich_gtfs_layer_res12_dir": (runs_base / iso_part.name / stg_dir.name).as_posix()}
        assert resolve_dependencies(mig_cfg, iso_part, "build_daas_index_res12")["enrich_gtfs_layer_res12"] == stg_dir
        assert any("[✅ OK]" in ln and stg_dir.as_posix() in ln for ln in format_dag_routing_lines(mig_cfg))

        pin_cfg = {**cfg, "global.output_base_dir": runs_base.as_posix()}
        assert _load_baseline_lineage_context(pin_cfg, iso_part.name)["tiles_hash"] == "a1b2c3d4e5f6"
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\] \[REG-VAL-11\]"):
            _load_baseline_lineage_context(pin_cfg, "ISO_99990101T000000_missing")

        m_dir = self.tmp_path / "crescendo_metrics"
        record_run_metrics(iso_part, {**cfg, "global.metrics_dir": m_dir.as_posix()}, status="SUCCESS")
        rec_cells = reconcile_crescendo_matrix_from_runs(m_dir, runs_base, config=cfg)
        assert next(c for c in rec_cells if c["cell_id"] == "P1_A1")["tiles_hash"] == "a1b2c3d4e5f6"
        assert BaseExecutor(cfg, iso_part, "enrich_gtfs_layer_res12", {}).resolve_workspace_root() == sim_root
        assert BaseExecutor(cfg, iso_flat, "enrich_gtfs_layer_res12", {}).resolve_workspace_root() == sim_root
        rel_exec = object.__new__(BaseExecutor)
        rel_exec.run_dir = Path(f"data/runs/iso/{iso_part.name}")
        assert rel_exec.resolve_workspace_root() == Path(".")
