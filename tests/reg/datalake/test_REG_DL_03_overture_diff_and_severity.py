# tests/reg/datalake/test_REG_DL_03_overture_diff_and_severity.py

import json
from pathlib import Path
from typing import Any, Dict
import pyarrow as pa
import pyarrow.parquet as pq

from config.settings import StrictConfig, load_config
from core.logic_overture_diff_and_audit import OvertureDiffAndAuditLogic
from core.utils.utils_dag_routing import get_stage_run_dir
from executors import exec_overture_diff_and_audit
from tests.base_test import BaseGeoETLTest


class TestRegDl03OvertureDiffAndSeverity(BaseGeoETLTest):
    """[REG-DL-03] Validates Stage 20 BOOTSTRAP/COMPARE diff, recursive Arrow schema diff & INFO/WARN/BREAKING matrix."""

    def test_REG_DL_03_overture_diff_and_severity_matrix(self) -> None:
        base_ssot = load_config(apply_override=False)
        ov_base = self.tmp_path / "overture_lake"
        dataset = "uccle_churchill"
        rel_base = "2026-10-21.0"
        rel_cand = "2026-11-18.0"
        base_dir = ov_base / rel_base / dataset
        cand_dir = ov_base / rel_cand / dataset
        base_dir.mkdir(parents=True, exist_ok=True)
        cand_dir.mkdir(parents=True, exist_ok=True)
        man_global = ov_base / "manifests" / "overture_manifest.json"
        min_x, min_y, max_x, max_y = [float(v) for v in base_ssot[f"global.toi_{dataset}"]]

        cfg = StrictConfig(base_ssot)
        cfg["global.overture_base_dir"] = ov_base.as_posix()
        cfg["global.overture_manifest_path"] = man_global.as_posix()
        cfg["overture_fetch_raw.candidate_release"] = rel_cand
        cfg["overture_fetch_raw.candidate_dataset"] = dataset

        active_schemas = (
            "addresses_address", "base_land_use", "base_water", "places_place",
            "buildings_building", "transportation_segment", "divisions_division", "divisions_division_area",
        )
        bbox_struct = pa.struct([("xmin", pa.float64()), ("ymin", pa.float64()), ("xmax", pa.float64()), ("ymax", pa.float64())])

        def _seed_dataset(ds_dir: Path, n_rows: int = 60, bbox_pad: float = 0.0, null_street: int = 0, extra_col: bool = False, drop_passive_col: bool = False, struct_changed: bool = False) -> None:
            b_arr = pa.array([{"xmin": min_x + bbox_pad, "ymin": min_y + bbox_pad, "xmax": max_x - bbox_pad, "ymax": max_y - bbox_pad}] * n_rows, type=bbox_struct)
            for sk in active_schemas:
                cols: Dict[str, Any] = {"id": pa.array([f"id_{i}" for i in range(n_rows)]), "bbox": b_arr}
                if sk == "addresses_address":
                    cols["street"] = pa.array([None if i < null_street else "Rue Test" for i in range(n_rows)], type=pa.string())
                    cols["postcode"] = pa.array(["1180"] * n_rows)
                elif sk == "places_place":
                    cols["names"] = pa.array([{"primary": f"P{i}"} for i in range(n_rows)], type=pa.struct([("primary", pa.string())]))
                    cols["taxonomy"] = pa.array([{"primary": "bakery"}] * n_rows, type=pa.struct([("primary", pa.string())]))
                    cols["basic_category"] = pa.array(["bakery"] * n_rows)
                    if extra_col:
                        cols["new_attr"] = pa.array(["v"] * n_rows)
                else:
                    cols["subtype"] = pa.array(["urban"] * n_rows)
                    cols["class"] = pa.array(["primary"] * n_rows)
                    cols["country"] = pa.array(["BE"] * n_rows)
                pq.write_table(pa.table(cols), ds_dir / f"raw_{sk}_{dataset}.parquet", compression="SNAPPY")
            pq.write_table(pa.table({"id": pa.array([], type=pa.string())}), ds_dir / f"raw_base_bathymetry_{dataset}.parquet", compression="NONE")
            lc_cols: Dict[str, Any] = {"id": pa.array(["lc1"]), "meta": pa.array([{"tag": 1 if struct_changed else "a"}])}
            if not drop_passive_col:
                lc_cols["legacy_col"] = pa.array(["x"])
            pq.write_table(pa.table(lc_cols), ds_dir / f"raw_base_land_cover_{dataset}.parquet", compression="SNAPPY")

        _seed_dataset(cand_dir, n_rows=60)
        (cand_dir / "dataset_manifest.json").write_text(
            json.dumps({"schema_version": "overture_v1", "files": {"places_place": {"rows": 60}}, "contract_compatible": True, "active_schemas_ok": True}),
            encoding="utf-8",
        )

        # 1) BOOTSTRAP valid (no overture_manifest.json) -> INFO, promotion_eligible=True, ASCII report & non-destructive merge
        run_dir = self.tmp_path / f"OVERTURE_20261125T130000_{rel_cand}_{dataset}"
        run_dir.mkdir(parents=True, exist_ok=True)
        exec_overture_diff_and_audit.run(cfg, run_dir, "overture_diff_and_audit", {"overture_validate_contracts": cand_dir})

        diff_rep = json.loads((cand_dir / "overture_diff_report.json").read_text(encoding="utf-8"))
        manifest = json.loads((cand_dir / "dataset_manifest.json").read_text(encoding="utf-8"))
        assert diff_rep["diff_mode"] == "BOOTSTRAP" and diff_rep["baseline_release"] is None
        assert diff_rep["diff_severity"] == "INFO" and diff_rep["promotion_eligible"] is True and diff_rep["force_warn_allowed"] is False
        assert manifest["schema_version"] == "overture_v1" and manifest["files"]["places_place"]["rows"] == 60
        assert manifest["contract_compatible"] is True and manifest["diff_severity"] == "INFO" and manifest["promotion_eligible"] is True
        ascii_rep = get_stage_run_dir(cfg, run_dir, "overture_diff_and_audit") / "reports" / "01_report_overture_diff_and_audit.txt"
        assert ascii_rep.is_file() and "BOOTSTRAP" in ascii_rep.read_text(encoding="utf-8")

        # 2) BOOTSTRAP broken (contract_compatible=False) -> BREAKING
        (cand_dir / "dataset_manifest.json").write_text(json.dumps({"schema_version": "overture_v1", "contract_compatible": False}), encoding="utf-8")
        res_b_brk = OvertureDiffAndAuditLogic(self.db, cfg).process_diff_and_audit(run_dir=run_dir)
        assert res_b_brk["diff_mode"] == "BOOTSTRAP" and res_b_brk["diff_severity"] == "BREAKING"
        assert res_b_brk["promotion_eligible"] is False and res_b_brk["force_warn_allowed"] is False

        # 3) COMPARE nominal (INFO): active manifest + added column + row growth
        _seed_dataset(base_dir, n_rows=60)
        _seed_dataset(cand_dir, n_rows=66, extra_col=True)
        man_global.parent.mkdir(parents=True, exist_ok=True)
        man_global.write_text(json.dumps({"schema_version": "overture_v1", "active_release": rel_base}), encoding="utf-8")
        (cand_dir / "dataset_manifest.json").write_text(json.dumps({"schema_version": "overture_v1", "contract_compatible": True}), encoding="utf-8")
        res_info = OvertureDiffAndAuditLogic(self.db, cfg).process_diff_and_audit(run_dir=run_dir)
        assert res_info["diff_mode"] == "COMPARE" and res_info["baseline_release"] == rel_base
        assert res_info["diff_severity"] == "INFO" and res_info["promotion_eligible"] is True
        assert "new_attr" in res_info["schemas"]["places_place"]["added_columns"]

        # 4) COMPARE WARN: -15% row drop + passive removed col + recursive STRUCT type change + BBOX shrink > 0.01 deg
        _seed_dataset(cand_dir, n_rows=51, bbox_pad=0.015, drop_passive_col=True, struct_changed=True)
        res_warn = OvertureDiffAndAuditLogic(self.db, cfg).process_diff_and_audit(run_dir=run_dir)
        assert res_warn["diff_severity"] == "WARN" and res_warn["promotion_eligible"] is False and res_warn["force_warn_allowed"] is True
        assert "legacy_col" in res_warn["schemas"]["base_land_cover"]["removed_columns"]
        assert any(c["column"] == "meta.tag" for c in res_warn["schemas"]["base_land_cover"]["type_changed_columns"])
        assert any(f["category"] == "volume_drop" and f["severity"] == "WARN" for f in res_warn["findings"])
        assert any(f["category"] == "bbox_shrink" and f["severity"] == "WARN" for f in res_warn["findings"])

        # 5a) COMPARE BREAKING: -30% row drop on active schema places_place (>= 50 baseline rows)
        _seed_dataset(cand_dir, n_rows=60)
        pq.write_table(
            pa.table({
                "id": pa.array([f"p{i}" for i in range(42)]),
                "bbox": pa.array([{"xmin": min_x, "ymin": min_y, "xmax": max_x, "ymax": max_y}] * 42, type=bbox_struct),
                "names": pa.array([{"primary": "P"}] * 42, type=pa.struct([("primary", pa.string())])),
                "taxonomy": pa.array([{"primary": "bakery"}] * 42, type=pa.struct([("primary", pa.string())])),
                "basic_category": pa.array(["bakery"] * 42),
            }),
            cand_dir / f"raw_places_place_{dataset}.parquet",
            compression="SNAPPY",
        )
        res_drop_brk = OvertureDiffAndAuditLogic(self.db, cfg).process_diff_and_audit(run_dir=run_dir)
        assert res_drop_brk["diff_severity"] == "BREAKING" and res_drop_brk["promotion_eligible"] is False and res_drop_brk["force_warn_allowed"] is False
        assert any(f["schema"] == "places_place" and f["category"] == "volume_drop" and f["severity"] == "BREAKING" for f in res_drop_brk["findings"])

        # 5b) COMPARE BREAKING: +25pp null_rate jump on critical non-nullable attr 'street'
        _seed_dataset(cand_dir, n_rows=60, null_street=15)
        res_null_brk = OvertureDiffAndAuditLogic(self.db, cfg).process_diff_and_audit(run_dir=run_dir)
        assert res_null_brk["diff_severity"] == "BREAKING" and res_null_brk["force_warn_allowed"] is False
        assert any(f["schema"] == "addresses_address" and f["category"] == "null_rate" and f["severity"] == "BREAKING" for f in res_null_brk["findings"])

        # 5c) COMPARE BREAKING: Stage 10 contract_compatible=False
        _seed_dataset(cand_dir, n_rows=60)
        (cand_dir / "dataset_manifest.json").write_text(json.dumps({"schema_version": "overture_v1", "contract_compatible": False}), encoding="utf-8")
        res_ctr_brk = OvertureDiffAndAuditLogic(self.db, cfg).process_diff_and_audit(run_dir=run_dir)
        assert res_ctr_brk["diff_severity"] == "BREAKING" and res_ctr_brk["promotion_eligible"] is False and res_ctr_brk["force_warn_allowed"] is False
