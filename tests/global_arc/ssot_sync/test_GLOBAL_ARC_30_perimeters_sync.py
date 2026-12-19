# tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_perimeters_sync.py

import ast
from pathlib import Path
import re
from typing import List, Set
import pytest

from config.settings import load_config
from core.audit.utils_contract_validator import is_flat_1nf_contract
from core.audit.utils_parquet_contracts import (
    load_ssot_contracts_yaml,
    normalize_executor_id,
    resolve_contract_columns,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_dag_routing import get_all_dag_stage_ids
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.ssot_sync.mixin_ssot_sync import SsotSyncSuiteMixin


class TestGlobalArc30PerimetersSync(SsotSyncSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-20], [GLOBAL-ARC-30], [GLOBAL-ARC-36], [GLOBAL-ARC-42], [GLOBAL-ARC-43], [GLOBAL-ARC-44], [GLOBAL-ARC-45], [GLOBAL-ARC-48], [GLOBAL-ARC-49] & [GLOBAL-ARC-50] Bidirectional Code <-> SSOT YAML perimeters & SQL render_sql parameter sync."""

    def test_GLOBAL_ARC_30_bidirectional_perimeters_sync(self) -> None:
        cfg = load_config(apply_override=False)
        dag_ids = sorted(get_all_dag_stage_ids(cfg))
        perimeters = self.load_all_spec_perimeters()

        code_10: Set[str] = set()
        code_11: Set[str] = set()
        code_14: Set[str] = set()
        code_22: Set[str] = set()
        code_36: Set[str] = set()
        code_37: Set[str] = set()
        code_42: Set[str] = set()
        code_43: Set[str] = set()
        code_44: Set[str] = set()
        code_45: Set[str] = set()
        code_48: Set[str] = set()
        code_49: Set[str] = set()
        code_50: Set[str] = set()
        code_audit_00: Set[str] = set()
        sql_param_errors: List[str] = []
        deg_re = re.compile(r"ST_ExtractMultiParts_UDF|ST_GeometryType\([^)]*\)\s+IN\s*\(\s*'(?:POLYGON|LINESTRING)", re.IGNORECASE)

        udf_re = re.compile(
            r"\b(ST_Segmentize_UDF|ST_DumpPoints_UDF|ST_ExtractMultiParts_UDF|h3_latlng_to_cell_udf|"
            r"h3_to_parent_udf|h3_to_parent_macro|h3_to_children_udf|h3_grid_disk_udf|"
            r"h3_polygon_wkb_to_cells_udf|h3_to_polygon_wkt|h3_cell_to_lat_udf|h3_cell_to_lng_udf|"
            r"xxh64_int64_udf|to_arrow_table|from_arrays|from_pydict)\b"
        )
        view_re = re.compile(
            r"create_chunks_view\s*\(|CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP\s+)?VIEW\s+\S+\s+AS\s+SELECT\s+\*\s+FROM\s+read_parquet\([^;]*\*\.parquet",
            re.IGNORECASE | re.DOTALL,
        )
        iso_exp_p = Path("core/mixins/infra_build_isochrones_res9/mixin_iso_exporter.py")
        iso_exp_code = read_code_without_comments(iso_exp_p) if iso_exp_p.exists() else ""
        iso_exp_ordered = (
            "ORDER BY mode ASC, origin_h3 ASC, target_res9 ASC" in iso_exp_code
            or "ORDER BY mode ASC, origin_res ASC, origin_h3 ASC, target_h3 ASC" in iso_exp_code
        )

        for stage_id in dag_ids:
            exec_p, logic_p = Path(f"executors/exec_{stage_id}.py"), Path(f"core/logic_{stage_id}.py")
            exec_c = read_code_without_comments(exec_p) if exec_p.exists() else ""
            logic_c = read_code_without_comments(logic_p) if logic_p.exists() else ""
            mixin_dir = Path(f"core/mixins/{stage_id}")
            mixin_c = "\n".join(
                read_code_without_comments(mf) for mf in sorted(mixin_dir.glob("*.py"))
            ) if mixin_dir.exists() else ""
            sql_dir = Path(f"core/sql/{stage_id}")
            sql_c = "\n".join(
                read_code_without_comments(sf, strip_sql_comments=True)
                for sf in sorted(sql_dir.glob("*.sql"))
            ) if sql_dir.exists() else ""
            lm_sql = f"{logic_c}\n{mixin_c}\n{sql_c}"
            all_c = f"{exec_c}\n{lm_sql}"

            if re.search(r"\bST_", all_c) or any(
                k in all_c for k in ("GEOMETRY", "enforce_strict_multipart_geometry", "require_misc")
            ):
                code_10.add(stage_id)
            if "managed_processor(" in exec_c or "get_duckdb_connection(" in all_c:
                code_11.add(stage_id)
            if any(k in logic_c for k in ("create_empty_contract_relation(", "_create_empty", "_create_all_empty", "[GLOBAL-ARC-14]")) or "[GLOBAL-ARC-14]" in exec_c:
                code_14.add(stage_id)
            if deg_re.search(lm_sql):
                code_22.add(stage_id)
            if "export_and_validate(" in exec_c or "ParquetContractValidator.validate_file(" in exec_c:
                code_36.add(stage_id)
            if re.search(r"::GEOMETRY\('(?:EPSG:3035|\{[^}]*metric_crs[^}]*\})'\)", lm_sql):
                code_37.add(stage_id)
            if logic_p.exists():
                logic_tree = ast.parse(logic_p.read_text(encoding="utf-8"))
                if any(
                    isinstance(n, ast.ClassDef)
                    and any(isinstance(b, ast.Name) and b.id == "BaseMapReduceProcessor" for b in n.bases)
                    for n in ast.walk(logic_tree)
                ):
                    code_42.add(stage_id)
            if "strict_row_group=True" in exec_c or "ROW_GROUP_SIZE" in logic_c or "ValhallaIsochronesTool" in logic_c or "execute_valhalla_isochrones" in logic_c:
                code_43.add(stage_id)
            if view_re.search(logic_c):
                code_44.add(stage_id)
            if "run_spawn_process_pool(" in logic_c:
                code_48.add(stage_id)
            if udf_re.search(all_c):
                code_49.add(stage_id)
            if "order_by=" in exec_c or (("ValhallaIsochronesTool" in logic_c or "execute_valhalla_isochrones" in logic_c) and iso_exp_ordered):
                code_50.add(stage_id)
            if "finalize_audits(" in exec_c:
                code_audit_00.add(stage_id)

            if sql_dir.exists():
                py_files = [logic_p] + (sorted(mixin_dir.glob("*.py")) if mixin_dir.exists() else [])
                supplied_kw: Set[str] = set()
                for pf in py_files:
                    if not pf.exists():
                        continue
                    for node in ast.walk(ast.parse(pf.read_text(encoding="utf-8"))):
                        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "render_sql":
                            supplied_kw.update(kw.arg for kw in node.keywords if kw.arg)
                for sf in sorted(sql_dir.glob("*.sql")):
                    req_p = set(re.findall(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", read_code_without_comments(sf, strip_sql_comments=True)))
                    missing_p = req_p - supplied_kw - {"metric_crs"}
                    if missing_p:
                        sql_param_errors.append(f"{stage_id}/{sf.name}: missing render_sql params {sorted(missing_p)}")

        contracts_data = load_ssot_contracts_yaml()
        code_38: Set[str] = set()
        dag_set = set(dag_ids)
        for ctr in contracts_data.get("contracts", []):
            norm_exec = normalize_executor_id(str(ctr.get("executor", "")))
            stg = norm_exec[5:] if norm_exec.startswith("exec_") else norm_exec
            if stg in dag_set:
                cols = resolve_contract_columns(contracts_data, str(ctr.get("executor", "")), ctr.get("theme"), ctr.get("type"))
                if any(str(t).upper().startswith("GEOMETRY") for t in cols.values()):
                    code_38.add(stg)
                if is_flat_1nf_contract(cols, include_lookup=False):
                    code_45.add(stg)

        tt_c = ParquetContractValidator.get_tt_matrix_res12_contract()
        assert is_flat_1nf_contract(tt_c), "[GLOBAL-ARC-45] res12_tt_matrix must be recognized as flat 1NF contract"
        p_tt_bad = self.given_parquet("tt_bad_1nf", {**tt_c, "bad_arr": "VARCHAR[]"}, [{"h3_res12": 100, "bad_arr": "['x']"}], filename="tt_bad_1nf.parquet")
        with pytest.raises(TypeError, match=r"\[GLOBAL-ARC-45\]"):
            ParquetContractValidator.validate_file(self.db, p_tt_bad, tt_c, require_misc=False)

        violations: List[str] = list(sql_param_errors)
        valid_perims = dag_set | {"GLOBAL", "CONFIG", "TESTS", "DEVEX", "INFRA"}
        for spec_id, y_stages in sorted(perimeters.items()):
            bad_p = sorted(y_stages - valid_perims)
            if bad_p:
                violations.append(f"{spec_id}: non-canonical perimeters {bad_p}")
        for spec_id, c_stages in (
            ("GLOBAL-ARC-10", code_10),
            ("GLOBAL-ARC-11", code_11),
            ("GLOBAL-ARC-14", code_14),
            ("GLOBAL-ARC-20", code_49),
            ("GLOBAL-ARC-22", code_22),
            ("GLOBAL-ARC-36", code_36),
            ("GLOBAL-ARC-37", code_37),
            ("GLOBAL-ARC-38", code_38),
            ("GLOBAL-ARC-42", code_42),
            ("GLOBAL-ARC-43", code_43),
            ("GLOBAL-ARC-44", code_44),
            ("GLOBAL-ARC-45", code_45),
            ("GLOBAL-ARC-48", code_48),
            ("GLOBAL-ARC-49", code_49),
            ("GLOBAL-ARC-50", code_50),
            ("TOOL-AUDIT-00", code_audit_00),
        ):
            y_stages = perimeters.get(spec_id, set())
            if y_stages and (c_stages ^ y_stages):
                violations.append(
                    f"{spec_id}: missing={sorted(c_stages - y_stages)}, extra={sorted(y_stages - c_stages)}"
                )
        tag_re = re.compile(r"\[((?:GLOBAL-ARC|REG)-[A-Z0-9_-]+)\]")
        dag_scoped_specs = {sid: pset for sid, pset in perimeters.items() if pset and pset.issubset(dag_set)}
        for stage_id in dag_ids:
            stage_raw = "\n".join(
                p.read_text(encoding="utf-8")
                for p in (
                    [Path(f"executors/exec_{stage_id}.py"), Path(f"core/logic_{stage_id}.py")]
                    + (sorted(Path(f"core/mixins/{stage_id}").glob("*.py")) if Path(f"core/mixins/{stage_id}").exists() else [])
                    + (sorted(Path(f"core/sql/{stage_id}").glob("*.sql")) if Path(f"core/sql/{stage_id}").exists() else [])
                )
                if p.exists()
            )
            for tag_id in sorted(set(tag_re.findall(stage_raw))):
                if tag_id in dag_scoped_specs and stage_id not in dag_scoped_specs[tag_id]:
                    violations.append(f"{tag_id}: referenced in stage '{stage_id}' but missing from YAML perimeters")
        if violations:
            pytest.fail("[GLOBAL-ARC-30] Bidirectional Code <-> YAML perimeters/SQL drift:\n" + "\n".join(violations))
