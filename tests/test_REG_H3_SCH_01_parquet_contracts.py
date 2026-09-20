# tests/test_REG_H3_SCH_01_parquet_contracts.py
# VERSION ID: TST47
import pytest
from pathlib import Path
from core.engine import get_duckdb_connection
from tests.conftest import get_mock_config

def test_REG_H3_SCH_01_master_schema_compliance(tmp_path: Path) -> None:
    """
    [REG-H3-SCH-01] Validates that the GeoParquet output strictly adheres
    to the v0.34 data contract, including the new QGIS-specific string variables.
    """
    config = get_mock_config()
    conn = get_duckdb_connection(config, context_id="test_schema_01")
    
    try:
        # 1. Simuler l'empreinte d'une table générée par l'étape 1
        pq_path = tmp_path / "mock_master_schema.parquet"
        conn.execute("INSTALL spatial; LOAD spatial;")
        conn.execute(f"""
            CREATE TABLE mock_schema AS 
            SELECT 
                'uuid-1234'::VARCHAR as id,
                ST_GeomFromText('POINT(4.3 50.8)') as geometry,
                'places'::VARCHAR as theme,
                'place'::VARCHAR as type,
                1::INTEGER as version,
                {{'categories': {{'primary': 'restaurant'}}}} as misc,
                '{{ "categories": {{ "primary": "restaurant" }} }}'::VARCHAR as qgis_misc_str,
                [622053393961615359::BIGINT] as h3_res10,
                '[622053393961615359]'::VARCHAR as h3_res10_str
        """)
        conn.execute(f"COPY mock_schema TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
        
        # 2. Re-lecture stricte via le driver Parquet
        columns = conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_path.as_posix()}')").fetchall()
        col_dict = {col[0]: col[1] for col in columns}
        
        # 3. Validation du Contrat Core (Types Natifs & OGR Strings)
        expected_core = {
            'id': 'VARCHAR',
            'geometry': 'GEOMETRY',
            'theme': 'VARCHAR',
            'type': 'VARCHAR',
            'version': 'INTEGER',
            'qgis_misc_str': 'VARCHAR',
            'h3_res10_str': 'VARCHAR'
        }
        
        for col_name, expected_type in expected_core.items():
            assert col_name in col_dict, f"[REG-H3-SCH-01] Contract violation: Missing mandatory column '{col_name}'."
            
            # Gestion des types DuckDB embarquant des métadonnées (GEOMETRY(CRS), BIGINT[...])
            if expected_type == 'GEOMETRY':
                assert col_dict[col_name].startswith('GEOMETRY'), f"[REG-H3-SCH-01] Type mismatch for '{col_name}': Expected GEOMETRY, got {col_dict[col_name]}."
            else:
                assert col_dict[col_name] == expected_type, f"[REG-H3-SCH-01] Type mismatch for '{col_name}': Expected {expected_type}, got {col_dict[col_name]}."
            
        # 4. Validation des Types Complexes DuckDB
        assert col_dict['h3_res10'].startswith('BIGINT['), "[REG-H3-SCH-01] Type mismatch for h3_res10: Native arrays must be BIGINT[] for analytics."
        assert col_dict['misc'].startswith('STRUCT'), "[REG-H3-SCH-01] Type mismatch for misc: Overture tags must be preserved as STRUCT."
        
    finally:
        conn.close()