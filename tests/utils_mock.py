# tests/utils_mock.py
# VERSION ID: 12
import duckdb
import ast
from pathlib import Path
from typing import Dict, Any, List, Optional


class ContractMockBuilder:
    """
    [GLOBAL-ARC-17] & [GLOBAL-ARC-28] Centralized Dynamic Mock Generator.
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    """

    DEFAULT_VALUES = {
        'VARCHAR': "'dummy'",
        'INTEGER': "1",
        'BIGINT': "1::BIGINT",
        'BOOLEAN': "FALSE",
        'GEOMETRY': "ST_Multi(ST_GeomFromText('POINT(0 0)'))",
        'STRUCT': "NULL",
        'BIGINT[]': "[]::BIGINT[]",
        'VARCHAR[]': "[]::VARCHAR[]",
        'TINYINT[]': "[]::TINYINT[]"
    }

    @classmethod
    def create_table(
        cls,
        conn: duckdb.DuckDBPyConnection,
        table_name: str,
        contract: Dict[str, str],
        rows: Optional[List[Dict[str, Any]]] = None
    ) -> None:
        def infer_struct_type(d: dict) -> str:
            fields = []
            for k, v in d.items():
                if isinstance(v, float):
                    t = "DOUBLE"
                elif isinstance(v, bool):
                    t = "BOOLEAN"
                elif isinstance(v, int):
                    t = "INTEGER"
                elif isinstance(v, list):
                    t = "VARCHAR[]"
                elif isinstance(v, dict):
                    t = infer_struct_type(v)
                else:
                    t = "VARCHAR"
                fields.append(f'"{k}" {t}')
            if not fields:
                return "STRUCT(__empty BOOLEAN)"
            return f"STRUCT({', '.join(fields)})"

        clean_contract = {}
        for name, dtype in contract.items():
            if dtype == "STRUCT":
                merged_dict = {}
                if rows:
                    for row in rows:
                        if name in row and row[name] not in ("NULL", "{'__empty': true}"):
                            try:
                                val_dict = ast.literal_eval(row[name])
                                if isinstance(val_dict, dict):
                                    merged_dict.update(val_dict)
                            except Exception:
                                pass
                if merged_dict:
                    clean_contract[name] = infer_struct_type(merged_dict)
                else:
                    clean_contract[name] = "STRUCT(__empty BOOLEAN)"
            elif dtype.startswith("STRUCT"):
                clean_contract[name] = dtype.replace("primary", '"primary"')
            else:
                clean_contract[name] = dtype

        cols_def = ", ".join([f"{name} {dtype}" for name, dtype in clean_contract.items()])

        try:
            cmd = "CREATE " + f"TABLE {table_name} ({cols_def})"
            conn.execute(cmd)
        except Exception as e:
            import pytest
            pytest.fail(f"[GLOBAL-ARC-28] Blind Mock Violation! Failed to create table: {e}")

        if not rows:
            cols = []
            for col_name, col_type in contract.items():
                default_val = cls.DEFAULT_VALUES.get(col_type, "NULL")
                if col_type.startswith('STRUCT'):
                    default_val = "NULL"
                elif col_type.startswith('BIGINT['):
                    default_val = "[]::BIGINT[]"
                elif col_type.startswith('VARCHAR['):
                    default_val = "[]::VARCHAR[]"
                elif col_type.startswith('TINYINT['):
                    default_val = "[]::TINYINT[]"
                elif col_type.startswith('GEOMETRY'):
                    default_val = "ST_Multi(ST_GeomFromText('POINT(0 0)'))"

                cols.append(f"{default_val} AS {col_name}")

            sql = f"INSERT INTO {table_name} SELECT " + ", ".join(cols) + " WHERE 1=0"
            conn.execute(sql)
        else:
            selects = []
            for row in rows:
                cols = []
                if not row:
                    for col_name, col_type in contract.items():
                        cols.append(f"NULL AS {col_name}")
                else:
                    for col_name, col_type in contract.items():
                        if col_name in row:
                            val = str(row[col_name])
                        else:
                            val = cls.DEFAULT_VALUES.get(col_type, "NULL")
                            if col_type.startswith('STRUCT'):
                                val = "NULL"
                            elif col_type.startswith('BIGINT['):
                                val = "[]::BIGINT[]"
                            elif col_type.startswith('VARCHAR['):
                                val = "[]::VARCHAR[]"
                            elif col_type.startswith('TINYINT['):
                                val = "[]::TINYINT[]"
                            elif col_type.startswith('GEOMETRY'):
                                val = "ST_Multi(ST_GeomFromText('POINT(0 0)'))"

                        cols.append(f"{val} AS {col_name}")

                selects.append("SELECT " + ", ".join(cols))

            sql = f"INSERT INTO {table_name} " + "\nUNION ALL\n".join(selects)

            try:
                conn.execute(sql)
            except Exception as e:
                import pytest
                pytest.fail(f"[GLOBAL-ARC-28] Blind Mock Violation! Failed to insert data: {e}\nSQL: {sql}")


