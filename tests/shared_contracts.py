# tests/shared_contracts.py
import pytest
import concurrent.futures
import duckdb

class GeometryContractMixin:
    """
    [GLOBAL-ARC-10] Generic class guaranteeing all processors share the same 
    geometric tolerance and rejection logic.
    """
    def get_processor(self, memory_db):
        raise NotImplementedError()

    def create_mock_mixed_geom_table(self, conn, table_name="mock_mixed_geom_contract"):
        conn.execute(f"""
            CREATE OR REPLACE TEMP TABLE {table_name} AS 
            SELECT 1 AS id, ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))') AS geom
            UNION ALL
            SELECT 2 AS id, ST_GeomFromText('POINT(0 0)') AS geom
            UNION ALL
            SELECT 3 AS id, ST_GeomFromText('LINESTRING(0 0, 1 1)') AS geom
        """)
        return table_name

    def test_strict_geometry_rejection(self, memory_db):
        processor = self.get_processor(memory_db)
        table_name = self.create_mock_mixed_geom_table(memory_db)
        
        # [GLOBAL-ARC-17] Validates that the processor explicitly raises the tagged contract violation
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-10\]"):
            processor.enforce_strict_multipart_geometry(table_name, "geom", "MULTIPOLYGON")

    def test_mixed_geometry_tolerance(self, memory_db):
        processor = self.get_processor(memory_db)
        table_name = self.create_mock_mixed_geom_table(memory_db)
        try:
            processor.enforce_strict_multipart_geometry(table_name, "geom", "GEOMETRY")
        except ValueError:
            # [GLOBAL-ARC-17] Tagged assertion failure
            pytest.fail("[GLOBAL-ARC-10] Contract Violation: The 'GEOMETRY' contract improperly rejected mixed geometries (Domino Effect detected).")


class MultithreadContractMixin:
    """
    [GLOBAL-ARC-11] Generic class guaranteeing DuckDB connection isolation 
    during multithreaded execution to prevent Catalog Race Conditions.
    """
    def get_multithread_tasks(self):
        """Returns the list of arguments to pass to concurrent workers."""
        raise NotImplementedError()

    def execute_multithread_worker(self, config, task):
        """Defines the isolated atomic behavior of a thread for the tested step."""
        raise NotImplementedError()

    def test_multithread_isolation(self):
        config = {"engine.mode": "memory"}
        tasks = self.get_multithread_tasks()
        
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
            futures = [executor.submit(self.execute_multithread_worker, config, task) for task in tasks]
            for future in concurrent.futures.as_completed(futures):
                # [GLOBAL-ARC-17] Tagged assertion failure
                assert future.result() >= 0, "[GLOBAL-ARC-11] Isolation Violation: A Catalog or Binder exception was raised during concurrent execution (Race Condition detected)."


class BlobHydrationContractMixin:
    """
    [GLOBAL-ARC-13] Generic class ensuring processors dynamically hydrate binary BLOBs 
    to GEOMETRY prior to spatial operations.
    """
    def get_blob_mock_table(self, conn):
        """Returns the name of a table containing BLOB geometry columns."""
        raise NotImplementedError()

    def execute_blob_processing(self, processor, table_name):
        """Executes the processor logic against the BLOB table."""
        raise NotImplementedError()

    def test_blob_hydration_resilience(self, memory_db):
        processor = self.get_processor(memory_db)
        table_name = self.get_blob_mock_table(memory_db)
        try:
            self.execute_blob_processing(processor, table_name)
        except duckdb.BinderException as e:
            # [GLOBAL-ARC-17] Tagged assertion failure
            pytest.fail(f"[GLOBAL-ARC-13] Introspection Violation: Processor failed to dynamically hydrate BLOB geometry natively. Caught: {e}")