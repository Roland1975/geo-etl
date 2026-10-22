# tests/global_arc/test_GLOBAL_ARC_30_perimeters_sync.py
# VERSION ID: 01

import re
from pathlib import Path
from typing import Dict, List, Set
import pytest
import yaml

from config.settings import load_config
from core.utils_logging_cli import get_latest_doc_version
from tests.base_test import read_code_without_comments


def _load_all_spec_perimeters(specs_dir: Path) -> Dict[str, Set[str]]:
    perimeters_map: Dict[str, Set[str]] = {}
    for yf in sorted(specs_dir.rglob("*.yaml")):
        data = yaml.safe_load(yf.read_text(encoding="utf-8")) or {}
        for spec in data.get("specifications", []):
            spec_id = str(spec.get("id", ""))
            if spec_id:
                perimeters_map[spec_id] = {
                    str(p) for p in spec.get("perimeters", []) if str(p) not in ("GLOBAL", "pre_flight")
                }
    return perimeters_map


def test_GLOBAL_ARC_30_bidirectional_perimeters_sync() -> None:
    """
    [GLOBAL-ARC-30] Bidirectional Code <-> SSOT YAML `perimeters` Synchronization:
    Verifies dynamically that code implementations and YAML `perimeters` match for:
    - GLOBAL-ARC-36 (Zero Trust Pre-Export Validation)
    - GLOBAL-ARC-43 (Parquet Writer Throttling)
    - GLOBAL-ARC-44 (Zero-RAM Virtual VIEW over Map-Reduce chunks)
    - GLOBAL-ARC-48 (Spawn Multi-Processing)
    - GLOBAL-ARC-49 (Vectorized PyArrow UDFs & Zero-Copy IPC)
    """
    cfg = load_config(apply_override=False)
    dag_ids = [str(e["id"]) if isinstance(e, dict) else str(e) for e in cfg["dag.execution_order"]]
    perimeters = _load_all_spec_perimeters(Path(f"docs/{get_latest_doc_version()}/yaml/specs"))

    code_36: Set[str] = set()
    code_43: Set[str] = set()
    code_44: Set[str] = set()
    code_48: Set[str] = set()
    code_49: Set[str] = set()

    udf_re = re.compile(
        r"\b(ST_Segmentize_UDF|ST_DumpPoints_UDF|ST_ExtractMultiParts_UDF|h3_latlng_to_cell_udf|"
        r"h3_to_parent_udf|h3_to_children_udf|h3_cell_to_res15_centroid_udf|h3_polygon_wkb_to_cells_udf|"
        r"h3_to_polygon_wkt|h3_cell_to_lat_udf|h3_cell_to_lng_udf|valhalla_isochrone_wkb_udf|"
        r"adaptive_hull_arrow_udf|to_arrow_table|from_arrays)\b"
    )
    view_re = re.compile(
        r"create_chunks_view\s*\(|CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP\s+)?VIEW\s+\S+\s+AS\s+SELECT\s+\*\s+FROM\s+read_parquet\([^;]*\*\.parquet",
        re.IGNORECASE | re.DOTALL
    )

    for stage_id in dag_ids:
        exec_p = Path(f"executors/exec_{stage_id}.py")
        logic_p = Path(f"core/logic_{stage_id}.py")
        exec_c = read_code_without_comments(exec_p) if exec_p.exists() else ""
        logic_c = read_code_without_comments(logic_p) if logic_p.exists() else ""
        sql_c = "\n".join(
            read_code_without_comments(sf, strip_sql_comments=True)
            for sf in Path("core/sql").glob(f"{stage_id}*.sql")
        )

        if "export_and_validate(" in exec_c or "ParquetContractValidator.validate_file(" in exec_c:
            code_36.add(stage_id)
        if "strict_row_group=True" in exec_c or "ROW_GROUP_SIZE" in logic_c:
            code_43.add(stage_id)
        if view_re.search(logic_c):
            code_44.add(stage_id)
        if "run_spawn_process_pool(" in logic_c:
            code_48.add(stage_id)
        if udf_re.search(f"{exec_c}\n{logic_c}\n{sql_c}"):
            code_49.add(stage_id)

    violations: List[str] = []
    for spec_id, c_stages in (
        ("GLOBAL-ARC-36", code_36),
        ("GLOBAL-ARC-43", code_43),
        ("GLOBAL-ARC-44", code_44),
        ("GLOBAL-ARC-48", code_48),
        ("GLOBAL-ARC-49", code_49),
    ):
        y_stages = perimeters.get(spec_id, set())
        if y_stages and (c_stages ^ y_stages):
            violations.append(
                f"{spec_id}: missing={sorted(c_stages - y_stages)}, extra={sorted(y_stages - c_stages)}"
            )

    if violations:
        pytest.fail("[GLOBAL-ARC-30] Bidirectional Code <-> YAML perimeters drift:\n" + "\n".join(violations))