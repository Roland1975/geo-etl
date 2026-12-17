# tools/mixins/sandbox_validator/mixin_sandbox_gis_assets.py

import csv, gzip, io, json, re, subprocess
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple
import xml.etree.ElementTree as ET
import pyarrow.parquet as pq

EXPECTED_ASSET_SVGS: Tuple[str, ...] = (
    "01_layers_res12.svg", "02_crossborder_5_countries.svg", "03_gtfs_13_operators.svg", "04_scales_10m_175m.svg", "05_map_samples.svg", "06_build_vs_buy.svg",
)
_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_TEXT_TAG_RE = re.compile(r"<text\b[^>]*>.*?</text>", re.IGNORECASE | re.DOTALL)
_EDITORIAL_TEXT_DIFF_SVGS = frozenset(EXPECTED_ASSET_SVGS[:4] + EXPECTED_ASSET_SVGS[-1:])
_ROLLUP_AGG_SUFFIXES: Tuple[str, ...] = ("_sum", "_avg", "_med")
_GEOPARQUET_TECH_COLS = frozenset({"geometry", "bbox"})


class SandboxGisAssetsMixin:
    """[REG-EXP-04] [GLOBAL-ARC-10] [GLOBAL-ARC-27] Manifest loader, Gate 4 (GeoParquet 1.1 / GPKG / CSV.gz) and Gate 5 (XML + SVG -> PNG 1600x900 & 1200x560)."""

    @classmethod
    def load_release_manifest(cls: Any, release_dir: Path, portal: Optional[str] = None) -> Dict[str, Any]:
        """Loads and validates root or portal release_manifest.json enforcing OGC:CRS84 and file inventory integrity."""
        mf_path = (Path(release_dir) / portal / "manifests" / "release_manifest.json") if portal else (Path(release_dir) / "manifests" / "release_manifest.json")
        if not mf_path.is_file():
            raise FileNotFoundError(f"[REG-EXP-04] Missing release manifest: {mf_path.as_posix()}")
        raw = mf_path.read_text(encoding="utf-8")
        if _BANNED_CRS_RE.search(raw):
            raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Banned legacy CRS found in {mf_path.as_posix()}.")
        data = json.loads(raw)
        missing = [k for k in ("catalog_version", "crs", "files", "files_count") if k not in data]
        if missing:
            raise KeyError(f"[REG-EXP-04] Missing required keys in release_manifest.json: {missing}")
        if str(data["crs"]) != "OGC:CRS84":
            raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Invalid manifest CRS '{data['crs']}', expected 'OGC:CRS84'.")
        if not isinstance(data["files"], list) or int(data["files_count"]) != len(data["files"]) or len(data["files"]) == 0:
            raise ValueError(f"[REG-EXP-04] Manifest files_count={data['files_count']} inconsistent with files len={len(data['files'])}.")
        if portal is not None and str(data.get("portal", "")).strip().lower() != portal:
            raise ValueError(f"[REG-EXP-04] Manifest portal mismatch: expected '{portal}', got {data.get('portal')!r}.")
        return dict(data)

    @classmethod
    def validate_geoparquet_11(cls: Any, release_dir: Path, portal: Optional[str] = None, portal_manifest: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        """Gate 4a: Validates GeoParquet 1.1.0 footer ('geo', OGC:CRS84, bbox, covering), geopandas load, valid geometries, scalar parity & portal dictionary."""
        rel_root, dict_cols = Path(release_dir).resolve(), set()
        if portal and portal_manifest is not None:
            req_fmts = {str(f) for f in portal_manifest["required_formats"]}
            allowed_res = tuple(r for r in ("res9", "res8") if f"geoparquet_{r}" in req_fmts)
            if not allowed_res:
                return {"status": "SKIPPED", "reason": f"No GeoParquet format for portal '{portal}'", "geoparquet_files": 0, "total_rows": 0}
            base_dir, dd_path = rel_root / portal, rel_root / portal / "docs" / "DATA_DICTIONARY.csv"
            gpq_files = sorted(p for p in ((base_dir / str(e["path"])).resolve() for e in portal_manifest["files"] if str(e["path"]).endswith(".geoparquet")) if any(p.stem == f"rollup_geo_{r}" or p.stem.endswith(f"_06_neighborhood_{r}") for r in allowed_res))
            if not dd_path.is_file():
                raise FileNotFoundError(f"[REG-EXP-04] Gate 4a missing DATA_DICTIONARY.csv: {dd_path.as_posix()}")
            with dd_path.open("r", encoding="utf-8", newline="") as fh:
                dict_cols = {str(r["col_name"]).strip() for r in csv.DictReader(fh) if r.get("col_name")}
            if not dict_cols:
                raise ValueError(f"[REG-EXP-04] Gate 4a empty DATA_DICTIONARY.csv at {dd_path.as_posix()}.")
        else:
            gpq_files = sorted((rel_root / "data/rollups/geoparquet").rglob("*.geoparquet")) if (rel_root / "data/rollups/geoparquet").is_dir() else (sorted((rel_root / "data").rglob("*.geoparquet")) if (rel_root / "data").is_dir() else [])
        try:
            import geopandas as gpd
        except ImportError as exc:
            raise RuntimeError(f"[REG-EXP-04] Missing geopandas dependency for Gate 4a: {exc}") from exc
        if not gpq_files:
            raise ValueError(f"[REG-EXP-04] Gate 4a failed: no .geoparquet files found for portal '{portal or 'root'}'.")
        total_rows = 0
        for gpq in gpq_files:
            if not gpq.is_file():
                raise FileNotFoundError(f"[REG-EXP-04] Gate 4a missing GeoParquet file: {gpq.as_posix()}")
            rel, pf = gpq.relative_to(rel_root).as_posix(), pq.ParquetFile(gpq.as_posix())
            md, kv = pf.metadata, (pf.metadata.metadata or {})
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
            if dict_cols:
                unk = [c for c in pf.schema_arrow.names if c not in _GEOPARQUET_TECH_COLS and c not in dict_cols and not any(c.endswith(s) and c[:-len(s)] in dict_cols for s in _ROLLUP_AGG_SUFFIXES)]
                if unk:
                    raise ValueError(f"[REG-EXP-04] Gate 4a GeoParquet columns absent from DATA_DICTIONARY.csv in {rel}: {unk}")
            gdf = gpd.read_parquet(gpq.as_posix())
            if len(gdf) != int(md.num_rows) or int(gdf.geometry.isna().sum()) > 0 or not bool(gdf.geometry.is_valid.all()):
                raise ValueError(f"[REG-EXP-04] Gate 4a invalid/null geometry or row mismatch in {rel}.")
            if gpq.stem.startswith("rollup_geo_"):
                scalar_stem = gpq.stem.replace("rollup_geo_", "rollup_")
                scalar_pq = (rel_root / portal if portal else rel_root) / "data/rollups/parquet" / scalar_stem / gpq.parent.name / f"{scalar_stem}.parquet"
                if not scalar_pq.is_file() or len(gdf) != int(pq.read_metadata(scalar_pq.as_posix()).num_rows): raise ValueError(f"[REG-EXP-04] Gate 4a GeoParquet scalar parity failed for {rel}.")
            total_rows += len(gdf)
        return {"status": "PASS", "geoparquet_files": len(gpq_files), "total_rows": total_rows}

    @classmethod
    def validate_gpkg_and_csv_gz(cls: Any, release_dir: Path, portal: Optional[str] = None, portal_manifest: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        """Gate 4b: Validates resolution-scoped GPKG OGC:CRS84/rows via pyogrio and UTF-8 .csv.gz header/row parity + DATA_DICTIONARY.csv coverage."""
        rel_root = Path(release_dir).resolve()
        if portal and portal_manifest is not None:
            req_fmts = {str(f) for f in portal_manifest["required_formats"]}
            allowed_gpkg, allowed_csv = tuple(r for r in ("res9", "res8") if f"gpkg_{r}" in req_fmts), tuple(r for r in ("res9", "res8") if f"csv_{r}" in req_fmts)
            if not allowed_gpkg and not allowed_csv:
                return {"status": "SKIPPED", "reason": f"No GPKG/CSV formats for portal '{portal}'", "gpkg_files": 0, "csv_gz_files": 0}
            base_dir, dd_path = rel_root / portal, rel_root / portal / "docs" / "DATA_DICTIONARY.csv"
            gpkg_files = sorted(p for p in ((base_dir / str(e["path"])).resolve() for e in portal_manifest["files"] if str(e["path"]).endswith(".gpkg")) if any(p.stem == f"rollup_{r}" or p.stem.endswith(f"_06_neighborhood_{r}") for r in allowed_gpkg))
            csv_files = sorted(p for p in ((base_dir / str(e["path"])).resolve() for e in portal_manifest["files"] if str(e["path"]).endswith(".csv.gz")) if any(p.name[:-7] == f"rollup_{r}" or p.name[:-7].endswith(f"_06_neighborhood_{r}") for r in allowed_csv))
        else:
            dd_path, allowed_gpkg, allowed_csv = rel_root / "docs" / "DATA_DICTIONARY.csv", ("res9", "res8"), ("res9", "res8")
            gpkg_files = sorted((rel_root / "data/rollups/gpkg").rglob("*.gpkg")) if (rel_root / "data/rollups/gpkg").is_dir() else []
            csv_files = sorted((rel_root / "data/rollups/csv_gz").rglob("*.csv.gz")) if (rel_root / "data/rollups/csv_gz").is_dir() else []
        try:
            import pyogrio, pyproj
        except ImportError as exc:
            raise RuntimeError(f"[REG-EXP-04] Missing pyogrio/pyproj dependency for Gate 4b: {exc}") from exc
        if not dd_path.is_file():
            raise FileNotFoundError(f"[REG-EXP-04] Gate 4b missing DATA_DICTIONARY.csv: {dd_path.as_posix()}")
        with dd_path.open("r", encoding="utf-8", newline="") as fh:
            dict_cols: Set[str] = {str(r["col_name"]).strip() for r in csv.DictReader(fh) if r.get("col_name")}
        if not dict_cols:
            raise ValueError(f"[REG-EXP-04] Gate 4b empty DATA_DICTIONARY.csv at {dd_path.as_posix()}.")
        crs84, gpkg_rows, csv_rows = pyproj.CRS.from_user_input("OGC:CRS84"), 0, 0
        if (allowed_gpkg and not gpkg_files) or (allowed_csv and not csv_files):
            raise ValueError(f"[REG-EXP-04] Gate 4b missing expected .gpkg/.csv.gz files for portal '{portal or 'root'}'.")
        for gp in gpkg_files:
            rel, gdf = gp.relative_to(rel_root).as_posix(), pyogrio.read_dataframe(gp.as_posix())
            if gdf.crs is None or not gdf.crs.equals(crs84) or gdf.crs.to_authority() != ("OGC", "CRS84") or [ax.direction.lower() for ax in gdf.crs.axis_info] != ["east", "north"]:
                raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Gate 4b invalid GPKG CRS/axis order in {rel}: {gdf.crs}")
            ref_pq = ((rel_root / portal if portal else rel_root) / "data/rollups/parquet" / gp.stem / gp.parent.name / f"{gp.stem}.parquet") if gp.stem.startswith("rollup_") else gp.with_suffix(".geoparquet")
            if not ref_pq.is_file() or len(gdf) != int(pq.read_metadata(ref_pq.as_posix()).num_rows) or (not gp.stem.startswith("rollup_") and [c for c in gdf.columns if c not in _GEOPARQUET_TECH_COLS] != [c for c in pq.read_schema(ref_pq.as_posix()).names if c not in _GEOPARQUET_TECH_COLS]):
                raise ValueError(f"[REG-EXP-04] Gate 4b GPKG parity mismatch for {rel}.")
            gpkg_rows += len(gdf)
        for cp in csv_files:
            rel, stem = cp.relative_to(rel_root).as_posix(), cp.name[:-7]
            ref_pq = ((rel_root / portal if portal else rel_root) / "data/rollups/parquet" / stem / cp.parent.name / f"{stem}.parquet") if stem.startswith("rollup_") else (cp.parent / f"{stem}.geoparquet")
            if not ref_pq.is_file():
                raise FileNotFoundError(f"[REG-EXP-04] Gate 4b missing reference Parquet for {rel}: {ref_pq.as_posix()}")
            exp_cols, exp_rows = (pq.read_schema(ref_pq.as_posix()).names if stem.startswith("rollup_") else [c for c in pq.read_schema(ref_pq.as_posix()).names if c not in _GEOPARQUET_TECH_COLS]), int(pq.read_metadata(ref_pq.as_posix()).num_rows)
            with gzip.open(cp, "rt", encoding="utf-8", newline="") as gfh:
                reader = csv.reader(gfh)
                header, row_cnt = next(reader, None), sum(1 for _ in reader)
            if header is None or header != exp_cols or row_cnt != exp_rows:
                raise ValueError(f"[REG-EXP-04] Gate 4b CSV header/row mismatch for {rel}: rows={row_cnt} vs {exp_rows}.")
            unk = [c for c in header if c not in dict_cols and not any(c.endswith(s) and c[:-len(s)] in dict_cols for s in _ROLLUP_AGG_SUFFIXES)]
            if unk:
                raise ValueError(f"[REG-EXP-04] Gate 4b CSV columns absent from DATA_DICTIONARY.csv in {rel}: {unk}")
            csv_rows += row_cnt
        return {"status": "PASS", "gpkg_files": len(gpkg_files), "csv_gz_files": len(csv_files), "gpkg_rows": gpkg_rows, "csv_rows": csv_rows}

    @classmethod
    def rasterize_and_validate_svg_assets(cls: Any, release_dir: Path, out_dir: Path, max_png_bytes: int = 512000, min_stddev: float = 5.0, portal: Optional[str] = None, svg_targets: Optional[Sequence[Tuple[Path, Path]]] = None, portal_manifest: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        """Gate 5: Validates XML/viewBox/text via ET.fromstring(), rasterizes 1600x900 & 1200x560 PNGs and enforces stddev > 5.0, text pixel-diff and < 500 KB."""
        try: from PIL import Image, ImageChops, ImageStat
        except ImportError as exc: raise RuntimeError(f"[REG-EXP-04] Missing Pillow dependency for Gate 5: {exc}") from exc
        try: import cairosvg
        except ImportError: cairosvg = None
        p_dir = (Path(release_dir) / portal) if portal is not None else Path(release_dir)
        dyn_maps = [f"05_map_{s}.svg" for s in portal_manifest["routed_territories"] if str(s) not in set(portal_manifest.get("sample_territories", ()))] if (portal_manifest is not None and "routed_territories" in portal_manifest) else (sorted(p.name for p in (p_dir / "assets").glob("05_map_*.svg") if p.name not in EXPECTED_ASSET_SVGS) if (p_dir / "assets").is_dir() else [])
        p_assets = p_dir / "docs" / "portal" / "assets"
        pairs = [(Path(s), Path(d)) for s, d in svg_targets] if svg_targets is not None else [(p_dir / "assets" / n, Path(out_dir) / "assets" / f"{Path(n).stem}.png") for n in dict.fromkeys((*EXPECTED_ASSET_SVGS, *dyn_maps))] + ([(p_dir / "reports" / f"coverage_map_{portal}.svg", Path(out_dir) / "reports" / f"coverage_map_{portal}.png")] if portal is not None else []) + ([(sp, Path(out_dir) / "docs" / "portal" / "assets" / f"{sp.stem}.png") for sp in sorted(p_assets.glob("*.svg"))] if portal == "datarade" and p_assets.is_dir() else [])
        assets_meta: List[Dict[str, Any]] = []
        for svg_p, png_p in pairs:
            if not svg_p.is_file(): raise FileNotFoundError(f"[REG-EXP-04] Gate 5 missing asset SVG: {svg_p.as_posix()}")
            svg_txt = svg_p.read_text(encoding="utf-8")
            try: svg_root = ET.fromstring(svg_txt)
            except ET.ParseError as exc: raise ValueError(f"[REG-EXP-04] Gate 5 invalid SVG XML in {svg_p.name}: {exc}") from exc
            n_txt = sum(1 for el in svg_root.iter() if (el.tag == "text" or el.tag.endswith("}text")) and "".join(el.itertext()).strip())
            if n_txt < 4: raise ValueError(f"[REG-EXP-04] Gate 5 SVG '{svg_p.name}' has fewer than 4 non-empty <text> elements (got {n_txt}).")
            is_portal_svg = svg_p.parent.name == "assets" and svg_p.parent.parent.name == "portal"
            w, h = (1200, 560) if is_portal_svg else (1600, 900)
            vb_parts = [t for t in re.split(r"[\s,]+", str(svg_root.attrib.get("viewBox", "")).strip()) if t]
            try: vb_dims = (int(round(float(vb_parts[2]))), int(round(float(vb_parts[3])))) if len(vb_parts) == 4 else None
            except ValueError: vb_dims = None
            if vb_dims != (w, h): raise ValueError(f"[REG-EXP-04] Gate 5 invalid viewBox in {svg_p.name}: expected {(w, h)}, got {svg_root.attrib.get('viewBox')!r}.")
            png_p.parent.mkdir(parents=True, exist_ok=True)
            if cairosvg is not None: cairosvg.svg2png(url=svg_p.as_posix(), write_to=png_p.as_posix(), output_width=w, output_height=h)
            else:
                proc = subprocess.run(["rsvg-convert", "-w", str(w), "-h", str(h), "-o", png_p.as_posix(), svg_p.as_posix()], capture_output=True, text=True, check=False)
                if proc.returncode != 0: raise RuntimeError(f"[REG-EXP-04] Gate 5 SVG rasterization failed for {svg_p.name}: {proc.stderr[-300:]}")
            with Image.open(png_p) as img:
                rgb_img = img.convert("RGB")
                size, mode, max_std = tuple(img.size), str(img.mode), float(max(ImageStat.Stat(rgb_img).stddev))
                if size != (w, h) or mode not in ("RGB", "RGBA", "P") or max_std <= float(min_stddev):
                    raise ValueError(f"[REG-EXP-04] Gate 5 invalid PNG render for {svg_p.name}: size={size}, mode={mode}, stddev={max_std:.3f}")
                if is_portal_svg or svg_p.name in _EDITORIAL_TEXT_DIFF_SVGS or svg_p.name.startswith("05_map_"):
                    nt_svg = _TEXT_TAG_RE.sub("", svg_txt).encode("utf-8")
                    if cairosvg is not None: nt_bytes: bytes = cairosvg.svg2png(bytestring=nt_svg, output_width=w, output_height=h)
                    else:
                        proc_nt = subprocess.run(["rsvg-convert", "-w", str(w), "-h", str(h)], input=nt_svg, capture_output=True, check=False)
                        if proc_nt.returncode != 0: raise RuntimeError(f"[REG-EXP-04] Gate 5 text-stripped SVG rasterization failed for {svg_p.name}: {proc_nt.stderr.decode('utf-8', 'replace')[-300:]}")
                        nt_bytes = proc_nt.stdout
                    with Image.open(io.BytesIO(nt_bytes)) as nt_img:
                        if sum(ImageStat.Stat(ImageChops.difference(rgb_img, nt_img.convert("RGB"))).sum) <= 0.0:
                            raise ValueError(f"[REG-EXP-04] Gate 5 blank-text PNG render detected for {svg_p.name} (zero pixel diff vs text-stripped SVG).")
                byte_sz, quantized = int(png_p.stat().st_size), False
                if byte_sz >= int(max_png_bytes):
                    img.convert("RGBA").quantize(colors=256).save(png_p, format="PNG", optimize=True)
                    byte_sz, quantized = int(png_p.stat().st_size), True
                if byte_sz >= int(max_png_bytes): raise ValueError(f"[REG-EXP-04] Gate 5 PNG exceeds {max_png_bytes} bytes after quantization for {svg_p.name}: {byte_sz}")
            assets_meta.append({"png": png_p.name, "size": list(size), "mode": mode, "bytes": byte_sz, "stddev": round(max_std, 2), "quantized": quantized})
        return {"status": "PASS", "pngs_validated": len(assets_meta), "assets": assets_meta}
