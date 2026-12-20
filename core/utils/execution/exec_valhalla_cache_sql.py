# core/utils/execution/exec_valhalla_cache_sql.py

from typing import Any, Dict, List, Optional, Tuple

from core.udfs.udfs_matrix import _h3_int_to_parent


def coalesce_valhalla_r7_tasks(
    block_mode_items: List[Tuple[int, str, List[Any], List[Tuple[int, float, float]]]],
    src_step: int, tgt_step: int, parent_res: int, max_eff_src_step: Optional[int] = None,
) -> List[Tuple[str, List[Any], List[Tuple[int, float, float]]]]:
    """[REG-VAL-09] & [REG-VAL-11] Coalesces sibling block_res8 matrix items by parent H3 resolution."""
    if max_eff_src_step is not None and int(max_eff_src_step) < 1:
        raise ValueError(f"[REG-VAL-09] [GLOBAL-ARC-25] max_eff_src_step must be >= 1, got {max_eff_src_step}.")
    p_res = int(parent_res)
    by_r7_mode: Dict[Tuple[int, str], List[Tuple[List[Any], List[Tuple[int, float, float]]]]] = {}
    for blk, mode, s_list, t_list in block_mode_items:
        if not s_list or not t_list:
            continue
        r7 = _h3_int_to_parent(int(blk), p_res) if int(blk) > 0 else int(blk)
        by_r7_mode.setdefault((r7, mode), []).append((s_list, t_list))

    tasks_spec: List[Tuple[str, List[Any], List[Tuple[int, float, float]]]] = []
    max_pairs, eff_cap = max(1, src_step * tgt_step), max(1, src_step, int(max_eff_src_step) if max_eff_src_step is not None else src_step * 2)
    for (_, mode), blk_items in by_r7_mode.items():
        cur_srcs: List[Any] = []
        cur_tgts_map: Dict[int, Tuple[int, float, float]] = {}
        for s_list, t_list in blk_items:
            if not cur_srcs:
                cur_srcs, cur_tgts_map = list(s_list), {pt[0]: pt for pt in t_list}
                continue
            union_tgts = {**cur_tgts_map, **{pt[0]: pt for pt in t_list}}
            if len(union_tgts) <= tgt_step and (len(cur_srcs) + len(s_list)) <= eff_cap and (len(cur_srcs) + len(s_list)) * len(union_tgts) <= max_pairs:
                cur_srcs.extend(s_list)
                cur_tgts_map = union_tgts
            else:
                tasks_spec.append((mode, cur_srcs, list(cur_tgts_map.values())))
                cur_srcs, cur_tgts_map = list(s_list), {pt[0]: pt for pt in t_list}
        if cur_srcs:
            tasks_spec.append((mode, cur_srcs, list(cur_tgts_map.values())))
    tasks_spec.sort(key=lambda item: (-len(item[1]) * len(item[2]), item[0]))
    return tasks_spec
