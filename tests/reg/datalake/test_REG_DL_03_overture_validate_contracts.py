# tests/reg/datalake/test_REG_DL_03_overture_validate_contracts.py

import json
from typing import Any, Dict, List
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from config.settings import StrictConfig, load_config
from core.logic_overture_validate_contracts import OvertureValidateContractsLogic
from core.utils.utils_dag_routing import get_stage_run_dir
from executors import exec_overture_validate_contracts
from tests.base_test import BaseGeoETLTest


class TestRegDl03OvertureValidateContracts(BaseGeoETLTest):
    """[REG-DL-03] Validates Stage 10 strict SQL dry-probe, BBOX checks, 0-row passive tolerance & Fail-Fast."""

    def test_REG_DL_03_overture_validate_contracts_dry_probe(self) -> None:
        base_ssot = load_config(apply_override=False)
        ov_base = self.tmp_path / "overture_lake"
        dataset = "uccle_churchill"
        release = "2026-10-21.0"
        target_dir = ov_base / release / dataset
        target_dir.mkdir(parents=True, exist_ok=True)
        min_x, min_y, max_x, max_y = [float(v) for v in base_ssot[f"global.toi_{dataset}"]]
        rel_dir = target_dir.relative_to(self.tmp_path)

        cfg = StrictConfig(base_ssot)
        cfg["global.overture_base_dir"] = ov_base.as_posix()
        cfg["global.overture_manifest_path"] = (ov_base / "manifests" / "overture_manifest.json").as_posix()
        cfg["overture_fetch_raw.candidate_release"] = release
        cfg["overture_fetch_raw.candidate_dataset"] = dataset
        cfg["overture_validate_contracts.fail_on_contract_break"] = False
        cfg["overture_validate_contracts.bbox_tolerance_deg"] = 0.02
        cfg["overture_validate_contracts.export_ascii_reports"] = True

        # Seed Stage 00 manifest to verify non-destructive merge
        (target_dir / "dataset_manifest.json").write_text(
            json.dumps({"schema_version": "overture_v1", "files": {"places_place": {"rows": 1}}}),
            encoding="utf-8",
        )

        bbox_t = "STRUCT(xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE)"
        names_t = "STRUCT(primary VARCHAR, common MAP(VARCHAR, VARCHAR))"
        src_t = "STRUCT(dataset VARCHAR, confidence DOUBLE)[]"
        base_cols = {"id": "VARCHAR", "geometry": "GEOMETRY('OGC:CRS84')", "version": "INTEGER", "bbox": bbox_t}
        bbox_val = {"xmin": min_x, "xmax": max_x, "ymin": min_y, "ymax": max_y}
        pt_wkt = f"ST_GeomFromText('POINT({(min_x + max_x) / 2.0} {(min_y + max_y) / 2.0})')"

        active_defs: Dict[str, Dict[str, str]] = {
            "addresses_address": {
                **base_cols,
                "street": "VARCHAR", "number": "VARCHAR", "unit": "VARCHAR", "postcode": "VARCHAR",
                "address_levels": "STRUCT(value VARCHAR)[]", "country": "VARCHAR", "sources": src_t,
            },
            "base_land_use": {**base_cols, "names": names_t, "subtype": "VARCHAR", "class": "VARCHAR", "sources": src_t},
            "base_water": {
                **base_cols, "names": names_t, "class": "VARCHAR", "subtype": "VARCHAR",
                "is_intermittent": "BOOLEAN", "is_salt": "BOOLEAN", "sources": src_t,
            },
            "places_place": {
                **base_cols, "names": names_t,
                "brand": "STRUCT(wikidata VARCHAR, names STRUCT(primary VARCHAR))",
                "taxonomy": "STRUCT(primary VARCHAR)",
                "basic_category": "VARCHAR", "operating_status": "VARCHAR",
                "addresses": "STRUCT(freeform VARCHAR, locality VARCHAR, postcode VARCHAR, region VARCHAR)[]",
                "websites": "VARCHAR[]", "emails": "VARCHAR[]", "socials": "VARCHAR[]",
                "phones": "VARCHAR[]", "confidence": "DOUBLE",
            },
            "buildings_building": {
                **base_cols, "names": names_t, "class": "VARCHAR", "subtype": "VARCHAR",
                "is_underground": "BOOLEAN", "has_parts": "BOOLEAN", "height": "DOUBLE",
                "num_floors": "INTEGER", "sources": src_t,
            },
            "transportation_segment": {
                **base_cols, "names": names_t, "class": "VARCHAR", "subclass": "VARCHAR",
                "subclass_rules": "VARCHAR[]", "connectors": "VARCHAR[]", "road_surface": "VARCHAR[]",
                "access_restrictions": "VARCHAR[]", "speed_limits": "VARCHAR[]", "sources": src_t,
            },
            "divisions_division": {
                **base_cols, "names": names_t, "subtype": "VARCHAR", "admin_level": "INTEGER",
                "class": "VARCHAR", "country": "VARCHAR", "region": "VARCHAR",
                "parent_division_id": "VARCHAR",
                "hierarchies": "STRUCT(division_id VARCHAR, subtype VARCHAR, name VARCHAR)[][]",
            },
            "divisions_division_area": {
                **base_cols, "division_id": "VARCHAR", "names": names_t, "subtype": "VARCHAR",
                "admin_level": "INTEGER", "class": "VARCHAR", "country": "VARCHAR",
                "region": "VARCHAR", "is_land": "BOOLEAN", "is_territorial": "BOOLEAN",
            },
        }
        row_seed: List[Dict[str, Any]] = [{"id": "'o1'", "geometry": pt_wkt, "version": 1, "bbox": bbox_val}]
        for schema_key, contract_cols in active_defs.items():
            self.given_parquet(
                f"tbl_{schema_key}",
                contract_cols,
                rows=row_seed,
                filename=(rel_dir / f"raw_{schema_key}_{dataset}.parquet").as_posix(),
                compression="SNAPPY",
            )
        pq.write_table(
            pa.table({"id": pa.array([], type=pa.string())}),
            target_dir / f"raw_base_bathymetry_{dataset}.parquet",
            compression="NONE",
        )

        # 1) Nominal execution via OvertureValidateContractsExecutor
        run_dir = self.tmp_path / f"OVERTURE_20261125T120000_{release}_{dataset}"
        run_dir.mkdir(parents=True, exist_ok=True)
        exec_overture_validate_contracts.run(cfg, run_dir, "overture_validate_contracts", {"overture_fetch_raw": target_dir})

        manifest = json.loads((target_dir / "dataset_manifest.json").read_text(encoding="utf-8"))
        assert manifest["schema_version"] == "overture_v1"
        assert manifest["files"]["places_place"]["rows"] == 1
        assert manifest["contract_compatible"] is True
        assert manifest["active_schemas_ok"] is True
        assert len(manifest["schema_hashes"]) == 9
        assert all(len(h) == 64 for h in manifest["schema_hashes"].values())
        assert any(
            f["schema"] == "base_bathymetry" and f["severity"] == "INFO"
            for f in manifest["validation_findings"]
        )
        report_path = get_stage_run_dir(cfg, run_dir, "overture_validate_contracts") / "reports" / "01_report_overture_validate_contracts.txt"
        assert report_path.is_file() and "places_place" in report_path.read_text(encoding="utf-8")

        # 2) Missing names.common in places_place -> WARN only, contract_compatible stays True
        places_no_common = dict(active_defs["places_place"])
        places_no_common["names"] = "STRUCT(primary VARCHAR)"
        self.given_parquet(
            "tbl_places_no_common",
            places_no_common,
            rows=row_seed,
            filename=(rel_dir / f"raw_places_place_{dataset}.parquet").as_posix(),
            compression="SNAPPY",
        )
        res_warn = OvertureValidateContractsLogic(self.db, cfg).process_validate_contracts(run_dir=run_dir)
        assert res_warn["contract_compatible"] is True
        assert res_warn["breaking_count"] == 0
        assert res_warn["warn_count"] >= 1
        assert any(
            f["schema"] == "places_place" and f["severity"] == "WARN"
            for f in res_warn["validation_findings"]
        )

        # 3) Nested column rename (taxonomy.primary -> taxonomy.main) -> BREAKING + Fail-Fast switch
        places_broken = dict(active_defs["places_place"])
        places_broken["taxonomy"] = "STRUCT(main VARCHAR)"
        self.given_parquet(
            "tbl_places_broken",
            places_broken,
            rows=row_seed,
            filename=(rel_dir / f"raw_places_place_{dataset}.parquet").as_posix(),
            compression="SNAPPY",
        )
        res_break = OvertureValidateContractsLogic(self.db, cfg).process_validate_contracts(run_dir=run_dir)
        assert res_break["contract_compatible"] is False
        assert res_break["active_schemas_ok"] is False
        assert any(
            f["schema"] == "places_place" and f["target"] == "misc.category" and f["severity"] == "BREAKING"
            for f in res_break["validation_findings"]
        )
        cfg_strict = StrictConfig(cfg)
        cfg_strict["overture_validate_contracts.fail_on_contract_break"] = True
        with pytest.raises(RuntimeError, match=r"\[REG-DL-03\].*\[GLOBAL-ARC-27\]"):
            OvertureValidateContractsLogic(self.db, cfg_strict).process_validate_contracts(run_dir=run_dir)

        # 4) Disjoint BBOX & 0-row active schema -> BREAKING (unlike passive base_bathymetry INFO)
        self.given_parquet(
            "tbl_places_disjoint",
            active_defs["places_place"],
            rows=[{"id": "'o2'", "geometry": "ST_GeomFromText('POINT(10.0 40.0)')", "version": 1, "bbox": {"xmin": 10.0, "xmax": 10.1, "ymin": 40.0, "ymax": 40.1}}],
            filename=(rel_dir / f"raw_places_place_{dataset}.parquet").as_posix(),
            compression="SNAPPY",
        )
        pq.write_table(
            pa.table({"id": pa.array([], type=pa.string())}),
            target_dir / f"raw_base_water_{dataset}.parquet",
            compression="NONE",
        )
        res_bbox_empty = OvertureValidateContractsLogic(self.db, cfg).process_validate_contracts(run_dir=run_dir)
        assert res_bbox_empty["contract_compatible"] is False
        assert any(
            f["schema"] == "places_place" and f["target"] == "bbox" and f["severity"] == "BREAKING"
            for f in res_bbox_empty["validation_findings"]
        )
        assert any(
            f["schema"] == "base_water" and f["target"] == "rows" and f["severity"] == "BREAKING"
            for f in res_bbox_empty["validation_findings"]
        )
