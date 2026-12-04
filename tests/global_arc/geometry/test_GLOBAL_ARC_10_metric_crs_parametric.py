# tests/global_arc/geometry/test_GLOBAL_ARC_10_metric_crs_parametric.py

from pathlib import Path
import re
import pytest

from core.audit.utils_parquet_contracts import (
    ALLOWED_METRIC_CRS,
    load_ssot_contracts_yaml,
    resolve_contract_columns,
    resolve_contract_target_crs,
    validate_metric_crs,
)
from core.base_processor import BaseProcessor
from core.logic_build_entity_clipped_store import EntityClippedStoreProcessor
from core.logic_build_entity_store import SpatialIndexingProcessor
from core.logic_build_road_magnets_res12 import RoadMagnetsRes12Processor
from core.logic_filter_entity_store import SemanticFilteringProcessor
from core.logic_overture_build_division_store import OvertureDivisionStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tools.sql_probe import SqlProbeTool


class TestGlobalArc10MetricCrsParametric(BaseGeoETLTest):
    """[GLOBAL-ARC-10], [GLOBAL-ARC-36] & [GLOBAL-ARC-37] Parametric {metric_crs} contracts, SQL, core & sql_probe."""

    def test_GLOBAL_ARC_10_metric_crs_parametric(self) -> None:
        assert ALLOWED_METRIC_CRS == frozenset({"EPSG:3035"})
        assert validate_metric_crs(" EPSG:3035 ") == "EPSG:3035"
        for bad_crs in ("EPSG:3812", "EPSG:4326", "EPSG:32631", "OGC:CRS84"):
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-10\]"):
                validate_metric_crs(bad_crs)

        contracts_data = load_ssot_contracts_yaml()
        assert resolve_contract_columns(contracts_data, "exec_build_entity_store")["geometry"] == "GEOMETRY('EPSG:3035')"
        assert ParquetContractValidator().get_contract("overture_division_level_contour")["geometry"] == "GEOMETRY('EPSG:3035')"
        assert resolve_contract_target_crs({"metadata": {"target_crs": "{metric_crs}"}}) == "EPSG:3035"
        for bad_crs in ("EPSG:3812", "EPSG:4326"):
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-10\]"):
                resolve_contract_columns(contracts_data, "exec_build_entity_store", metric_crs=bad_crs)
        for bad_crs in ("EPSG:3812", "EPSG:32631"):
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-10\]"):
                ParquetContractValidator(metric_crs=bad_crs)

        static_scan_files = [
            *sorted(Path("config/contracts").rglob("contract_*.yaml")),
            *sorted(Path("config/ini").glob("*.ini")),
            *sorted(Path("config/csv").glob("*.csv")),
            *sorted(Path("core/sql").rglob("*.sql")),
            Path("core/utils/config/ssot_footprint_resolver.py"),
            Path("core/audit/utils_parquet_contracts.py"),
            Path("core/parquet_contracts.py"),
            Path("tools/sql_probe.py"),
            *sorted(Path("core").glob("logic_*.py")),
            *sorted(Path("core/mixins").rglob("*.py")),
            *sorted(Path("executors").glob("exec_*.py")),
        ]
        assert len(static_scan_files) >= 120, f"[GLOBAL-ARC-10] Dynamic scan too narrow: {len(static_scan_files)}"
        for fpath in static_scan_files:
            txt = (
                read_code_without_comments(fpath, strip_sql_comments=(fpath.suffix == ".sql"))
                if fpath.suffix in (".py", ".sql")
                else fpath.read_text(encoding="utf-8")
            )
            assert not re.search(r"EPSG:3812", txt), f"Hardcoded EPSG:3812 remaining in {fpath}"

        cfg = dict(self.config)
        cfg["global.metric_crs"] = "EPSG:3035"
        proc = BaseProcessor(self.db, config=cfg, load_spatial=True)
        tpl = "SELECT ST_Transform(g, 'OGC:CRS84', '{metric_crs}', true), regexp_matches(s, '^[0-9]{4}$'), '{val}'::VARCHAR"
        assert "EPSG:3035" in proc.render_sql(tpl, val="ok") and "^[0-9]{4}$" in proc.render_sql(tpl, val="ok")
        assert "EPSG:3035" in BaseProcessor.render_sql(tpl, metric_crs="EPSG:3035", val="ok")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-10\]"):
            BaseProcessor.render_sql(tpl, val="ok")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-10\]"):
            BaseProcessor.render_sql(tpl, metric_crs="EPSG:4326", val="ok")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-10\]"):
            proc.render_sql(tpl, metric_crs="EPSG:32631", val="ok")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-10\]"):
            proc.render_sql(tpl, metric_crs="EPSG:3812", val="ok")

        ing_contract = ParquetContractValidator._get_contract("exec_ingest_overture_transit", "places", "place")
        self.given_table(
            "raw_places_3035", ing_contract,
            [{
                "id": "'poi_1'", "geometry": "ST_Multi(ST_GeomFromText('POINT(4.3517 50.8466)'))",
                "theme": "'places'", "type": "'place'", "version": "1", "has_name": "TRUE",
                "misc": "{'basic_category': 'grocery_store', 'category': 'supermarket', 'confidence': 0.95, 'name': 'Delhaize'}",
            }],
        )
        idx_proc = SpatialIndexingProcessor(
            self.db, toi_bbox=[4.30, 50.80, 4.40, 50.90], h3_resolutions=[8, 9, 10], config=cfg
        )
        idx_proc.process_feature("raw_places_3035", "out_idx_3035", "places", "place")
        clip_proc = EntityClippedStoreProcessor(self.db, h3_resolutions=[8, 9, 10], active_h3_resolution=9, config=cfg)
        clip_proc.process_feature("out_idx_3035", "out_clip_3035", "places", "place")
        flt_proc = SemanticFilteringProcessor(self.db, config=cfg)
        flt_proc.process_feature("out_clip_3035", "out_flt_3035", "places", "place", dedup_h3_resolution=11)

        out_dir = self.tmp_path / "crs_3035"
        out_dir.mkdir(parents=True, exist_ok=True)
        for tbl_name, contract_3035 in (
            ("out_idx_3035", ParquetContractValidator.get_master_schema_contract([8, 9, 10], include_siblings=False)),
            ("out_clip_3035", ParquetContractValidator.get_clipped_schema_contract([8, 9, 10])),
            ("out_flt_3035", ParquetContractValidator.get_master_schema_contract([8, 9, 10], include_siblings=True)),
        ):
            pq_path = out_dir / f"{tbl_name}.parquet"
            self.db.table(tbl_name).write_parquet(pq_path.as_posix())
            assert ParquetContractValidator.validate_file(self.db, pq_path, contract_3035)
            with pytest.raises(TypeError, match=r"\[GLOBAL-ARC-36\]"):
                ParquetContractValidator.validate_file(self.db, pq_path, dict(contract_3035, geometry="GEOMETRY('OGC:CRS84')"))
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-10\]"):
                ParquetContractValidator.validate_file(self.db, pq_path, contract_3035, metric_crs="EPSG:3812")

        ov_div_contract = {
            "id": "VARCHAR", "subtype": "VARCHAR", "country": "VARCHAR", "region": "VARCHAR",
            "class": "VARCHAR", "admin_level": "INTEGER", "parent_division_id": "VARCHAR",
            "names": "STRUCT(primary VARCHAR, common MAP(VARCHAR, VARCHAR))",
            "hierarchies": "STRUCT(division_id VARCHAR, subtype VARCHAR, name VARCHAR)[][]",
            "local_type": "MAP(VARCHAR, VARCHAR)", "geometry": "GEOMETRY('OGC:CRS84')",
        }
        self.given_table(
            "raw_div_node_3035", ov_div_contract,
            [{
                "id": "'div_be'", "subtype": "'country'", "country": "'BE'", "region": "NULL",
                "class": "'land'", "admin_level": "2", "parent_division_id": "NULL",
                "names": "{'primary': 'Belgium', 'common': MAP {'fr': 'Belgique', 'nl': 'België'}}",
                "hierarchies": "[[{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgium'}]]",
                "local_type": "MAP {'fr': 'pays'}", "geometry": "ST_GeomFromText('POINT(4.35 50.85)')::GEOMETRY('OGC:CRS84')",
            }],
        )
        ov_area_contract = {
            "id": "VARCHAR", "division_id": "VARCHAR", "subtype": "VARCHAR", "admin_level": "INTEGER",
            "country": "VARCHAR", "region": "VARCHAR", "class": "VARCHAR", "is_land": "BOOLEAN",
            "is_territorial": "BOOLEAN", "names": "STRUCT(primary VARCHAR, common MAP(VARCHAR, VARCHAR))",
            "geometry": "GEOMETRY('OGC:CRS84')",
        }
        self.given_table(
            "raw_div_area_3035", ov_area_contract,
            [{
                "id": "'a_be'", "division_id": "'div_be'", "subtype": "'country'", "admin_level": "2",
                "country": "'BE'", "region": "NULL", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE",
                "names": "{'primary': 'Belgium', 'common': MAP {'fr': 'Belgique', 'nl': 'België'}}",
                "geometry": "ST_Multi(ST_GeomFromText('POLYGON((4.30 50.80, 4.40 50.80, 4.40 50.90, 4.30 50.90, 4.30 50.80))'))::GEOMETRY('OGC:CRS84')",
            }],
        )
        div_proc = OvertureDivisionStoreProcessor(self.db, dataset_bbox=[4.30, 50.80, 4.40, 50.90], active_h3_resolution=9, config=cfg)
        div_tables = {lvl: f"out_div_l{lvl}_3035" for lvl in range(1, 6)}
        div_proc.process_overture_divisions("raw_div_node_3035", "raw_div_area_3035", div_tables, "out_div_bridge_3035", "out_div_env_3035")
        div_pq = out_dir / "division_L1_3035.parquet"
        self.db.table(div_tables[1]).write_parquet(div_pq.as_posix())
        div_c3035 = ParquetContractValidator.get_overture_division_contour_contract()
        assert ParquetContractValidator.validate_file(self.db, div_pq, div_c3035, require_misc=False)
        with pytest.raises(TypeError, match=r"\[GLOBAL-ARC-36\]"):
            ParquetContractValidator.validate_file(self.db, div_pq, dict(div_c3035, geometry="GEOMETRY('OGC:CRS84')"), require_misc=False)
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-10\]"):
            ParquetContractValidator.get_overture_division_contour_contract(metric_crs="EPSG:3812")

        empty_run_dir = self.tmp_path / "empty_run_3035"
        empty_run_dir.mkdir(parents=True, exist_ok=True)
        probe = SqlProbeTool(root_dir=Path("."), config=cfg)
        for stg in ("snap_facade_entities_res12", "build_road_magnets_res12"):
            summaries, violations = probe.probe_sql_explain(stage_id=stg, run_override=str(empty_run_dir))
            assert summaries and not violations, f"EPSG:3035 sql-probe failed on {stg}: {violations}"
        rm_proc = RoadMagnetsRes12Processor(self.db, config=cfg)
        rm_proc._create_all_empty_outputs("empty_rtopo_3035", "empty_rmag_3035", "empty_divl_3035", "empty_hw_3035")
        for tbl in ("empty_rtopo_3035", "empty_rmag_3035"):
            g_types = {r[0]: r[1] for r in self.db.execute(f"DESCRIBE {tbl}").fetchall()}
            assert g_types["geometry"] == "GEOMETRY('EPSG:3035')"
