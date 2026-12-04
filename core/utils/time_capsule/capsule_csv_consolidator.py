# core/utils/time_capsule/capsule_csv_consolidator.py

import ast
import csv
import io
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


def _apply_stage_csv_overrides(
    stage_id: str,
    csv_name: str,
    headers: List[str],
    rows: List[List[str]],
    config: Dict[str, Any],
    matched_keys: Optional[Set[str]] = None,
) -> List[str]:
    """[GLOBAL-ARC-25] & [GLOBAL-ARC-35] Applies <stage_id>.override.<row_key> dicts to CSV rows."""
    prefix = f"{stage_id}.override."
    ov_keys = sorted(k for k in config.keys() if k.startswith(prefix))
    if not ov_keys:
        return []

    exact_map = {r[0]: idx for idx, r in enumerate(rows) if r}
    lower_map = {r[0].lower(): idx for idx, r in enumerate(rows) if r}
    applied_logs: List[str] = []

    for ov_key in ov_keys:
        raw_row_key = ov_key[len(prefix):]
        row_idx = (
            exact_map[raw_row_key]
            if raw_row_key in exact_map
            else lower_map.get(raw_row_key.lower())
        )
        if row_idx is None:
            if matched_keys is not None:
                continue
            raise KeyError(
                f"[GLOBAL-ARC-25] Unknown CSV override row key '{raw_row_key}' "
                f"in '{ov_key}' for '{csv_name}'."
            )
        if matched_keys is not None:
            matched_keys.add(ov_key)
        raw_val = config[ov_key]
        ov_dict = ast.literal_eval(raw_val) if isinstance(raw_val, str) else raw_val
        if not isinstance(ov_dict, dict):
            raise TypeError(
                f"[GLOBAL-ARC-25] CSV override '{ov_key}' must be a dict, got {type(ov_dict).__name__}."
            )
        for col_name, new_val in ov_dict.items():
            if col_name not in headers:
                raise KeyError(
                    f"[GLOBAL-ARC-25] Unknown CSV override column '{col_name}' "
                    f"in '{ov_key}' for '{csv_name}' (columns: {headers})."
                )
            col_idx = headers.index(col_name)
            rows[row_idx][col_idx] = (
                ("true" if new_val else "false") if isinstance(new_val, bool) else str(new_val)
            )
        applied_logs.append(f"   * Override applied [{ov_key}] -> {rows[row_idx][0]}: {ov_dict}")
    return applied_logs


def consolidate_run_csv_configs(run_dir: Path, config: Dict[str, Any]) -> List[str]:
    """
    [GLOBAL-ARC-4], [GLOBAL-ARC-25] & [GLOBAL-ARC-35] Consolidates config/csv/*_cfg.csv files
    into run_dir/csv/*_cfg.csv, applies stage overrides, and redirects config pointers.
    """
    cfg_keys = sorted(
        k for k in config.keys() if "." in k and k.endswith("_cfg_csv") and str(config[k]).strip()
    )
    if not cfg_keys:
        return []

    grouped: Dict[str, List[Tuple[str, str, str]]] = {}
    for cfg_key in cfg_keys:
        stage_id = cfg_key.split(".", 1)[0]
        raw_path = str(config[cfg_key]).strip()
        csv_name = Path(raw_path).name
        grouped.setdefault(csv_name, []).append((stage_id, cfg_key, raw_path))

    csv_out_dir = run_dir / "csv"
    csv_out_dir.mkdir(parents=True, exist_ok=True)
    audit_lines: List[str] = []
    stage_matched_ov: Dict[str, Set[str]] = {}
    stage_csvs: Dict[str, List[str]] = {}

    for csv_name, entries in grouped.items():
        repo_csv = Path("config/csv") / csv_name
        first_cand = Path(entries[0][2])
        src_path = (
            first_cand
            if (first_cand.exists() and first_cand.parent != csv_out_dir)
            else repo_csv
        )
        if not src_path.exists() or not src_path.is_file():
            raise FileNotFoundError(
                f"[GLOBAL-ARC-4] Time Capsule Error: Source CSV '{src_path.as_posix()}' not found."
            )

        raw_lines = src_path.read_text(encoding="utf-8").splitlines()
        comment_lines = [ln for ln in raw_lines if ln.lstrip().startswith("#")]
        data_lines = [ln for ln in raw_lines if ln.strip() and not ln.lstrip().startswith("#")]
        if not data_lines:
            raise ValueError(
                f"[GLOBAL-ARC-25] Empty CSV table in '{src_path.as_posix()}'."
            )

        parsed_rows = [list(r) for r in csv.reader(data_lines) if r]
        headers, rows = parsed_rows[0], parsed_rows[1:]
        override_logs: List[str] = []
        seen_stages: set[str] = set()
        for stage_id, _, _ in entries:
            if stage_id not in seen_stages:
                seen_stages.add(stage_id)
                stage_csvs.setdefault(stage_id, []).append(csv_name)
                matched_set = stage_matched_ov.setdefault(stage_id, set())
                override_logs.extend(
                    _apply_stage_csv_overrides(stage_id, csv_name, headers, rows, config, matched_keys=matched_set)
                )

        buf = io.StringIO()
        if comment_lines:
            buf.write("\n".join(comment_lines) + "\n")
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(headers)
        writer.writerows(rows)

        dst_path = csv_out_dir / csv_name
        dst_path.write_text(buf.getvalue(), encoding="utf-8")
        if not dst_path.exists() or dst_path.stat().st_size == 0:
            raise FileNotFoundError(
                f"[GLOBAL-ARC-4] Time Capsule Error: Consolidated CSV '{dst_path.as_posix()}' missing."
            )

        for _, cfg_key, _ in entries:
            config[cfg_key] = dst_path.as_posix()
            audit_lines.append(f"   -> {cfg_key}: {dst_path.as_posix()} ({len(rows)} rows)")
        audit_lines.extend(override_logs)

    for stage_id, csv_list in stage_csvs.items():
        prefix = f"{stage_id}.override."
        matched_set = stage_matched_ov[stage_id]
        for ov_key in sorted(k for k in config.keys() if k.startswith(prefix)):
            if ov_key not in matched_set:
                raw_row_key = ov_key[len(prefix):]
                raise KeyError(
                    f"[GLOBAL-ARC-25] Unknown CSV override row key '{raw_row_key}' "
                    f"in '{ov_key}' for {csv_list}."
                )

    return audit_lines
