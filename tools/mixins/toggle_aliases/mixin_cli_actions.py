# tools/mixins/toggle_aliases/mixin_cli_actions.py
# VERSION ID: 02

from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from config.settings import CONFIG, get_latest_override_file, load_config
from core.utils.utils_logging_cli import format_dag_routing_lines


class ToggleCliActionsMixin:
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-35] Orthogonal override file generation and console audit mixin."""

    @classmethod
    def generate_override_file(
        cls: Any,
        active_aliases: Set[str],
        execution_order: List[Any],
        ini_dir_name: str = "ini",
        override_dir: Optional[Path] = None,
        toi_override: Optional[str] = None,
        dataset_override: Optional[str] = None,
        release_override: Optional[str] = None,
        runs_base_dir: Optional[Path] = None,
        input_fn: Optional[Callable[[str], str]] = None,
    ) -> Path:
        target_override_dir = override_dir if override_dir is not None else Path("override")
        target_override_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d%H%M%S")
        override_path = target_override_dir / f"ISO_{ts}_override.ini"
        header_block = f"; {override_path.as_posix()}\n; VERSION ID: 01"

        base_config = load_config(ini_dir_name=ini_dir_name, apply_override=False)
        if "dag.execution_order" not in base_config:
            base_config["dag.execution_order"] = execution_order

        resolved_toi = cls._resolve_override_param(
            toi_override, "global.active_toi", base_config, "uccle_churchill"
        )
        toi_k = f"global.toi_{resolved_toi}"
        if toi_override is not None and toi_k not in base_config and toi_k not in CONFIG:
            raise KeyError(f"[GLOBAL-ARC-25] Missing bounding box key '{toi_k}'.")

        resolved_dataset = cls._resolve_override_param(
            dataset_override,
            "ingest_overture_transit.overture_source_dataset",
            base_config,
            resolved_toi,
        )
        resolved_release = cls._resolve_override_param(
            release_override,
            "ingest_overture_transit.overture_release",
            base_config,
            "2026-10-21.0",
        )
        target_runs_dir = (
            runs_base_dir
            if runs_base_dir is not None
            else (
                Path(str(base_config["global.output_base_dir"]))
                if "global.output_base_dir" in base_config
                else Path("data/runs")
            )
        )
        triplet_glob = f"ISO_*_{resolved_release}_{resolved_dataset}_{resolved_toi}"
        chosen_cache: Dict[Tuple[str, ...], Path] = {}
        ingest_header = (
            f"overture_release = {resolved_release}\n"
            f"overture_source_dataset = {resolved_dataset}"
        )
        sections_blocks = cls.build_override_sections(
            normalized_order=cls._normalize_execution_order(execution_order),
            active_aliases=active_aliases,
            base_config=base_config,
            header_block=header_block,
            resolved_toi=resolved_toi,
            ingest_header=ingest_header,
            target_runs_dir=target_runs_dir,
            triplet_glob=triplet_glob,
            chosen_cache=chosen_cache,
            input_fn=input_fn,
        )
        override_path.write_text("\n\n".join(sections_blocks) + "\n", encoding="utf-8")
        return override_path

    @staticmethod
    def print_audit(
        execution_order: List[Any], ini_dir_name: str = "ini", override_dir: Optional[Path] = None
    ) -> None:
        latest_override = get_latest_override_file(override_dir)
        ov_str = latest_override.as_posix() if latest_override else "NONE"
        print(f"\n🔍 Active Override: {ov_str}")
        ov_dir_str = override_dir.as_posix() if override_dir else None
        config = load_config(
            ini_dir_name=ini_dir_name, override_dir_name=ov_dir_str, apply_override=True
        )
        if "dag.execution_order" not in config:
            config["dag.execution_order"] = execution_order
        for line in format_dag_routing_lines(config, colorize=True):
            print(line)