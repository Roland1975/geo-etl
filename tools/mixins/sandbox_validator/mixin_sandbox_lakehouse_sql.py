# tools/mixins/sandbox_validator/mixin_sandbox_lakehouse_sql.py

import json, os, re, shutil, subprocess
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

from tools.mixins.sandbox_validator.mixin_sandbox_portal_orchestrator import PORTAL_CLIENT_NOTEBOOKS, PORTAL_SQL_TARGETS

ALL_SANDBOX_GATES: Tuple[str, ...] = ("1a", "1b", "2", "3", "4", "5")
REQUIRED_KV_META_KEYS: Tuple[str, ...] = ("attribution", "license", "schema_version", "catalog_version")
SQL_DIALECT_TARGETS: Tuple[Tuple[str, str], ...] = (("snowflake_ddl_and_views.sql", "snowflake"), ("snowflake_usage_examples.sql", "snowflake"), ("carto_workflows_join.sql", "bigquery"), ("databricks_views_v1_v6.sql", "databricks"))
_SF_ENTERPRISE_TABLES: Tuple[str, ...] = ("PACK_MAGNETS_RES12_ENT", "PACK_GTFS_TT_RES12_FULL", "POLES_HIERARCHY_REF")
_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_QA_FILTER_RE = re.compile(r"qa_status_code\s+IN\s*\(\s*'OK'\s*,\s*'ENCLAVE_BARRIER'\s*\)", re.IGNORECASE)
_SF_INT_H3_RE = re.compile(r"H3_LATLNG_TO_CELL\s*\(\s*[^,)]*lat[^,)]*,\s*[^,)]*l(?:ng|on)[^,)]*,\s*12\s*\)\s*=\s*\w+\.h3_res12\b", re.IGNORECASE)
_SF_HEX_H3_RE = re.compile(r"H3_LATLNG_TO_CELL_STRING\s*\(\s*[^,)]*lat[^,)]*,\s*[^,)]*l(?:ng|on)[^,)]*,\s*12\s*\)\s*\)?\s*=\s*\w+\.h3_res12_hex\b", re.IGNORECASE)
_BQ_H3_RE = re.compile(r"CARTODB\.H3_FROMGEOGPOINT\s*\(\s*ST_GEOGPOINT\s*\(\s*[^,)]*lon[^,)]*,\s*[^,)]*lat[^,)]*\)\s*,\s*12\s*\)", re.IGNORECASE)
_BQ_BAD_ORDER_RE = re.compile(r"ST_GEOGPOINT\s*\(\s*[^,)]*lat[^,)]*,\s*[^,)]*lon[^,)]*\)", re.IGNORECASE)
_ZORDER_KEYS: Tuple[str, ...] = ("h3_res12", "pole_id", "h3_res9", "h3_res8")