class ValhallaMockFactory:
    """
    Centralizes the repetitive setup logic for Valhalla tests (API mocking & Routing Origins tables).
    """
    @staticmethod
    def setup_mock_valhalla_response(mock_post: Any, coords: Optional[List[List[List[float]]]] = None) -> None:
        if coords is None:
            coords = [[[4.34, 50.8], [4.35, 50.8], [4.35, 50.81], [4.34, 50.81], [4.34, 50.8]]]
        mock_post.return_value.json.return_value = {
            "features": [{"geometry": {"type": "Polygon", "coordinates": coords}}]
        }
        mock_post.return_value.raise_for_status.return_value = None

    @staticmethod
    def create_mock_routing_origins(
        conn: duckdb.DuckDBPyConnection,
        table_name: str = "mock_origins",
        h3_res10: int = 613046197090779135,
        h3_res15: int = 613046197090779135,
        infra_types: str = "['primary']::VARCHAR[]"
    ) -> str:
        from core.parquet_contracts import ParquetContractValidator
        contract = ParquetContractValidator._get_contract("exec_22_build_isochrone_origins")
        rows = [{
            "origin_h3_res10": f"{h3_res10}::BIGINT",
            "centroid_h3_res15": f"{h3_res15}::BIGINT",
            "infra_types": infra_types
        }]
        ContractMockBuilder.create_table(conn, table_name, contract, rows)
        return table_name


