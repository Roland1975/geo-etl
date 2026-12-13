# core/mixins/exp_build_rollups_and_gis/mixin_exp_gis_exporters.py

import json
import logging
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
import duckdb
import h3
import pyarrow as pa
import pyarrow.parquet as pq
import pyproj
import shapely
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient

from core.parquet_contracts import ParquetContractValidator

logger = logging.getLogger(__name__)

_DEFAULT_ATTRIBUTION = "Overture Maps Foundation CDLA-2.0; OpenStreetMap ODbL-1.0; Public GTFS Operators"
_SCHEMA_VERSION = "1.0.0"

ROLLUP_RESOLUTIONS: Tuple[Tuple[str, str, str, str], ...] = (
    ("res9", "h3_res9", "rollup_res9", "rollup_geo_res9"),
    ("res8", "h3_res8", "rollup_res8", "rollup_geo_res8"),
)
ROLLUP_FORMATS: Tuple[str, ...] = ("parquet", "geoparquet", "gpkg", "csv_gz")
_OGC_CRS84_JSON: Dict[str, Any] = pyproj.CRS.from_user_input("OGC:CRS84").to_json_dict()


class ExpGisExportersMixin:
    """[REG-EXP-02] [GLOBAL-ARC-10] [GLOBAL-ARC-20] [GLOBAL-ARC-36] [GLOBAL-ARC-38] [GLOBAL-ARC-43] [GLOBAL-ARC-49] [GLOBAL-ARC-50] H3 res9/res8 rollup writers (Parquet, GeoParquet 1.1.0, GPKG, CSV.gz)."""
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _build_corridor_hex_references(self: Any, canonical_root: Path, territories_cfg: Mapping[str, Any]) -> None:
        """1. Materializes corridor-wide H3 res9/res8 cell and country counts for border & partial-coverage detection."""
        spine_base = Path(canonical_root) / "pack_spine_res12"
        corr_dir = spine_base / "territory=benelux_fr_de_corridor"
        ref_slug: Optional[str] = "benelux_fr_de_corridor" if (corr_dir.is_dir() and list(corr_dir.glob("part-*.parquet"))) else None
        if ref_slug is None:
            best_rows = -1
            for slug, tcfg in territories_cfg.items():
                if not bool(tcfg["enabled"]):
                    continue
                t_dir = spine_base / f"territory={slug}"
                parts = sorted(t_dir.glob("part-*.parquet")) if t_dir.is_dir() else []
                if parts:
                    cnt = sum(int(pq.read_metadata(p.as_posix()).num_rows) for p in parts)
                    if cnt > best_rows:
                        best_rows, ref_slug = cnt, slug
        if ref_slug is None:
            self.conn.execute(
                "CREATE OR REPLACE TEMP TABLE tmp_exp_corridor_ref_r9 AS SELECT 0::BIGINT AS h3_res9, 0::BIGINT AS corridor_cells_cnt, 0::BIGINT AS corridor_countries_cnt WHERE 1=0; "
                "CREATE OR REPLACE TEMP TABLE tmp_exp_corridor_ref_r8 AS SELECT 0::BIGINT AS h3_res8, 0::BIGINT AS corridor_cells_cnt, 0::BIGINT AS corridor_countries_cnt WHERE 1=0;"
            )
            return
        ref_glob = (spine_base / f"territory={ref_slug}" / "part-*.parquet").as_posix().replace("'", "''")
        for res_col, tbl in (("h3_res9", "tmp_exp_corridor_ref_r9"), ("h3_res8", "tmp_exp_corridor_ref_r8")):
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE {tbl} AS SELECT {res_col}::BIGINT AS {res_col}, COUNT(*)::BIGINT AS corridor_cells_cnt, "
                f"COUNT(DISTINCT country_iso2) FILTER (WHERE country_iso2 IS NOT NULL AND country_iso2 <> 'UNKNOWN')::BIGINT AS corridor_countries_cnt "
                f"FROM read_parquet('{ref_glob}') GROUP BY {res_col}"
            )
        logger.info("[REG-EXP-02] Built corridor H3 res9/res8 reference tables from territory='%s'.", ref_slug)

    def _write_scalar_and_csv_rollup(
        self: Any,
        table_name: str,
        h3_col: str,
        parquet_path: Path,
        csv_gz_path: Path,
        contract: Dict[str, str],
        kv_meta: Dict[str, str],
        export_scalar_fn: Optional[Callable[..., int]] = None,
    ) -> Tuple[int, float, float]:
        """2. Exports Z-Order ZSTD scalar Parquet (with KV_METADATA, 0 WKB) and UTF-8 gzipped CSV atomically."""
        rg_size, metric_crs = int(self.config["global.parquet_row_group_size"]), str(self.config["global.metric_crs"])
        for mk, mv in kv_meta.items():
            if "(" in mv or ")" in mv:
                tagged_msg = f"[REG-EXP-02] [GLOBAL-ARC-43] Forbidden parentheses in KV_METADATA '{mk}': {mv!r}"
                logger.error(tagged_msg)
                raise ValueError(tagged_msg)
        kv_sql = ", ".join(f"{k}: '{v.replace(chr(39), chr(39) * 2)}'" for k, v in kv_meta.items())
        parquet_path.parent.mkdir(parents=True, exist_ok=True)
        csv_gz_path.parent.mkdir(parents=True, exist_ok=True)
        if export_scalar_fn is not None:
            export_scalar_fn(self.conn, table_name, parquet_path, contract)
        tmp_pq = parquet_path.parent / f".{parquet_path.stem}.tmp.{os.getpid()}.parquet"
        try:
            self.conn.execute(
                f"COPY (SELECT * FROM {table_name} ORDER BY {h3_col} ASC) "
                f"TO '{tmp_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size}, KV_METADATA {{{kv_sql}}})"
            )
            os.replace(tmp_pq, parquet_path)
        except Exception as exc:
            tmp_pq.unlink(missing_ok=True)
            tagged_msg = f"[REG-EXP-02] [GLOBAL-ARC-43] Failed writing scalar rollup Parquet {parquet_path.as_posix()}: {exc}"
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg) from exc
        ParquetContractValidator.validate_file(
            self.conn, parquet_path, contract, require_misc=False, rule_tag="[REG-EXP-02]", metric_crs=metric_crs
        )
        num_rows = int(pq.read_metadata(parquet_path.as_posix()).num_rows)
        tmp_csv = csv_gz_path.parent / f".{csv_gz_path.stem}.tmp.{os.getpid()}.csv.gz"
        try:
            self.conn.execute(
                f"COPY (SELECT * FROM {table_name} ORDER BY {h3_col} ASC) TO '{tmp_csv.as_posix()}' (FORMAT CSV, HEADER TRUE, COMPRESSION 'GZIP')"
            )
            os.replace(tmp_csv, csv_gz_path)
        except Exception as exc:
            tmp_csv.unlink(missing_ok=True)
            tagged_msg = f"[REG-EXP-02] [GLOBAL-ARC-27] Failed writing rollup CSV.gz {csv_gz_path.as_posix()}: {exc}"
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg) from exc
        return num_rows, round(parquet_path.stat().st_size / 1048576.0, 4), round(csv_gz_path.stat().st_size / 1048576.0, 4)

    def _write_geoparquet_11_and_gpkg(
        self: Any,
        table_name: str,
        h3_col: str,
        geoparquet_path: Path,
        gpkg_path: Path,
        layer_name: str,
        geo_contract: Dict[str, str],
        kv_meta: Dict[str, str],
        geom_cache: Dict[int, Tuple[bytes, float, float, float, float]],
    ) -> Tuple[int, float, float]:
        """3. Exports GeoParquet 1.1.0 (OGC:CRS84 + bbox covering + KV_METADATA) via PyArrow and OGC:CRS84 GeoPackage via GDAL."""
        rg_size, metric_crs = int(self.config["global.parquet_row_group_size"]), str(self.config["global.metric_crs"])
        geoparquet_path.parent.mkdir(parents=True, exist_ok=True)
        gpkg_path.parent.mkdir(parents=True, exist_ok=True)
        base_tbl = self.conn.execute(f"SELECT * FROM {table_name} ORDER BY {h3_col} ASC").to_arrow_table()
        h3_vals: List[int] = [int(v) for v in base_tbl[h3_col].to_pylist()]
        missing = [c for c in set(h3_vals) if c not in geom_cache]
        if missing:
            polys: List[Polygon] = []
            for cell_int in missing:
                ring = [(float(lon), float(lat)) for lat, lon in h3.cell_to_boundary(h3.int_to_str(cell_int))]
                ring.append(ring[0])
                polys.append(orient(Polygon(ring), sign=1.0))
            wkbs, bnds = shapely.to_wkb(polys, output_dimension=2, byte_order=1), shapely.bounds(polys)
            for idx, cell_int in enumerate(missing):
                geom_cache[cell_int] = (bytes(wkbs[idx]), float(bnds[idx, 0]), float(bnds[idx, 1]), float(bnds[idx, 2]), float(bnds[idx, 3]))
        wkb_list = [geom_cache[c][0] for c in h3_vals]
        xmins, ymins = [geom_cache[c][1] for c in h3_vals], [geom_cache[c][2] for c in h3_vals]
        xmaxs, ymaxs = [geom_cache[c][3] for c in h3_vals], [geom_cache[c][4] for c in h3_vals]
        bbox_arr = pa.StructArray.from_arrays(
            [pa.array(xmins, pa.float64()), pa.array(ymins, pa.float64()), pa.array(xmaxs, pa.float64()), pa.array(ymaxs, pa.float64())],
            names=["xmin", "ymin", "xmax", "ymax"],
        )
        geo_tbl = base_tbl.append_column("geometry", pa.array(wkb_list, pa.binary())).append_column("bbox", bbox_arr)
        global_bbox = [float(min(xmins)), float(min(ymins)), float(max(xmaxs)), float(max(ymaxs))] if h3_vals else [0.0, 0.0, 0.0, 0.0]
        geo_footer = {
            "version": "1.1.0",
            "primary_column": "geometry",
            "columns": {"geometry": {
                "encoding": "WKB", "geometry_types": ["Polygon"], "crs": _OGC_CRS84_JSON, "bbox": global_bbox,
                "covering": {"bbox": {"xmin": ["bbox", "xmin"], "ymin": ["bbox", "ymin"], "xmax": ["bbox", "xmax"], "ymax": ["bbox", "ymax"]}},
            }},
        }
        new_meta: Dict[bytes, bytes] = dict(geo_tbl.schema.metadata or {})
        new_meta[b"geo"] = json.dumps(geo_footer, separators=(",", ":")).encode("utf-8")
        for mk, mv in kv_meta.items():
            new_meta[mk.encode("utf-8")] = mv.encode("utf-8")
        geo_tbl = geo_tbl.replace_schema_metadata(new_meta)
        tmp_gp = geoparquet_path.parent / f".{geoparquet_path.stem}.tmp.{os.getpid()}.geoparquet"
        try:
            pq.write_table(geo_tbl, tmp_gp.as_posix(), compression="ZSTD", row_group_size=rg_size)
            os.replace(tmp_gp, geoparquet_path)
        except Exception as exc:
            tmp_gp.unlink(missing_ok=True)
            tagged_msg = f"[REG-EXP-02] [GLOBAL-ARC-43] Failed writing GeoParquet 1.1.0 {geoparquet_path.as_posix()}: {exc}"
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg) from exc
        ParquetContractValidator.validate_file(
            self.conn, geoparquet_path, geo_contract, require_misc=False, rule_tag="[REG-EXP-02]", metric_crs=metric_crs
        )
        tmp_gpkg = gpkg_path.parent / f".{gpkg_path.stem}.tmp.{os.getpid()}.gpkg"
        self.conn.register("v_exp_geo_tmp", geo_tbl)
        try:
            self.conn.execute(
                f"COPY (SELECT * EXCLUDE (geometry, bbox), ST_GeomFromWKB(geometry) AS geometry FROM v_exp_geo_tmp) "
                f"TO '{tmp_gpkg.as_posix()}' (FORMAT GDAL, DRIVER 'GPKG', LAYER_NAME '{layer_name}', SRS 'OGC:CRS84')"
            )
            for sfx in ("-wal", "-shm"):
                Path(f"{tmp_gpkg.as_posix()}{sfx}").unlink(missing_ok=True)
                Path(f"{gpkg_path.as_posix()}{sfx}").unlink(missing_ok=True)
            os.replace(tmp_gpkg, gpkg_path)
        except Exception as exc:
            tmp_gpkg.unlink(missing_ok=True)
            for sfx in ("-wal", "-shm"):
                Path(f"{tmp_gpkg.as_posix()}{sfx}").unlink(missing_ok=True)
            tagged_msg = f"[REG-EXP-02] [GLOBAL-ARC-10] Failed writing GeoPackage {gpkg_path.as_posix()}: {exc}"
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg) from exc
        finally:
            self.conn.unregister("v_exp_geo_tmp")
        return len(h3_vals), round(geoparquet_path.stat().st_size / 1048576.0, 4), round(gpkg_path.stat().st_size / 1048576.0, 4)

    def export_all_territory_rollups_and_gis(
        self: Any,
        canonical_root: Path,
        release_dir: Path,
        territories_cfg: Mapping[str, Any],
        columns_cfg: Mapping[str, Any],
        catalog_version: str,
        partial_border_threshold: float,
        export_res9_fn: Optional[Callable[..., int]] = None,
        export_res8_fn: Optional[Callable[..., int]] = None,
    ) -> List[Dict[str, Any]]:
        """4. Loops over enabled territories to materialize Res9/Res8 BI rollups and export all 4 formats (Parquet, GeoParquet 1.1, GPKG, CSV.gz)."""
        validator = ParquetContractValidator(metric_crs=str(self.config["global.metric_crs"]))
        contracts = {cid: validator.get_contract(cid) for cid in ("rollup_res9", "rollup_res8", "rollup_geo_res9", "rollup_geo_res8")}
        lic_tags = sorted({str(v["license_tag"]) for v in columns_cfg.values() if bool(v["enabled"])})
        kv_meta = {"attribution": _DEFAULT_ATTRIBUTION, "license": "+".join(lic_tags) if lic_tags else "CDLA_2_0", "schema_version": _SCHEMA_VERSION, "catalog_version": catalog_version}
        self._build_corridor_hex_references(canonical_root, territories_cfg)
        raw_sql = (Path(__file__).resolve().parents[2] / "sql" / "exp_build_rollups_and_gis" / "01_rollup_res9_res8.sql").read_text(encoding="utf-8")
        rollups_root = Path(release_dir) / "data" / "rollups"
        geom_cache: Dict[int, Tuple[bytes, float, float, float, float]] = {}
        records: List[Dict[str, Any]] = []
        pack_specs = (
            ("pack_spine_expr", "pack_spine_res12"), ("pack_local_expr", "pack_local_res12"),
            ("pack_magnets_expr", "pack_magnets_res12_pro"), ("pack_poles_expr", "pack_poles_hierarchy_res12"),
            ("pack_gtfs_expr", "pack_gtfs_tt_res12_mob"),
        )
        for slug, tcfg in territories_cfg.items():
            if not bool(tcfg["enabled"]):
                continue
            pack_exprs: Dict[str, str] = {}
            for p_key, p_id in pack_specs:
                t_dir = Path(canonical_root) / p_id / f"territory={slug}"
                if not t_dir.is_dir() or not list(t_dir.glob("part-*.parquet")):
                    tagged_msg = f"[REG-EXP-02] Missing Stage 10 canonical pack '{p_id}' for territory='{slug}' under {t_dir.as_posix()}."
                    logger.error(tagged_msg)
                    raise FileNotFoundError(tagged_msg)
                pack_exprs[p_key] = f"read_parquet('{(t_dir / 'part-*.parquet').as_posix().replace(chr(39), chr(39) * 2)}')"
            rendered = self.render_sql(
                raw_sql,
                pack_spine_expr=pack_exprs["pack_spine_expr"], pack_local_expr=pack_exprs["pack_local_expr"],
                pack_magnets_expr=pack_exprs["pack_magnets_expr"], pack_poles_expr=pack_exprs["pack_poles_expr"],
                pack_gtfs_expr=pack_exprs["pack_gtfs_expr"], out_rollup_res9="tmp_exp_rollup_res9",
                out_rollup_res8="tmp_exp_rollup_res8", partial_border_threshold=float(partial_border_threshold),
            )
            try:
                self.conn.execute(rendered)
                for res_tag, h3_col, scalar_cid, geo_cid in ROLLUP_RESOLUTIONS:
                    tbl_name = f"tmp_exp_{scalar_cid}"
                    pq_path = rollups_root / "parquet" / scalar_cid / f"territory={slug}" / f"{scalar_cid}.parquet"
                    gp_path = rollups_root / "geoparquet" / geo_cid / f"territory={slug}" / f"{geo_cid}.geoparquet"
                    gpkg_path = rollups_root / "gpkg" / f"territory={slug}" / f"{scalar_cid}.gpkg"
                    csv_path = rollups_root / "csv_gz" / f"territory={slug}" / f"{scalar_cid}.csv.gz"
                    exp_fn = export_res9_fn if res_tag == "res9" else export_res8_fn
                    pq_rows, pq_mb, csv_mb = self._write_scalar_and_csv_rollup(tbl_name, h3_col, pq_path, csv_path, contracts[scalar_cid], kv_meta, export_scalar_fn=exp_fn)
                    gp_rows, gp_mb, gpkg_mb = self._write_geoparquet_11_and_gpkg(tbl_name, h3_col, gp_path, gpkg_path, scalar_cid, contracts[geo_cid], kv_meta, geom_cache)
                    records.append({
                        "territory": slug, "res_tag": res_tag, "rows": pq_rows, "geo_rows": gp_rows,
                        "parquet_path": pq_path, "geoparquet_path": gp_path, "gpkg_path": gpkg_path, "csv_gz_path": csv_path,
                        "parquet_size_mb": pq_mb, "geoparquet_size_mb": gp_mb, "gpkg_size_mb": gpkg_mb, "csv_gz_size_mb": csv_mb,
                    })
                logger.info("[REG-EXP-02] Exported rollups+GIS for territory='%s': res9=%d, res8=%d hexes.", slug, records[-2]["rows"], records[-1]["rows"])
            finally:
                self.conn.execute("DROP TABLE IF EXISTS tmp_exp_r12_joined; DROP TABLE IF EXISTS tmp_exp_rollup_res9; DROP TABLE IF EXISTS tmp_exp_rollup_res8;")
        return records