class SandboxLakehouseSqlMixin:
    """[REG-EXP-04] [GLOBAL-ARC-10] [GLOBAL-ARC-27] Gates 1a/1b (Arrow/Z-Order/PySpark/Delta/PyIceberg), Gate 2 (sqlglot H3 AST) and Gate 3 (nbconvert)."""

    @classmethod
    def validate_arrow_types_zorder_and_metadata(cls: Any, release_dir: Path, manifest: Mapping[str, Any], portal: Optional[str] = None) -> Dict[str, Any]:
        """Gate 1a: Enforces 0 uint*/int8/int16 recursively, ascending Z-Order across all row-groups, 4 KV keys and manifest num_rows parity."""
        manifest_rows = {str(e["path"]): int(e["num_rows"]) for e in manifest["files"] if "num_rows" in e}
        base_dir = (Path(release_dir) / portal) if portal is not None else Path(release_dir)
        errs = [f"missing_manifest_file:{r}" for r in sorted(manifest_rows) if not (base_dir / r).resolve().is_file()]
        if portal is not None:
            targets = [(r, (base_dir / r).resolve()) for r in sorted(manifest_rows) if (base_dir / r).resolve().is_file()]
        else:
            pq_files = sorted(list((Path(release_dir) / "data").rglob("*.parquet")) + list((Path(release_dir) / "data").rglob("*.geoparquet")))
            targets = [(p.relative_to(release_dir).as_posix(), p) for p in pq_files]
        if not targets and not errs:
            raise ValueError(f"[REG-EXP-04] Gate 1a failed: no Parquet/GeoParquet files for portal '{portal or 'root'}'.")
        keys_seen, total_rows = set(), 0
        for rel, pq_p in targets:
            pf = pq.ParquetFile(pq_p.as_posix())
            md, schema = pf.metadata, pf.schema_arrow
            total_rows += int(md.num_rows)
            stack: List[Tuple[str, pa.DataType]] = [(f.name, f.type) for f in schema]
            while stack:
                fpath, dt = stack.pop()
                if pa.types.is_unsigned_integer(dt) or pa.types.is_int8(dt) or pa.types.is_int16(dt):
                    errs.append(f"banned_type:{rel}:{fpath}:{dt}")
                elif pa.types.is_struct(dt):
                    stack.extend((f"{fpath}.{dt[i].name}", dt[i].type) for i in range(dt.num_fields))
                elif pa.types.is_list(dt) or pa.types.is_large_list(dt):
                    stack.append((f"{fpath}[]", dt.value_type))
                elif pa.types.is_map(dt):
                    stack.extend([(f"{fpath}.key", dt.key_type), (f"{fpath}.item", dt.item_type)])
            raw_kv = {k.decode("utf-8", "replace"): v.decode("utf-8", "replace") for k, v in (md.metadata or {}).items()}
            miss_kv = [k for k in REQUIRED_KV_META_KEYS if not raw_kv.get(k, "").strip()]
            if miss_kv:
                errs.append(f"missing_kv:{rel}:{miss_kv}")
            if rel in manifest_rows and int(md.num_rows) != manifest_rows[rel]:
                errs.append(f"row_parity:{rel}:actual={md.num_rows}!=manifest={manifest_rows[rel]}")
            z_key = next((k for k in _ZORDER_KEYS if k in schema.names), None)
            if z_key is None:
                errs.append(f"missing_zorder_key:{rel}"); continue
            keys_seen.add(z_key)
            if int(md.num_rows) > 0:
                col_idx, prev_max = schema.names.index(z_key), None
                for rg in range(int(md.num_row_groups)):
                    stats = md.row_group(rg).column(col_idx).statistics
                    if stats is None or not stats.has_min_max:
                        errs.append(f"missing_rg_stats:{rel}:rg{rg}")
                    else:
                        if prev_max is not None and stats.min < prev_max:
                            errs.append(f"zorder_rg_break:{rel}:rg{rg}:{stats.min}<{prev_max}")
                        prev_max = stats.max
                    if int(md.num_rows) <= 200000 or rg in (0, int(md.num_row_groups) - 1):
                        vals = pf.read_row_group(rg, columns=[z_key]).column(0).to_pylist()
                        if any(vals[i] < vals[i - 1] for i in range(1, len(vals))):
                            errs.append(f"zorder_intra_rg_break:{rel}:rg{rg}")
        if errs:
            raise ValueError(f"[REG-EXP-04] Gate 1a Arrow/Z-Order/KV validation failed ({len(errs)} issues): {errs[:8]}")
        return {"status": "PASS", "files_checked": len(targets), "total_rows": total_rows, "zorder_keys": sorted(keys_seen)}

    @classmethod
    def validate_pyspark_delta_and_iceberg(cls: Any, release_dir: Path, out_dir: Path, manifest: Mapping[str, Any], sample_only: bool = False, portal: Optional[str] = None) -> Dict[str, Any]:
        """Gate 1b: Portal-scoped offline PySpark/Delta Lake ZSTD (databricks) & PyIceberg SQLite catalog (snowflake)."""
        run_delta, run_ice = portal in (None, "databricks"), portal in (None, "snowflake")
        if not run_delta and not run_ice:
            return {"status": "SKIPPED", "reason": f"Portal '{portal}' does not require Delta Lake or Apache Iceberg"}
        base_dir = (Path(release_dir) / portal) if portal is not None else Path(release_dir)
        manifest_rows = {(base_dir / str(e["path"])).resolve(): int(e["num_rows"]) for e in manifest["files"] if "num_rows" in e}
        all_pqs = sorted(p for p in manifest_rows if p.suffix == ".parquet" and p.is_file()) if portal is not None else sorted((Path(release_dir) / "data").rglob("*.parquet"))
        if not all_pqs:
            raise ValueError(f"[REG-EXP-04] Gate 1b failed: no Parquet files for portal '{portal or 'root'}'.")
        delta_tables, delta_rows, ice_schemas, ice_rows = 0, 0, 0, 0
        if run_delta:
            try:
                from delta import DeltaTable, configure_spark_with_delta_pip
                from pyspark.sql import SparkSession
                from pyspark.sql.types import ByteType, ShortType
            except ImportError as exc:
                raise RuntimeError(f"[REG-EXP-04] Missing sandbox PySpark/Delta dependencies: {exc}") from exc
            builder = SparkSession.builder.appName("geo_sandbox_validator").master("local[2]").config("spark.ui.enabled", "false").config("spark.driver.bindAddress", "127.0.0.1").config("spark.driver.host", "127.0.0.1").config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension").config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")
            jars_dir = Path(os.environ.get("SPARK_JARS_DIR", "/opt/spark-jars"))
            local_jars = sorted(jars_dir.glob("*.jar")) if jars_dir.is_dir() else []
            spark = builder.config("spark.jars", ",".join(j.as_posix() for j in local_jars)).getOrCreate() if local_jars else configure_spark_with_delta_pip(builder).getOrCreate()
            by_pack: Dict[str, Dict[Path, List[Path]]] = {}
            for p in (x for x in all_pqs if "canonical" in x.parts and x.parent.name.startswith("territory=")):
                by_pack.setdefault(p.parent.parent.name, {}).setdefault(p.parent, []).append(p)
            try:
                for pack_name, terr_map in sorted(by_pack.items()):
                    for td in ([t for t in sorted(terr_map) if t.name.startswith("territory=sample_")] or sorted(terr_map)[:1] if sample_only else sorted(terr_map)):
                        df = spark.read.parquet(td.as_posix())
                        if [f.name for f in df.schema.fields if isinstance(f.dataType, (ByteType, ShortType))]:
                            raise ValueError(f"[REG-EXP-04] Gate 1b forbidden ByteType/ShortType in {pack_name}/{td.name}.")
                        d_out = Path(out_dir) / "delta" / pack_name / td.name
                        df.write.format("delta").option("compression", "zstd").option("delta.minReaderVersion", "1").option("delta.minWriterVersion", "2").mode("overwrite").save(d_out.as_posix())
                        if not DeltaTable.isDeltaTable(spark, d_out.as_posix()) or not (d_out / "_delta_log").is_dir():
                            raise RuntimeError(f"[REG-EXP-04] Gate 1b DeltaTable verification failed for {d_out.as_posix()}.")
                        cnt, exp_cnt = int(spark.read.format("delta").load(d_out.as_posix()).count()), sum(manifest_rows.get(p.resolve(), int(pq.read_metadata(p.as_posix()).num_rows)) for p in sorted(terr_map[td]))
                        if cnt != exp_cnt:
                            raise ValueError(f"[REG-EXP-04] Gate 1b Delta row mismatch on {pack_name}/{td.name}: {cnt} != {exp_cnt}")
                        delta_tables, delta_rows = delta_tables + 1, delta_rows + cnt
            finally:
                spark.stop()
        if run_ice:
            try:
                from pyiceberg.catalog.sql import SqlCatalog
                from pyiceberg.io.pyarrow import pyarrow_to_schema
            except ImportError as exc:
                raise RuntimeError(f"[REG-EXP-04] Missing sandbox PyIceberg dependency: {exc}") from exc
            for pq_p in all_pqs:
                pyarrow_to_schema(pa.schema([f.with_metadata({**(f.metadata or {}), b"PARQUET:field_id": str(i).encode()}) for i, f in enumerate(pq.read_schema(pq_p.as_posix()), 1)]))
            ice_schemas, sample_pq, ice_dir = len(all_pqs), next((p for p in all_pqs if "pack_spine_res12" in p.parts and "sample_" in p.parent.name), all_pqs[0]), Path(out_dir) / "iceberg"
            shutil.rmtree(ice_dir, ignore_errors=True); ice_dir.mkdir(parents=True, exist_ok=True)
            cat = SqlCatalog("sandbox_local", uri=f"sqlite:///{(ice_dir / 'catalog.db').as_posix()}", warehouse=f"file://{(ice_dir / 'warehouse').as_posix()}")
            cat.create_namespace_if_not_exists("geo_sandbox"); sample_tbl = pq.read_table(sample_pq.as_posix()).slice(0, 50)
            ice_tbl = cat.create_table("geo_sandbox.sample_pack_spine", schema=pyarrow_to_schema(pa.schema([f.with_metadata({**(f.metadata or {}), b"PARQUET:field_id": str(i).encode()}) for i, f in enumerate(sample_tbl.schema, 1)])))
            ice_tbl.append(sample_tbl); ice_rows = len(ice_tbl.scan().to_arrow())
            if ice_rows != len(sample_tbl):
                raise ValueError(f"[REG-EXP-04] Gate 1b PyIceberg sample row mismatch: {ice_rows} != {len(sample_tbl)}")
        return {"status": "PASS", "iceberg_schemas_checked": ice_schemas, "delta_tables_verified": delta_tables, "delta_rows_verified": delta_rows, "iceberg_table_rows": ice_rows}

    @classmethod
    def validate_sql_dialects_and_h3_ast(cls: Any, release_dir: Path, portal: Optional[str] = None) -> Dict[str, Any]:
        """Gate 2: Strict sqlglot parsing for snowflake/bigquery/databricks plus H3 signature, Enterprise DDL, SECURE VIEW and qa_status_code."""
        targets = PORTAL_SQL_TARGETS[portal] if portal is not None else SQL_DIALECT_TARGETS
        sql_dir = (Path(release_dir) / portal / "sql") if portal is not None else (Path(release_dir) / "sql")
        if portal is not None and not targets:
            if sql_dir.is_dir() and list(sql_dir.glob("*.sql")):
                raise ValueError(f"[REG-EXP-04] Gate 2 forbidden SQL scripts found under '{portal}/sql/'.")
            return {"status": "SKIPPED", "reason": f"Portal '{portal}' ships zero SQL scripts", "files_parsed": 0, "statements_by_file": {}}
        try:
            import sqlglot
            from sqlglot.errors import ErrorLevel
        except ImportError as exc:
            raise RuntimeError(f"[REG-EXP-04] Missing sandbox SQL dependency (sqlglot): {exc}") from exc
        counts: Dict[str, int] = {}
        for fname, dialect in targets:
            fpath = sql_dir / fname
            if not fpath.is_file():
                raise FileNotFoundError(f"[REG-EXP-04] Gate 2 missing SQL script: {fpath.as_posix()}")
            raw = fpath.read_text(encoding="utf-8")
            if _BANNED_CRS_RE.search(raw):
                raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Gate 2 banned legacy CRS in {fname}.")
            try:
                parsed = [s for s in sqlglot.parse(raw, read=dialect, error_level=ErrorLevel.RAISE) if s is not None]
            except Exception as exc:
                raise ValueError(f"[REG-EXP-04] Gate 2 sqlglot parse error in {fname} ({dialect}): {exc}") from exc
            if not parsed or not _QA_FILTER_RE.search(raw):
                raise ValueError(f"[REG-EXP-04] Gate 2 empty AST or missing qa_status_code IN ('OK', 'ENCLAVE_BARRIER') in {fname}.")
            counts[fname], up = len(parsed), raw.upper()
            if fname == "snowflake_ddl_and_views.sql" and ("CREATE EXTERNAL TABLE" in up or "SECURE VIEW" not in up or any(t not in up for t in _SF_ENTERPRISE_TABLES)):
                raise ValueError("[REG-EXP-04] Gate 2 Snowflake DDL must forbid CREATE EXTERNAL TABLE, require SECURE VIEW and declare Enterprise tables.")
            if fname == "snowflake_usage_examples.sql" and (not _SF_INT_H3_RE.search(raw) or not _SF_HEX_H3_RE.search(raw)):
                raise ValueError("[REG-EXP-04] Gate 2 Snowflake H3 join requires H3_LATLNG_TO_CELL(...,12)=h3_res12 and H3_LATLNG_TO_CELL_STRING(...,12)=h3_res12_hex.")
            if fname == "carto_workflows_join.sql" and (_BQ_BAD_ORDER_RE.search(raw) or not _BQ_H3_RE.search(raw)):
                raise ValueError("[REG-EXP-04] Gate 2 BigQuery CARTO SQL requires CARTODB.H3_FROMGEOGPOINT(ST_GEOGPOINT(lon, lat), 12).")
            if fname == "databricks_views_v1_v6.sql" and len(parsed) < 6:
                raise ValueError(f"[REG-EXP-04] Gate 2 Databricks views expected >= 6 statements, got {len(parsed)}.")
        return {"status": "PASS", "files_parsed": len(counts), "statements_by_file": counts}

    @classmethod
    def validate_notebooks_headless(cls: Any, release_dir: Path, out_dir: Path, timeout_sec: int = 180, portal: Optional[str] = None, notebook_paths: Optional[Sequence[Path]] = None) -> Dict[str, Any]:
        """Gate 3: Executes client or internal QA notebooks headless via jupyter nbconvert with 0 error outputs & 100% executed code cells."""
        if notebook_paths is not None:
            nb_list = [Path(p) for p in notebook_paths]
        elif portal is not None:
            nb_names, nb_dir = PORTAL_CLIENT_NOTEBOOKS[portal], Path(release_dir) / portal / "notebooks"
            if not nb_names:
                if nb_dir.is_dir() and list(nb_dir.glob("*.ipynb")):
                    raise ValueError(f"[REG-EXP-04] Gate 3 forbidden client notebooks found under '{portal}/notebooks/'.")
                return {"status": "SKIPPED", "reason": f"Portal '{portal}' ships zero client notebooks", "notebooks_executed": [], "code_cells_executed": 0}
            nb_list = [nb_dir / n for n in nb_names]
        else:
            nb_list = [Path(release_dir) / "notebooks" / n for n in ("quickstart_databricks.ipynb", "executive_demo.ipynb")]
        exec_dir = Path(out_dir) / "executed_notebooks"
        exec_dir.mkdir(parents=True, exist_ok=True)
        total_cells, executed = 0, []  # type: Tuple[int, List[str]]
        for nb_path in nb_list:
            if not nb_path.is_file():
                raise FileNotFoundError(f"[REG-EXP-04] Gate 3 missing notebook: {nb_path.as_posix()}")
            proc = subprocess.run(["jupyter", "nbconvert", "--to", "notebook", "--execute", f"--ExecutePreprocessor.timeout={int(timeout_sec)}", "--ExecutePreprocessor.kernel_name=python3", "--output-dir", exec_dir.as_posix(), nb_path.as_posix()], cwd=nb_path.parent.as_posix(), capture_output=True, text=True, check=False)
            if proc.returncode != 0 or not (exec_dir / nb_path.name).is_file():
                raise RuntimeError(f"[REG-EXP-04] Gate 3 nbconvert failed for {nb_path.name} (rc={proc.returncode}): {proc.stderr[-300:]}")
            code_cells = [c for c in json.loads((exec_dir / nb_path.name).read_text(encoding="utf-8")).get("cells", []) if c.get("cell_type") == "code"]
            if not code_cells or any(c.get("execution_count") is None for c in code_cells):
                raise ValueError(f"[REG-EXP-04] Gate 3 notebook {nb_path.name} has 0 or unexecuted code cells.")
            if any(o.get("output_type") == "error" or "ename" in o or "traceback" in o for c in code_cells for o in c.get("outputs", [])):
                raise RuntimeError(f"[REG-EXP-04] Gate 3 error output detected in {nb_path.name}.")
            total_cells += len(code_cells); executed.append(nb_path.name)
        return {"status": "PASS", "notebooks_executed": executed, "code_cells_executed": total_cells}
