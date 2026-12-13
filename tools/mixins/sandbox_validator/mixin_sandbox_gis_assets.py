# tools/mixins/sandbox_validator/mixin_sandbox_gis_assets.py

import csv
import gzip
import json
from pathlib import Path
import re
import subprocess
from typing import Any, Dict, List, Tuple
import pyarrow.parquet as pq

EXPECTED_ASSET_SVGS: Tuple[str, ...] = (
    "01_architecture_h3_res12.svg",
    "02_crossborder_proof_benelux.svg",
    "03_multimodal_gtfs_13_ops.svg",
    "04_urban_micro_granularity.svg",
    "05_territory_coverage_map.svg",
    "06_build_vs_buy_roi.svg",
)
_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_ROLLUP_AGG_SUFFIXES: Tuple[str, ...] = ("_sum", "_avg", "_med")


class SandboxGisAssetsMixin:
    """[REG-EXP-04] [GLOBAL-ARC-10] [GLOBAL-ARC-27] Manifest loader, Gate 4 (GeoParquet 1.1 / GPKG / CSV.gz) and Gate 5 (SVG -> PNG 1600x900)."""

    @classmethod
    def load_release_manifest(cls: Any, release_dir: Path) -> Dict[str, Any]:
        """Loads and validates manifests/release_manifest.json enforcing OGC:CRS84 and file inventory integrity."""
        mf_path = Path(release_dir) / "manifests" / "release_manifest.json"
        if not mf_path.is_file():
            raise FileNotFoundError(f"[REG-EXP-04] Missing release manifest: {mf_path.as_posix()}")
        raw = mf_path.read_text(encoding="utf-8")
        if _BANNED_CRS_RE.search(raw):
            raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Banned legacy CRS found in {mf_path.as_posix()}.")
        data = json.loads(raw)
        req_keys = ("catalog_version", "crs", "files", "files_count")
        missing = [k for k in req_keys if k not in data]
        if missing:
            raise KeyError(f"[REG-EXP-04] Missing required keys in release_manifest.json: {missing}")
        if str(data["crs"]) != "OGC:CRS84":
            raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Invalid manifest CRS '{data['crs']}', expected 'OGC:CRS84'.")
        if not isinstance(data["files"], list) or int(data["files_count"]) != len(data["files"]) or len(data["files"]) == 0:
            raise ValueError(f"[REG-EXP-04] Manifest files_count={data['files_count']} inconsistent with files len={len(data['files'])}.")
        return dict(data)

    @classmethod
    def validate_geoparquet_11(cls: Any, release_dir: Path) -> Dict[str, Any]:
        """Gate 4a: Validates GeoParquet 1.1.0 footer ('geo', OGC:CRS84, bbox, covering), geopandas load, valid geometries and scalar row parity."""
        try:
            import geopandas as gpd
        except ImportError as exc:
            raise RuntimeError(f"[REG-EXP-04] Missing geopandas dependency for Gate 4a: {exc}") from exc
        gpq_root = Path(release_dir) / "data" / "rollups" / "geoparquet"
        gpq_files = sorted(gpq_root.rglob("*.geoparquet")) if gpq_root.is_dir() else []
        if not gpq_files:
            raise ValueError(f"[REG-EXP-04] Gate 4a failed: no .geoparquet files under {gpq_root.as_posix()}.")
        total_rows = 0
        for gpq in gpq_files:
            rel = gpq.relative_to(release_dir).as_posix()
            md = pq.ParquetFile(gpq.as_posix()).metadata
            kv = md.metadata or {}
            if b"geo" not in kv:
                raise ValueError(f"[REG-EXP-04] Gate 4a missing 'geo' footer metadata in {rel}.")
            geo_raw = kv[b"geo"].decode("utf-8")
            if _BANNED_CRS_RE.search(geo_raw):
                raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Gate 4a banned CRS in GeoParquet footer {rel}.")
            geo = json.loads(geo_raw)
            gcol = geo.get("columns", {}).get("geometry", {})
            crs_id = gcol.get("crs", {}).get("id", {})
            if geo.get("version") != "1.1.0" or geo.get("primary_column") != "geometry":
                raise ValueError(f"[REG-EXP-04] Gate 4a invalid GeoParquet version/primary_column in {rel}: {geo.get('version')}/{geo.get('primary_column')}")
            if crs_id != {"authority": "OGC", "code": "CRS84"} or not gcol.get("bbox") or "bbox" not in gcol.get("covering", {}):
                raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Gate 4a invalid CRS/bbox/covering in {rel}: crs_id={crs_id}")
            gdf = gpd.read_parquet(gpq.as_posix())
            if len(gdf) != int(md.num_rows) or int(gdf.geometry.isna().sum()) > 0 or not bool(gdf.geometry.is_valid.all()):
                raise ValueError(f"[REG-EXP-04] Gate 4a invalid/null geometry or row mismatch in {rel}.")
            scalar_stem = gpq.stem.replace("rollup_geo_", "rollup_")
            scalar_pq = Path(release_dir) / "data" / "rollups" / "parquet" / scalar_stem / gpq.parent.name / f"{scalar_stem}.parquet"
            if not scalar_pq.is_file():
                raise FileNotFoundError(f"[REG-EXP-04] Gate 4a missing scalar rollup counterpart: {scalar_pq.as_posix()}")
            exp_rows = int(pq.read_metadata(scalar_pq.as_posix()).num_rows)
            if len(gdf) != exp_rows:
                raise ValueError(f"[REG-EXP-04] Gate 4a GeoParquet row parity failed for {rel}: {len(gdf)} != {exp_rows}")
            total_rows += len(gdf)
        return {"status": "PASS", "geoparquet_files": len(gpq_files), "total_rows": total_rows}

    @classmethod
    def validate_gpkg_and_csv_gz(cls: Any, release_dir: Path) -> Dict[str, Any]:
        """Gate 4b: Validates GPKG OGC:CRS84/rows via pyogrio and UTF-8 .csv.gz header/row parity + DATA_DICTIONARY.csv coverage."""
        try:
            import pyogrio
            import pyproj
        except ImportError as exc:
            raise RuntimeError(f"[REG-EXP-04] Missing pyogrio/pyproj dependency for Gate 4b: {exc}") from exc
        dd_path = Path(release_dir) / "docs" / "DATA_DICTIONARY.csv"
        if not dd_path.is_file():
            raise FileNotFoundError(f"[REG-EXP-04] Gate 4b missing DATA_DICTIONARY.csv: {dd_path.as_posix()}")
        with dd_path.open("r", encoding="utf-8", newline="") as fh:
            dict_cols = {str(r["col_name"]).strip() for r in csv.DictReader(fh) if r.get("col_name")}
        if not dict_cols:
            raise ValueError(f"[REG-EXP-04] Gate 4b empty DATA_DICTIONARY.csv at {dd_path.as_posix()}.")
        crs84 = pyproj.CRS.from_user_input("OGC:CRS84")
        gpkg_root = Path(release_dir) / "data" / "rollups" / "gpkg"
        gpkg_files = sorted(gpkg_root.rglob("*.gpkg")) if gpkg_root.is_dir() else []
        if not gpkg_files:
            raise ValueError(f"[REG-EXP-04] Gate 4b failed: no .gpkg files under {gpkg_root.as_posix()}.")
        gpkg_rows = 0
        for gp in gpkg_files:
            rel = gp.relative_to(release_dir).as_posix()
            gdf = pyogrio.read_dataframe(gp.as_posix())
            if gdf.crs is None or not gdf.crs.equals(crs84) or gdf.crs.to_authority() != ("OGC", "CRS84"):
                raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Gate 4b invalid GPKG CRS in {rel}: {gdf.crs}")
            axis_dirs = [ax.direction.lower() for ax in gdf.crs.axis_info]
            if axis_dirs != ["east", "north"]:
                raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Gate 4b invalid GPKG axis order in {rel}: {axis_dirs}")
            scalar_pq = Path(release_dir) / "data" / "rollups" / "parquet" / gp.stem / gp.parent.name / f"{gp.stem}.parquet"
            if not scalar_pq.is_file() or len(gdf) != int(pq.read_metadata(scalar_pq.as_posix()).num_rows):
                raise ValueError(f"[REG-EXP-04] Gate 4b GPKG row parity mismatch for {rel}.")
            gpkg_rows += len(gdf)
        csv_root = Path(release_dir) / "data" / "rollups" / "csv_gz"
        csv_files = sorted(csv_root.rglob("*.csv.gz")) if csv_root.is_dir() else []
        if not csv_files:
            raise ValueError(f"[REG-EXP-04] Gate 4b failed: no .csv.gz files under {csv_root.as_posix()}.")
        csv_rows = 0
        for cp in csv_files:
            rel = cp.relative_to(release_dir).as_posix()
            stem = cp.name[:-7]
            scalar_pq = Path(release_dir) / "data" / "rollups" / "parquet" / stem / cp.parent.name / f"{stem}.parquet"
            if not scalar_pq.is_file():
                raise FileNotFoundError(f"[REG-EXP-04] Gate 4b missing scalar Parquet for {rel}: {scalar_pq.as_posix()}")
            exp_cols = pq.read_schema(scalar_pq.as_posix()).names
            exp_rows = int(pq.read_metadata(scalar_pq.as_posix()).num_rows)
            with gzip.open(cp, "rt", encoding="utf-8", newline="") as gfh:
                reader = csv.reader(gfh)
                header = next(reader, None)
                row_cnt = sum(1 for _ in reader)
            if header is None or header != exp_cols:
                raise ValueError(f"[REG-EXP-04] Gate 4b CSV header mismatch for {rel}.")
            if row_cnt != exp_rows:
                raise ValueError(f"[REG-EXP-04] Gate 4b CSV row count mismatch for {rel}: {row_cnt} != {exp_rows}")
            unknown = [c for c in header if c not in dict_cols and not any(c.endswith(sfx) and c[:-len(sfx)] in dict_cols for sfx in _ROLLUP_AGG_SUFFIXES)]
            if unknown:
                raise ValueError(f"[REG-EXP-04] Gate 4b CSV columns absent from DATA_DICTIONARY.csv in {rel}: {unknown}")
            csv_rows += row_cnt
        return {"status": "PASS", "gpkg_files": len(gpkg_files), "csv_gz_files": len(csv_files), "gpkg_rows": gpkg_rows, "csv_rows": csv_rows}

    @classmethod
    def rasterize_and_validate_svg_assets(
        cls: Any,
        release_dir: Path,
        out_dir: Path,
        max_png_bytes: int = 512000,
        min_stddev: float = 5.0,
    ) -> Dict[str, Any]:
        """Gate 5: Rasterizes the 6 assets/*.svg to 1600x900 PNGs and enforces mode, stddev > 5.0 and size < 500 KB (with 256-color quantize fallback)."""
        try:
            from PIL import Image, ImageStat
        except ImportError as exc:
            raise RuntimeError(f"[REG-EXP-04] Missing Pillow dependency for Gate 5: {exc}") from exc
        try:
            import cairosvg
        except ImportError:
            cairosvg = None
        assets_dir = Path(release_dir) / "assets"
        png_dir = Path(out_dir) / "assets"
        png_dir.mkdir(parents=True, exist_ok=True)
        assets_meta: List[Dict[str, Any]] = []
        for svg_name in EXPECTED_ASSET_SVGS:
            svg_p = assets_dir / svg_name
            if not svg_p.is_file():
                raise FileNotFoundError(f"[REG-EXP-04] Gate 5 missing asset SVG: {svg_p.as_posix()}")
            png_p = png_dir / f"{svg_p.stem}.png"
            if cairosvg is not None:
                cairosvg.svg2png(url=svg_p.as_posix(), write_to=png_p.as_posix(), output_width=1600, output_height=900)
            else:
                proc = subprocess.run(["rsvg-convert", "-w", "1600", "-h", "900", "-o", png_p.as_posix(), svg_p.as_posix()], capture_output=True, text=True, check=False)
                if proc.returncode != 0:
                    raise RuntimeError(f"[REG-EXP-04] Gate 5 SVG rasterization failed for {svg_name}: {proc.stderr[-300:]}")
            with Image.open(png_p) as img:
                size, mode = tuple(img.size), str(img.mode)
                max_std = float(max(ImageStat.Stat(img.convert("RGB")).stddev))
                if size != (1600, 900) or mode not in ("RGB", "RGBA", "P"):
                    raise ValueError(f"[REG-EXP-04] Gate 5 invalid PNG dimensions/mode for {svg_name}: size={size}, mode={mode}")
                if max_std <= float(min_stddev):
                    raise ValueError(f"[REG-EXP-04] Gate 5 monotone/blank PNG render for {svg_name}: stddev={max_std:.3f} <= {min_stddev}")
                byte_sz = int(png_p.stat().st_size)
                quantized = False
                if byte_sz >= int(max_png_bytes):
                    img.convert("RGBA").quantize(colors=256).save(png_p, format="PNG", optimize=True)
                    byte_sz, quantized = int(png_p.stat().st_size), True
                if byte_sz >= int(max_png_bytes):
                    raise ValueError(f"[REG-EXP-04] Gate 5 PNG exceeds {max_png_bytes} bytes after quantization for {svg_name}: {byte_sz}")
            assets_meta.append({"png": png_p.name, "size": list(size), "mode": mode, "bytes": byte_sz, "stddev": round(max_std, 2), "quantized": quantized})
        return {"status": "PASS", "pngs_validated": len(assets_meta), "assets": assets_meta}
