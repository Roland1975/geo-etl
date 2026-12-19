# tests/reg/exports/test_REG_EXP_04_sandbox_validator_gates.py

import contextlib, csv, gzip, json, sys, types
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch
import geopandas as gpd
import pyarrow as pa
import pyarrow.parquet as pq
import pyproj
import pytest
from shapely.geometry import Polygon
import yaml

from tests.base_test import BaseGeoETLTest
from tools.mixins.sandbox_validator import EXPECTED_ASSET_SVGS, SQL_DIALECT_TARGETS
from tools.sandbox_validator import SandboxValidatorTool

_BANNED_CRS_TOK = "EPSG" + ":4326"


class TestRegExp04SandboxValidatorGates(BaseGeoETLTest):
    """[REG-EXP-04] [GLOBAL-ARC-10] [GLOBAL-ARC-27] [GLOBAL-ARC-28] [GLOBAL-ARC-31] Offline geo-sandbox container & 5-gate Fail-Fast validator."""

    def test_REG_EXP_04_sandbox_validator_gates(self) -> None:
        rel, out_dir = self.tmp_path / "release_v1.0", self.tmp_path / "sandbox_out"
        kv_meta = {b"attribution": b"Overture CDLA-2.0", b"license": b"CDLA_2_0", b"schema_version": b"1.0.0", b"catalog_version": b"v1.0"}

        spine_p = rel / "data/canonical/pack_spine_res12/territory=sample_brussels_uccle/part-00000.parquet"
        spine_p.parent.mkdir(parents=True, exist_ok=True)
        tbl_spine = pa.table({"h3_res12": pa.array([100, 200, 300], type=pa.int64()), "n_buildings": pa.array([1, 2, 3], type=pa.int32()), "qa_status_code": pa.array(["OK", "OK", "ENCLAVE_BARRIER"], type=pa.string())})
        pq.write_table(tbl_spine.replace_schema_metadata(kv_meta), spine_p.as_posix(), row_group_size=2)

        r9_pq = rel / "data/rollups/parquet/rollup_res9/territory=sample_brussels_uccle/rollup_res9.parquet"
        r9_pq.parent.mkdir(parents=True, exist_ok=True)
        tbl_r9 = pa.table({"h3_res9": pa.array([10, 20], type=pa.int64()), "n_buildings_sum": pa.array([3, 5], type=pa.int32()), "true_canopy_ratio_avg": pa.array([0.25, 0.50], type=pa.float32())})
        pq.write_table(tbl_r9.replace_schema_metadata(kv_meta), r9_pq.as_posix())

        polys = [Polygon([(4.35, 50.81), (4.36, 50.81), (4.36, 50.82), (4.35, 50.82)]), Polygon([(4.36, 50.81), (4.37, 50.81), (4.37, 50.82), (4.36, 50.82)])]
        crs84 = pyproj.CRS.from_user_input("OGC:CRS84")
        gdf_r9 = gpd.GeoDataFrame({"h3_res9": pa.array([10, 20], type=pa.int64()).to_pandas(), "n_buildings_sum": pa.array([3, 5], type=pa.int32()).to_pandas(), "true_canopy_ratio_avg": pa.array([0.25, 0.50], type=pa.float32()).to_pandas()}, geometry=polys, crs=crs84)
        gpq_p = rel / "data/rollups/geoparquet/rollup_geo_res9/territory=sample_brussels_uccle/rollup_geo_res9.geoparquet"
        gpq_p.parent.mkdir(parents=True, exist_ok=True)
        gdf_r9.to_parquet(gpq_p.as_posix(), schema_version="1.1.0", write_covering_bbox=True)
        gpq_tbl = pq.read_table(gpq_p.as_posix())
        gpq_md = dict(gpq_tbl.schema.metadata or {})
        geo_obj = json.loads(gpq_md[b"geo"].decode("utf-8"))
        geo_obj["columns"]["geometry"]["crs"] = crs84.to_json_dict()
        gpq_md.update(kv_meta)
        gpq_md[b"geo"] = json.dumps(geo_obj).encode("utf-8")
        pq.write_table(gpq_tbl.replace_schema_metadata(gpq_md), gpq_p.as_posix())

        gpkg_p = rel / "data/rollups/gpkg/territory=sample_brussels_uccle/rollup_res9.gpkg"
        gpkg_p.parent.mkdir(parents=True, exist_ok=True)
        gdf_r9.to_file(gpkg_p.as_posix(), driver="GPKG", engine="pyogrio")

        csv_p = rel / "data/rollups/csv_gz/territory=sample_brussels_uccle/rollup_res9.csv.gz"
        csv_p.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(csv_p, "wt", encoding="utf-8", newline="") as gfh:
            csv.writer(gfh).writerows([["h3_res9", "n_buildings_sum", "true_canopy_ratio_avg"], [10, 3, 0.25], [20, 5, 0.50]])
        dd_p = rel / "docs/DATA_DICTIONARY.csv"
        dd_p.parent.mkdir(parents=True, exist_ok=True)
        dd_p.write_text("col_name,public_dtype\nh3_res9,BIGINT\nn_buildings,INTEGER\ntrue_canopy_ratio,FLOAT\n", encoding="utf-8")

        tpls = yaml.safe_load(Path("config/templates/exports/sql_and_notebook_templates.yaml").read_text(encoding="utf-8"))
        sql_dir, nb_dir, assets_dir = rel / "sql", rel / "notebooks", rel / "assets"
        for d in (sql_dir, nb_dir, assets_dir, rel / "manifests"):
            d.mkdir(parents=True, exist_ok=True)
        fmt = {"catalog_version": "v1.0", "schema_suffix": "V1_0", "s3_bucket_uri": "s3://isfyou-geo-etl-commercial-eu-central-1", "s3_region": "eu-central-1"}
        for fname, _ in SQL_DIALECT_TARGETS:
            (sql_dir / fname).write_text(str(tpls["sql"][fname]).format(**fmt), encoding="utf-8")
        for nb_name in ("quickstart_databricks.ipynb", "executive_demo.ipynb"):
            (nb_dir / nb_name).write_text(json.dumps({"nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": [{"cell_type": "code", "execution_count": None, "outputs": [], "source": ["x = 1"]}]}), encoding="utf-8")
        svg_ok = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900"><rect width="1600" height="900" fill="#F8FAFC"/><text font-family="DejaVu Sans">Title</text><text font-family="DejaVu Sans">Metric A</text><text font-family="DejaVu Sans">Metric B</text><text font-family="DejaVu Sans">Footer</text></svg>'
        for svg_n in (*EXPECTED_ASSET_SVGS, "05_map_be_national.svg"):
            (assets_dir / svg_n).write_text(svg_ok, encoding="utf-8")

        mf_files = [{"path": p.relative_to(rel).as_posix(), "num_rows": n} for p, n in ((spine_p, 3), (r9_pq, 2), (gpq_p, 2))]
        (rel / "manifests/release_manifest.json").write_text(json.dumps({"catalog_version": "v1.0", "crs": "OGC:CRS84", "files_count": len(mf_files), "files": mf_files}), encoding="utf-8")

        tool = SandboxValidatorTool(root_dir=Path("."), config=self.config)
        manifest = tool.load_release_manifest(rel)

        # 1) Gate 1a PASS + Fail-Fast rejections (UINT16, INT16, broken Z-Order, missing kv_metadata)
        g1a = tool.validate_arrow_types_zorder_and_metadata(rel, manifest)
        assert g1a["status"] == "PASS" and g1a["files_checked"] == 3 and g1a["total_rows"] == 7
        for idx, bad_tbl in enumerate((
            pa.table({"h3_res12": pa.array([1, 2], type=pa.int64()), "u16": pa.array([1, 2], type=pa.uint16())}).replace_schema_metadata(kv_meta),
            pa.table({"h3_res12": pa.array([1, 2], type=pa.int64()), "i16": pa.array([1, 2], type=pa.int16())}).replace_schema_metadata(kv_meta),
            pa.table({"h3_res12": pa.array([200, 100], type=pa.int64())}).replace_schema_metadata(kv_meta),
            pa.table({"h3_res12": pa.array([100, 200], type=pa.int64())}),
        )):
            bad_rel = self.tmp_path / f"bad_g1a_{idx}"
            bp = bad_rel / "data/canonical/pack_spine_res12/territory=sample/part-00000.parquet"
            bp.parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(bad_tbl, bp.as_posix())
            with pytest.raises(ValueError, match=r"\[REG-EXP-04\]"):
                tool.validate_arrow_types_zorder_and_metadata(bad_rel, {"files": [{"path": bp.relative_to(bad_rel).as_posix(), "num_rows": len(bad_tbl)}]})

        # 2) Gate 4 NATIVE PASS (GeoParquet 1.1 + GPKG + CSV.gz + DATA_DICTIONARY) + rejections
        assert tool.validate_geoparquet_11(rel)["geoparquet_files"] == 1 and tool.validate_gpkg_and_csv_gz(rel)["csv_gz_files"] == 1
        pq.write_table(gpq_tbl.replace_schema_metadata({**gpq_md, b"geo": json.dumps({**geo_obj, "version": "1.0.0"}).encode("utf-8")}), gpq_p.as_posix())
        with pytest.raises(ValueError, match=r"\[REG-EXP-04\]"):
            tool.validate_geoparquet_11(rel)
        pq.write_table(gpq_tbl.replace_schema_metadata(gpq_md), gpq_p.as_posix())
        with gzip.open(csv_p, "wt", encoding="utf-8", newline="") as gfh:
            csv.writer(gfh).writerows([["h3_res9", "n_buildings_sum", "true_canopy_ratio_avg"], [10, 3, 0.25]])
        with pytest.raises(ValueError, match=r"\[REG-EXP-04\]"):
            tool.validate_gpkg_and_csv_gz(rel)
        with gzip.open(csv_p, "wt", encoding="utf-8", newline="") as gfh:
            csv.writer(gfh).writerows([["h3_res9", "n_buildings_sum", "true_canopy_ratio_avg"], [10, 3, 0.25], [20, 5, 0.50]])

        # 3) Stubbed Gates 1b, 2, 3, 5 direct Fail-Fast checks (incl. Snowflake Enterprise DDL & ET.fromstring XML guard)
        _ByteT, _ShortT = type("_ByteT", (), {}), type("_ShortT", (), {})
        fake_fields: List[Any] = [types.SimpleNamespace(name="h3_res12", dataType="LongType")]
        delta_written: Dict[str, int] = {}
        save_delta: Any = lambda p, n: (getattr(Path(p) / "_delta_log", "mkdir")(parents=True, exist_ok=True), delta_written.setdefault(p, n))
        mk_w: Any = lambda n: types.SimpleNamespace(format=lambda _f: types.SimpleNamespace(option=lambda _a, _b: types.SimpleNamespace(option=lambda _c, _d: types.SimpleNamespace(option=lambda _e, _g: types.SimpleNamespace(mode=lambda _m: types.SimpleNamespace(save=lambda p: save_delta(p, n)))))))
        fake_spark = types.SimpleNamespace(
            read=types.SimpleNamespace(parquet=lambda p: types.SimpleNamespace(schema=types.SimpleNamespace(fields=fake_fields), write=mk_w(sum(pq.read_metadata(x.as_posix()).num_rows for x in Path(p).glob("*.parquet")))), format=lambda _f: types.SimpleNamespace(load=lambda p: types.SimpleNamespace(count=lambda: delta_written[p]))),
            stop=lambda: None,
        )
        fake_bldr: Any = types.SimpleNamespace()
        fake_bldr.appName = fake_bldr.master = lambda _n: fake_bldr
        fake_bldr.config = lambda _k, _v: fake_bldr
        fake_bldr.getOrCreate = lambda: fake_spark
        ice_store: List[Any] = []
        fake_ice_cat = types.SimpleNamespace(create_namespace_if_not_exists=lambda _ns: None, create_table=lambda _n, schema: types.SimpleNamespace(append=lambda t: ice_store.append(t), scan=lambda: types.SimpleNamespace(to_arrow=lambda: ice_store[-1])))
        fake_sqlglot, fake_sg_errs = types.ModuleType("sqlglot"), types.ModuleType("sqlglot.errors")
        setattr(fake_sg_errs, "ErrorLevel", types.SimpleNamespace(RAISE="RAISE"))
        setattr(fake_sqlglot, "parse", lambda sql, read=None, error_level=None: (_ for _ in ()).throw(SyntaxError("bad sql")) if "SYNTAX_ERROR" in sql else [s.strip() for s in sql.split(";") if s.strip()])

        pil_state: Dict[str, Any] = {"size": None, "mode": "RGBA", "stddev": [42.0, 38.0, 35.0], "diff_sum": [1250.0, 1250.0, 1250.0], "payload": b"P" * 1024, "dims": {}}
        mk_img: Any = lambda p: types.SimpleNamespace(size=pil_state["size"] or pil_state["dims"].get(str(p), (1600, 900)), mode=pil_state["mode"], convert=lambda _m: types.SimpleNamespace(quantize=lambda colors=256: types.SimpleNamespace(save=lambda q, format="PNG", optimize=True: Path(q).write_bytes(pil_state["payload"]))))
        fake_pil, fake_pil_img, fake_pil_chops, fake_pil_stat, fake_cairo = types.ModuleType("PIL"), types.ModuleType("PIL.Image"), types.ModuleType("PIL.ImageChops"), types.ModuleType("PIL.ImageStat"), types.ModuleType("cairosvg")
        setattr(fake_pil_img, "open", lambda p: contextlib.nullcontext(mk_img(p)))
        setattr(fake_pil_chops, "difference", lambda _a, _b: "DIFF")
        setattr(fake_pil_stat, "Stat", lambda im: types.SimpleNamespace(stddev=pil_state["stddev"], sum=pil_state["diff_sum"] if im == "DIFF" else [1.0, 1.0, 1.0]))
        setattr(fake_pil, "Image", fake_pil_img); setattr(fake_pil, "ImageChops", fake_pil_chops); setattr(fake_pil, "ImageStat", fake_pil_stat)
        setattr(fake_cairo, "svg2png", lambda url=None, write_to=None, bytestring=None, output_width=1600, output_height=900: (pil_state["dims"].__setitem__(str(write_to), (output_width, output_height)), Path(write_to).write_bytes(pil_state["payload"]))[1] if write_to else pil_state["payload"])

        nb_mode: Dict[str, str] = {"mode": "ok"}
        fake_sub_run: Any = lambda cmd, **kw: ((Path(cmd[cmd.index("--output-dir") + 1]) / Path(cmd[-1]).name).write_text(json.dumps({"nbformat": 4, "cells": [{"cell_type": "code", "execution_count": None if nb_mode["mode"] == "unexec" else 1, "outputs": [{"output_type": "error", "ename": "Boom"}] if nb_mode["mode"] == "err" else []}]}), encoding="utf-8"), types.SimpleNamespace(returncode=0, stderr=""))[1]
        stub_mods = {
            "pyspark": types.ModuleType("pyspark"), "pyspark.sql": types.SimpleNamespace(SparkSession=types.SimpleNamespace(builder=fake_bldr)), "pyspark.sql.types": types.SimpleNamespace(ByteType=_ByteT, ShortType=_ShortT),
            "delta": types.SimpleNamespace(DeltaTable=types.SimpleNamespace(isDeltaTable=lambda _s, p: (Path(p) / "_delta_log").is_dir()), configure_spark_with_delta_pip=lambda b: b),
            "pyiceberg": types.ModuleType("pyiceberg"), "pyiceberg.io": types.ModuleType("pyiceberg.io"), "pyiceberg.io.pyarrow": types.SimpleNamespace(pyarrow_to_schema=lambda sc: sc), "pyiceberg.catalog": types.ModuleType("pyiceberg.catalog"), "pyiceberg.catalog.sql": types.SimpleNamespace(SqlCatalog=lambda *_a, **_kw: fake_ice_cat),
            "sqlglot": fake_sqlglot, "sqlglot.errors": fake_sg_errs, "PIL": fake_pil, "PIL.Image": fake_pil_img, "PIL.ImageChops": fake_pil_chops, "PIL.ImageStat": fake_pil_stat, "cairosvg": fake_cairo,
        }
        with patch.dict(sys.modules, stub_mods), patch("tools.mixins.sandbox_validator.mixin_sandbox_lakehouse_sql.subprocess.run", side_effect=fake_sub_run):
            assert tool.validate_pyspark_delta_and_iceberg(rel, out_dir, manifest, sample_only=True)["delta_tables_verified"] == 1
            assert tool.validate_sql_dialects_and_h3_ast(rel)["files_parsed"] == 4
            assert tool.validate_notebooks_headless(rel, out_dir)["code_cells_executed"] == 2
            assert len(EXPECTED_ASSET_SVGS) == 6 and tool.rasterize_and_validate_svg_assets(rel, out_dir)["pngs_validated"] == 7

            fake_fields.append(types.SimpleNamespace(name="bad_short", dataType=_ShortT()))
            with pytest.raises(ValueError, match=r"\[REG-EXP-04\]"):
                tool.validate_pyspark_delta_and_iceberg(rel, out_dir, manifest, sample_only=True)
            fake_fields.pop()

            orig_ddl, orig_carto, orig_sf = (sql_dir / "snowflake_ddl_and_views.sql").read_text(encoding="utf-8"), (sql_dir / "carto_workflows_join.sql").read_text(encoding="utf-8"), (sql_dir / "snowflake_usage_examples.sql").read_text(encoding="utf-8")
            for bad_fn, bad_sql in (
                ("snowflake_ddl_and_views.sql", orig_ddl.replace("PACK_MAGNETS_RES12_ENT", "PACK_MAGNETS_RES12_PRO")),
                ("carto_workflows_join.sql", "SELECT ST_GEOGPOINT(lat, lon) FROM t WHERE qa_status_code IN ('OK', 'ENCLAVE_BARRIER');"),
                ("carto_workflows_join.sql", "SYNTAX_ERROR;"),
                ("snowflake_usage_examples.sql", "SELECT H3_LATLNG_TO_CELL(lat, lng, 12) = s.h3_res12 FROM t WHERE qa_status_code IN ('OK', 'ENCLAVE_BARRIER');"),
                ("snowflake_usage_examples.sql", "SELECT H3_LATLNG_TO_CELL(lat, lng, 12) = s.h3_res12, H3_LATLNG_TO_CELL_STRING(lat, lng, 12) = s.h3_res12_hex FROM t;"),
            ):
                (sql_dir / bad_fn).write_text(bad_sql, encoding="utf-8")
                with pytest.raises(ValueError, match=r"\[REG-EXP-04\]"):
                    tool.validate_sql_dialects_and_h3_ast(rel)
            (sql_dir / "snowflake_ddl_and_views.sql").write_text(orig_ddl, encoding="utf-8")
            (sql_dir / "carto_workflows_join.sql").write_text(orig_carto, encoding="utf-8")
            (sql_dir / "snowflake_usage_examples.sql").write_text(orig_sf, encoding="utf-8")

            nb_mode["mode"] = "err"
            with pytest.raises(RuntimeError, match=r"\[REG-EXP-04\]"):
                tool.validate_notebooks_headless(rel, out_dir)
            nb_mode["mode"] = "unexec"
            with pytest.raises(ValueError, match=r"\[REG-EXP-04\]"):
                tool.validate_notebooks_headless(rel, out_dir)

            (assets_dir / EXPECTED_ASSET_SVGS[0]).write_text("<svg><text>Lux & Bel</text></svg>", encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[REG-EXP-04\].*XML"): tool.rasterize_and_validate_svg_assets(rel, out_dir)
            (assets_dir / EXPECTED_ASSET_SVGS[0]).write_text('<svg xmlns="http://www.w3.org/2000/svg"><text>One</text><text>Two</text></svg>', encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[REG-EXP-04\].*fewer than 4"): tool.rasterize_and_validate_svg_assets(rel, out_dir)
            (assets_dir / EXPECTED_ASSET_SVGS[0]).write_text(svg_ok, encoding="utf-8")
            pil_state["diff_sum"] = [0.0, 0.0, 0.0]
            with pytest.raises(ValueError, match=r"\[REG-EXP-04\].*blank-text"): tool.rasterize_and_validate_svg_assets(rel, out_dir)
            pil_state["diff_sum"] = [1250.0, 1250.0, 1250.0]
            mm_svg, mm_png = rel / "docs/portal/assets/sample_m1.svg", out_dir / "docs/portal/assets/sample_m1.png"
            mm_svg.parent.mkdir(parents=True, exist_ok=True); mm_svg.write_text(svg_ok.replace("1600", "1200").replace("900", "560"), encoding="utf-8")
            g5_mm = tool.rasterize_and_validate_svg_assets(rel, out_dir, svg_targets=[(mm_svg, mm_png)])
            assert g5_mm["pngs_validated"] == 1 and g5_mm["assets"][0]["size"] == [1200, 560] and mm_png.is_file()
            pil_state["diff_sum"] = [0.0, 0.0, 0.0]
            with pytest.raises(ValueError, match=r"\[REG-EXP-04\].*blank-text"): tool.rasterize_and_validate_svg_assets(rel, out_dir, svg_targets=[(mm_svg, mm_png)])
            pil_state["diff_sum"] = [1250.0, 1250.0, 1250.0]; mm_svg.write_text(svg_ok.replace("1600", "800").replace("900", "400"), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[REG-EXP-04\].*invalid viewBox"): tool.rasterize_and_validate_svg_assets(rel, out_dir, svg_targets=[(mm_svg, mm_png)])
            for bad_pil in ({"stddev": [0.0, 0.0, 0.0]}, {"stddev": [20.0, 20.0, 20.0], "size": (800, 600)}, {"stddev": [20.0, 20.0, 20.0], "size": (1600, 900), "payload": b"X" * 600000}):
                pil_state.update(bad_pil)
                with pytest.raises(ValueError, match=r"\[REG-EXP-04\]"): tool.rasterize_and_validate_svg_assets(rel, out_dir)

        # 4) Static verification of Dockerfile.sandbox, requirements-sandbox.txt (100% ==) and docker-compose.yml (profile sandbox)
        df_txt = Path("Dockerfile.sandbox").read_text(encoding="utf-8")
        assert "/opt/spark-jars" in df_txt and "/opt/spark-ivy" in df_txt and "spark-defaults.conf" in df_txt and "tools.sandbox_validator" in df_txt and _BANNED_CRS_TOK not in df_txt
        req_lines = [ln.split("#")[0].strip() for ln in Path("requirements-sandbox.txt").read_text(encoding="utf-8").splitlines() if ln.split("#")[0].strip()]
        assert len(req_lines) >= 20 and all("==" in r and not any(op in r for op in (">=", "~=", "<=")) for r in req_lines)
        gs = yaml.safe_load(Path("docker-compose.yml").read_text(encoding="utf-8"))["services"]["geo-sandbox"]
        assert gs["profiles"] == ["sandbox"] and gs["mem_limit"] == "8g" and gs["network_mode"] == "none"