class QAHubMockFactory:
    """
    Centralizes the heavy scaffolding required to test the UI QA Hub and GeoJSON extractors.
    [GLOBAL-ARC-47] Fully aligned with the 3-way split (Alias 25 Raw WKB, Alias 26 Flat H3, Alias 27 Smooth Hull).
    """
    @staticmethod
    def build_qa_hub_environment(conn: duckdb.DuckDBPyConnection, run_dir: Path, toi_name: str = "uccle") -> Dict[str, Path]:
        from core.parquet_contracts import ParquetContractValidator

        step_dirs = {
            "alias_15__filter_entity_store": run_dir / "alias_15__filter_entity_store",
            "alias_20__build_feature_store": run_dir / "alias_20__build_feature_store",
            "alias_25__build_isochrones": run_dir / "alias_25__build_isochrones",
            "alias_26__polyfill_isochrones": run_dir / "alias_26__polyfill_isochrones",
            "alias_27__smooth_isochrones": run_dir / "alias_27__smooth_isochrones",
            "alias_32__assemble_metrics": run_dir / "alias_32__assemble_metrics"
        }
        for d in step_dirs.values():
            d.mkdir(parents=True, exist_ok=True)

        # Metrics (Flat Scalar)
        pq_path_5 = step_dirs["alias_32__assemble_metrics"] / f"metrics_pedestrian_15m_{toi_name}.parquet"
        contract_5 = ParquetContractValidator.get_metrics_schema_contract()
        rows_5 = [{
            "origin_h3_res10": "622053393961615359::BIGINT",
            "costing": "'pedestrian'",
            "contour": "15",
            "accessible_places_count": "1",
            "accessible_transit_stops_count": "1",
            "accessible_buildings_count": "0"
        }]
        ContractMockBuilder.create_table(conn, "mock_alias_metrics", contract_5, rows_5)
        conn.execute(f"COPY mock_alias_metrics TO '{pq_path_5.as_posix()}' (FORMAT PARQUET)")

        # Alias 25 - Raw WKB Isochrones (Pedestrian 15m & Auto 5m)
        contract_25 = ParquetContractValidator.get_raw_isochrone_schema_contract()
        pq_path_25_ped = step_dirs["alias_25__build_isochrones"] / f"isochrones_pedestrian_15m_{toi_name}.parquet"
        rows_25_ped = [{
            "origin_h3_res10": "622053393961615359::BIGINT",
            "costing": "'pedestrian'",
            "contour": "15",
            "geom_valhalla": "ST_GeomFromText('POLYGON((649000 665000, 649050 665050, 649050 665000, 649000 665000))')",
            "is_island": "FALSE"
        }]
        ContractMockBuilder.create_table(conn, "mock_alias_25_ped", contract_25, rows_25_ped)
        conn.execute(f"COPY mock_alias_25_ped TO '{pq_path_25_ped.as_posix()}' (FORMAT PARQUET)")

        pq_path_25_auto = step_dirs["alias_25__build_isochrones"] / f"isochrones_auto_5m_{toi_name}.parquet"
        rows_25_auto = [{
            "origin_h3_res10": "622053393961615359::BIGINT",
            "costing": "'auto'",
            "contour": "5",
            "geom_valhalla": "ST_GeomFromText('POLYGON((649000 665000, 649050 665050, 649050 665000, 649000 665000))')",
            "is_island": "FALSE"
        }]
        ContractMockBuilder.create_table(conn, "mock_alias_25_auto", contract_25, rows_25_auto)
        conn.execute(f"COPY mock_alias_25_auto TO '{pq_path_25_auto.as_posix()}' (FORMAT PARQUET)")

        # Alias 26 - Flat H3 Coverage Matrix (Pedestrian 15m & Auto 5m)
        contract_26 = ParquetContractValidator.get_flat_h3_schema_contract()
        pq_path_26_ped = step_dirs["alias_26__polyfill_isochrones"] / f"isochrones_pedestrian_15m_{toi_name}.parquet"
        rows_26_ped = [{
            "origin_h3_res10": "622053393961615359::BIGINT",
            "costing": "'pedestrian'",
            "contour": "15",
            "isochrone_h3_cell": "622053393961615359::BIGINT",
            "parent_h3_res9": "999::BIGINT"
        }]
        ContractMockBuilder.create_table(conn, "mock_alias_26_ped", contract_26, rows_26_ped)
        conn.execute(f"COPY mock_alias_26_ped TO '{pq_path_26_ped.as_posix()}' (FORMAT PARQUET)")

        pq_path_26_auto = step_dirs["alias_26__polyfill_isochrones"] / f"isochrones_auto_5m_{toi_name}.parquet"
        rows_26_auto = [{
            "origin_h3_res10": "622053393961615359::BIGINT",
            "costing": "'auto'",
            "contour": "5",
            "isochrone_h3_cell": "622053393961615359::BIGINT",
            "parent_h3_res9": "999::BIGINT"
        }]
        ContractMockBuilder.create_table(conn, "mock_alias_26_auto", contract_26, rows_26_auto)
        conn.execute(f"COPY mock_alias_26_auto TO '{pq_path_26_auto.as_posix()}' (FORMAT PARQUET)")

        # Alias 27 - Smooth Hulls (Pedestrian 15m & Auto 5m)
        contract_27 = ParquetContractValidator.get_smooth_hull_schema_contract()
        pq_path_27_ped = step_dirs["alias_27__smooth_isochrones"] / f"isochrones_pedestrian_15m_{toi_name}.parquet"
        rows_27_ped = [{
            "origin_h3_res10": "622053393961615359::BIGINT",
            "costing": "'pedestrian'",
            "contour": "15",
            "geom_h3_hull": "ST_GeomFromText('POLYGON((649000 665000, 649050 665050, 649050 665000, 649000 665000))')"
        }]
        ContractMockBuilder.create_table(conn, "mock_alias_27_ped", contract_27, rows_27_ped)
        conn.execute(f"COPY mock_alias_27_ped TO '{pq_path_27_ped.as_posix()}' (FORMAT PARQUET)")

        pq_path_27_auto = step_dirs["alias_27__smooth_isochrones"] / f"isochrones_auto_5m_{toi_name}.parquet"
        rows_27_auto = [{
            "origin_h3_res10": "622053393961615359::BIGINT",
            "costing": "'auto'",
            "contour": "5",
            "geom_h3_hull": "ST_GeomFromText('POLYGON((649000 665000, 649050 665050, 649050 665000, 649000 665000))')"
        }]
        ContractMockBuilder.create_table(conn, "mock_alias_27_auto", contract_27, rows_27_auto)
        conn.execute(f"COPY mock_alias_27_auto TO '{pq_path_27_auto.as_posix()}' (FORMAT PARQUET)")

        # Feature Store (Vertical/Flat)
        pq_path_fs = step_dirs["alias_20__build_feature_store"] / f"feature_store_res10_{toi_name}.parquet"
        contract_fs = ParquetContractValidator.get_node_schema_contract()
        rows_fs = [
            {"h3_index": "622053393961615359::BIGINT", "entity_id": "'poi_hub_1'", "theme": "'places'", "type": "'place'"},
            {"h3_index": "622053393961615359::BIGINT", "entity_id": "'stop_hub_1'", "theme": "'transit'", "type": "'stop'"}
        ]
        ContractMockBuilder.create_table(conn, "mock_alias_fs", contract_fs, rows_fs)
        conn.execute(f"COPY mock_alias_fs TO '{pq_path_fs.as_posix()}' (FORMAT PARQUET)")

        # Filtering - Places
        pq_path_2 = step_dirs["alias_15__filter_entity_store"] / f"places_place_{toi_name}.parquet"
        contract_2 = ParquetContractValidator.get_master_schema_contract([10], include_siblings=True)
        rows_2 = [{
            "id": "'poi_hub_1'",
            "theme": "'places'",
            "type": "'place'",
            "geometry": "ST_GeomFromText('POINT(649010 665010)')",
            "misc": "{'categories': {'primary': 'bakery'}, 'names': {'primary': 'Le Pain Quotidien'}}"
        }]
        ContractMockBuilder.create_table(conn, "mock_alias_filtering_places", contract_2, rows_2)
        conn.execute(f"COPY mock_alias_filtering_places TO '{pq_path_2.as_posix()}' (FORMAT PARQUET)")

        # Filtering - Transit
        pq_path_2_t = step_dirs["alias_15__filter_entity_store"] / f"transit_stop_{toi_name}.parquet"
        contract_2_t = ParquetContractValidator.get_master_schema_contract([10], include_siblings=True)
        rows_2_t = [{
            "id": "'stop_hub_1'",
            "theme": "'transit'",
            "type": "'stop'",
            "geometry": "ST_GeomFromText('POINT(649020 665020)')",
            "misc": "{'operator': 'STIB', 'name': 'Gare Centrale'}"
        }]
        ContractMockBuilder.create_table(conn, "mock_alias_filtering_transit", contract_2_t, rows_2_t)
        conn.execute(f"COPY mock_alias_filtering_transit TO '{pq_path_2_t.as_posix()}' (FORMAT PARQUET)")

        return step_dirs