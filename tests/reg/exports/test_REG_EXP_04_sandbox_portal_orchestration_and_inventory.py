# tests/reg/exports/test_REG_EXP_04_sandbox_portal_orchestration_and_inventory.py

import ast, contextlib, csv, gzip, io, json, os, sys, types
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
from tools.mixins.sandbox_validator import (
    EXPECTED_ASSET_SVGS, INTERNAL_QA_NOTEBOOK_REL, PORTAL_CLIENT_NOTEBOOKS,
    PORTAL_ORDER, PORTAL_REQUIRED_KIT_FILES, PORTAL_SQL_TARGETS, TEST_GUIDE_REF,
)
from tools.sandbox_validator import SandboxValidatorTool, main as sandbox_main


class TestRegExp04SandboxPortalOrchestrationAndInventory(BaseGeoETLTest):
    """[REG-EXP-04] [GLOBAL-ARC-10] [GLOBAL-ARC-27] [GLOBAL-ARC-30] [GLOBAL-ARC-31] Per-portal orchestration, hygiene leak guards & command inventory."""

    def test_REG_EXP_04_sandbox_portal_orchestration_and_inventory(self) -> None:
        # 1) AST & fractal line budget checks on new/updated sandbox mixins
        orch_p = Path("tools/mixins/sandbox_validator/mixin_sandbox_portal_orchestrator.py")
        lake_p = Path("tools/mixins/sandbox_validator/mixin_sandbox_lakehouse_sql.py")
        orch_lines, lake_lines = orch_p.read_text(encoding="utf-8").splitlines(), lake_p.read_text(encoding="utf-8").splitlines()
        assert len(orch_lines) <= 195 and len(lake_lines) <= 212
        orch_tree = ast.parse("\n".join(orch_lines))
        cls_nodes = [n for n in orch_tree.body if isinstance(n, ast.ClassDef)]
        assert len(cls_nodes) == 1 and cls_nodes[0].name == "SandboxPortalOrchestratorMixin" and not cls_nodes[0].bases
        all_defs = [n for n in ast.walk(orch_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert 1 <= len(all_defs) <= 4 and len([n for n in cls_nodes[0].body if isinstance(n, ast.FunctionDef)]) == len(all_defs)

        # 2) Build realistic 4-portal autonomous release_v1.0 with hardlinked {portal}/data/ & _internal_qa (0 release/data/)
        rel, src_data, out_dir = self.tmp_path / "EXP_20261213_demo/release_v1.0", self.tmp_path / "src_data", self.tmp_path / "validation_out"
        assert "docs/PORTAL_OFFERS_AND_PRICING_MATRIX.md" in PORTAL_REQUIRED_KIT_FILES["snowflake"]
        kv_meta = {b"attribution": b"Overture CDLA-2.0", b"license": b"CDLA_2_0", b"schema_version": b"1.0.0", b"catalog_version": b"v1.0"}
        spine_rel = "data/canonical/pack_spine_res12/territory=sample_brussels_uccle/part-00000.parquet"
        spine_p = src_data / spine_rel
        spine_p.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.table({"h3_res12": pa.array([100, 200, 300], type=pa.int64()), "n_buildings": pa.array([1, 2, 3], type=pa.int32()), "qa_status_code": pa.array(["OK", "OK", "ENCLAVE_BARRIER"], type=pa.string())}).replace_schema_metadata(kv_meta), spine_p.as_posix())

        crs84 = pyproj.CRS.from_user_input("OGC:CRS84")
        polys = [Polygon([(4.35, 50.81), (4.36, 50.81), (4.36, 50.82), (4.35, 50.82)]), Polygon([(4.36, 50.81), (4.37, 50.81), (4.37, 50.82), (4.36, 50.82)])]
        rollup_paths: Dict[str, Dict[str, Path]] = {}
        for rk, col_k, hex_k in (("res9", "h3_res9", "h3_res9_hex"), ("res8", "h3_res8", "h3_res8_hex")):
            rpq, gpq = src_data / f"data/rollups/parquet/rollup_{rk}/territory=sample_brussels_uccle/rollup_{rk}.parquet", src_data / f"data/rollups/geoparquet/rollup_geo_{rk}/territory=sample_brussels_uccle/rollup_geo_{rk}.geoparquet"
            gpkg, cgz = src_data / f"data/rollups/gpkg/territory=sample_brussels_uccle/rollup_{rk}.gpkg", src_data / f"data/rollups/csv_gz/territory=sample_brussels_uccle/rollup_{rk}.csv.gz"
            for p in (rpq, gpq, gpkg, cgz):
                p.parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(pa.table({col_k: pa.array([10, 20], type=pa.int64()), hex_k: pa.array(["89a", "89b"], type=pa.string()), "n_buildings_sum": pa.array([3, 5], type=pa.int32())}).replace_schema_metadata(kv_meta), rpq.as_posix())
            gdf = gpd.GeoDataFrame({col_k: pa.array([10, 20], type=pa.int64()).to_pandas(), hex_k: ["89a", "89b"], "n_buildings_sum": pa.array([3, 5], type=pa.int32()).to_pandas()}, geometry=polys, crs=crs84)
            gdf.to_parquet(gpq.as_posix(), schema_version="1.1.0", write_covering_bbox=True)
            gtbl = pq.read_table(gpq.as_posix())
            gmd = dict(gtbl.schema.metadata or {})
            gobj = json.loads(gmd[b"geo"].decode("utf-8"))
            gobj["columns"]["geometry"]["crs"] = crs84.to_json_dict()
            gmd.update({**kv_meta, b"geo": json.dumps(gobj).encode("utf-8")})
            pq.write_table(gtbl.replace_schema_metadata(gmd), gpq.as_posix())
            gdf.to_file(gpkg.as_posix(), driver="GPKG", engine="pyogrio")
            with gzip.open(cgz, "wt", encoding="utf-8", newline="") as gfh:
                csv.writer(gfh).writerows([[col_k, hex_k, "n_buildings_sum"], [10, "89a", 3], [20, "89b", 5]])
            rollup_paths[rk] = {"pq": rpq, "gpq": gpq, "gpkg": gpkg, "csv": cgz}

        tpls = yaml.safe_load(Path("config/templates/exports/sql_and_notebook_templates.yaml").read_text(encoding="utf-8"))
        fmt = {"catalog_version": "v1.0", "schema_suffix": "V1_0", "s3_bucket_uri": "s3://geo-etl-commercial-eu-west-1", "s3_region": "eu-west-1"}
        svg_ok = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900"><rect width="1600" height="900" fill="#F8FAFC"/><text font-family="DejaVu Sans">Title</text><text font-family="DejaVu Sans">KPI 1</text><text font-family="DejaVu Sans">KPI 2</text><text font-family="DejaVu Sans">Legend</text></svg>'
        nb_ok = json.dumps({"nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": [{"cell_type": "code", "execution_count": None, "outputs": [], "source": ["x = 1"]}]})
        portal_fmts = {"snowflake": ["parquet_res12"], "datarade": ["parquet_res12", "geoparquet_res9", "gpkg_res9", "csv_res9"], "databricks": ["delta_res12"], "carto": ["geoparquet_res9", "geoparquet_res8", "parquet_res12"]}
        base_r = ["benelux_fr_de_corridor", "be_national", "lu_crossborder_basin"]
        portal_routed = {"snowflake": base_r, "datarade": [*base_r, "scheldt_brabant_crossborder", "eurometropole_lille_courtrai_tournai", "hainaut_namur_ardennes_crossborder"], "databricks": base_r, "carto": base_r}
        sample_slugs = ["sample_brussels_uccle", "sample_arlon_lux_border"]
        for portal in PORTAL_ORDER:
            pdir = rel / portal
            for rel_f in PORTAL_REQUIRED_KIT_FILES[portal]:
                fp = pdir / rel_f
                fp.parent.mkdir(parents=True, exist_ok=True)
                if rel_f.endswith(".svg"):
                    fp.write_text(svg_ok, encoding="utf-8")
                elif rel_f.endswith(".ipynb"):
                    fp.write_text(nb_ok, encoding="utf-8")
                elif rel_f.endswith(".sql"):
                    fp.write_text(str(tpls["sql"][fp.name]).format(**fmt), encoding="utf-8")
                elif rel_f == "docs/DATA_DICTIONARY.csv":
                    cols = ["h3_res12", "h3_res9", "h3_res9_hex", "n_buildings", "qa_status_code"] + (["h3_res8", "h3_res8_hex"] if portal == "carto" else [])
                    fp.write_text("col_name,public_dtype\n" + "\n".join(f"{c},VARCHAR" for c in cols) + "\n", encoding="utf-8")
                elif rel_f == "manifests/territory_boundaries.geojson":
                    fp.write_text('{"type":"FeatureCollection","crs_name":"OGC:CRS84","features":[]}\n', encoding="utf-8")
                elif rel_f != "manifests/release_manifest.json":
                    fp.write_text(f"# {portal} {rel_f} (sample_brussels_uccle ok)\n", encoding="utf-8")
            for svg_n in (*EXPECTED_ASSET_SVGS, *(f"05_map_{s}.svg" for s in portal_routed[portal])):
                sp = pdir / "assets" / svg_n; sp.parent.mkdir(parents=True, exist_ok=True); sp.write_text(svg_ok, encoding="utf-8")
            p_links: List[tuple[Path, Dict[str, Any]]] = [(spine_p, {"path": spine_rel, "num_rows": 3})]
            if portal == "datarade":
                p_links.extend([(rollup_paths["res9"]["pq"], {"path": rollup_paths["res9"]["pq"].relative_to(src_data).as_posix(), "num_rows": 2}), (rollup_paths["res9"]["gpq"], {"path": rollup_paths["res9"]["gpq"].relative_to(src_data).as_posix(), "num_rows": 2}), (rollup_paths["res9"]["gpkg"], {"path": rollup_paths["res9"]["gpkg"].relative_to(src_data).as_posix()}), (rollup_paths["res9"]["csv"], {"path": rollup_paths["res9"]["csv"].relative_to(src_data).as_posix()})])
            elif portal == "carto":
                for rk in ("res9", "res8"):
                    p_links.extend([(rollup_paths[rk]["pq"], {"path": rollup_paths[rk]["pq"].relative_to(src_data).as_posix(), "num_rows": 2}), (rollup_paths[rk]["gpq"], {"path": rollup_paths[rk]["gpq"].relative_to(src_data).as_posix(), "num_rows": 2})])
            for src_f, meta_e in p_links:
                dst_f = pdir / meta_e["path"]; dst_f.parent.mkdir(parents=True, exist_ok=True); os.link(src_f, dst_f)
            p_files = [m for _, m in p_links]
            (pdir / "manifests/release_manifest.json").write_text(json.dumps({"catalog_version": "v1.0", "release_mode": "COMMERCIAL", "portal": portal, "crs": "OGC:CRS84", "routed_territories": portal_routed[portal], "sample_territories": sample_slugs, "required_formats": portal_fmts[portal], "kit_files_count": 1, "data_files_count": len(p_files), "files_count": len(p_files), "files": p_files}), encoding="utf-8")
        for d in (rel / "manifests", rel / "reports", (rel / INTERNAL_QA_NOTEBOOK_REL).parent):
            d.mkdir(parents=True, exist_ok=True)
        (rel / "manifests/release_manifest.json").write_text(json.dumps({"catalog_version": "v1.0", "release_mode": "COMMERCIAL", "crs": "OGC:CRS84", "files_count": 1, "files": [{"path": f"snowflake/{spine_rel}", "num_rows": 3}]}), encoding="utf-8")
        (rel / "reports/commercial_lots_map.svg").write_text(svg_ok, encoding="utf-8"); (rel / INTERNAL_QA_NOTEBOOK_REL).write_text(nb_ok, encoding="utf-8")

        # 3) Stub external sandbox libs (Spark/Delta/PyIceberg/sqlglot/PIL/cairosvg/nbconvert); Gates 1a & 4 run 100% natively
        delta_written: Dict[str, int] = {}
        save_d: Any = lambda p, n: (getattr(Path(p) / "_delta_log", "mkdir")(parents=True, exist_ok=True), delta_written.setdefault(p, n))
        mk_w: Any = lambda n: types.SimpleNamespace(format=lambda _f: types.SimpleNamespace(option=lambda _a, _b: types.SimpleNamespace(option=lambda _c, _d: types.SimpleNamespace(option=lambda _e, _g: types.SimpleNamespace(mode=lambda _m: types.SimpleNamespace(save=lambda p: save_d(p, n)))))))
        fake_spark = types.SimpleNamespace(read=types.SimpleNamespace(parquet=lambda p: types.SimpleNamespace(schema=types.SimpleNamespace(fields=[types.SimpleNamespace(name="h3_res12", dataType="LongType")]), write=mk_w(sum(pq.read_metadata(x.as_posix()).num_rows for x in Path(p).glob("*.parquet")))), format=lambda _f: types.SimpleNamespace(load=lambda p: types.SimpleNamespace(count=lambda: delta_written[p]))), stop=lambda: None)
        fake_bldr: Any = types.SimpleNamespace()
        fake_bldr.appName = fake_bldr.master = lambda _x: fake_bldr
        fake_bldr.config = lambda _k, _v: fake_bldr
        fake_bldr.getOrCreate = lambda: fake_spark
        ice_store: List[Any] = []
        fake_ice = types.SimpleNamespace(create_namespace_if_not_exists=lambda _ns: None, create_table=lambda _n, schema: types.SimpleNamespace(append=lambda t: ice_store.append(t), scan=lambda: types.SimpleNamespace(to_arrow=lambda: ice_store[-1])))
        fake_sg, fake_sg_e = types.ModuleType("sqlglot"), types.ModuleType("sqlglot.errors")
        setattr(fake_sg_e, "ErrorLevel", types.SimpleNamespace(RAISE="RAISE"))
        setattr(fake_sg, "parse", lambda sql, read=None, error_level=None: [s.strip() for s in sql.split(";") if s.strip()])
        mk_img: Any = lambda: types.SimpleNamespace(size=(1600, 900), mode="RGBA", convert=lambda _m: types.SimpleNamespace(quantize=lambda colors=256: types.SimpleNamespace(save=lambda p, format="PNG", optimize=True: Path(p).write_bytes(b"P" * 512))))
        fake_pil, fake_img, fake_chops, fake_stat, fake_cairo = types.ModuleType("PIL"), types.ModuleType("PIL.Image"), types.ModuleType("PIL.ImageChops"), types.ModuleType("PIL.ImageStat"), types.ModuleType("cairosvg")
        setattr(fake_img, "open", lambda _p: contextlib.nullcontext(mk_img()))
        setattr(fake_chops, "difference", lambda _a, _b: "DIFF")
        setattr(fake_stat, "Stat", lambda im: types.SimpleNamespace(stddev=[35.0, 32.0, 29.0], sum=[900.0, 900.0, 900.0] if im == "DIFF" else [1.0, 1.0, 1.0]))
        setattr(fake_pil, "Image", fake_img)
        setattr(fake_pil, "ImageChops", fake_chops)
        setattr(fake_pil, "ImageStat", fake_stat)
        setattr(fake_cairo, "svg2png", lambda url=None, write_to=None, bytestring=None, output_width=1600, output_height=900: (Path(write_to).write_bytes(b"P" * 512) if write_to else b"P" * 512))
        fake_sub: Any = lambda cmd, **kw: ((Path(cmd[cmd.index("--output-dir") + 1]) / Path(cmd[-1]).name).write_text(json.dumps({"nbformat": 4, "cells": [{"cell_type": "code", "execution_count": 1, "outputs": []}]}), encoding="utf-8"), types.SimpleNamespace(returncode=0, stderr=""))[1]
        stubs = {
            "pyspark": types.ModuleType("pyspark"), "pyspark.sql": types.SimpleNamespace(SparkSession=types.SimpleNamespace(builder=fake_bldr)), "pyspark.sql.types": types.SimpleNamespace(ByteType=type("B", (), {}), ShortType=type("S", (), {})),
            "delta": types.SimpleNamespace(DeltaTable=types.SimpleNamespace(isDeltaTable=lambda _s, p: (Path(p) / "_delta_log").is_dir()), configure_spark_with_delta_pip=lambda b: b),
            "pyiceberg": types.ModuleType("pyiceberg"), "pyiceberg.io": types.ModuleType("pyiceberg.io"), "pyiceberg.io.pyarrow": types.SimpleNamespace(pyarrow_to_schema=lambda sc: sc), "pyiceberg.catalog": types.ModuleType("pyiceberg.catalog"), "pyiceberg.catalog.sql": types.SimpleNamespace(SqlCatalog=lambda *_a, **_kw: fake_ice),
            "sqlglot": fake_sg, "sqlglot.errors": fake_sg_e, "PIL": fake_pil, "PIL.Image": fake_img, "PIL.ImageChops": fake_chops, "PIL.ImageStat": fake_stat, "cairosvg": fake_cairo,
        }
        tool = SandboxValidatorTool(root_dir=Path("."), config=self.config)
        with patch.dict(sys.modules, stubs), patch("tools.mixins.sandbox_validator.mixin_sandbox_lakehouse_sql.subprocess.run", side_effect=fake_sub):
            rep = tool.execute(release_dir=rel, out_dir=out_dir, portals="all", sample_only=True)
            assert rep["status"] == "PASS" and rep["global_status"] == "PASS" and rep["exit_code"] == 0 and rep["test_guide_ref"] == TEST_GUIDE_REF
            assert set(rep["command_inventory"].keys()) == {"make_sandbox_build", "make_sandbox_validate", "docker_compose_cmd", "docker_run_cmd", "validator_cli_cmd"}
            assert rep["portals"]["snowflake"]["gates"]["1b"]["iceberg_table_rows"] == 3 and rep["portals"]["snowflake"]["gates"]["1b"]["delta_tables_verified"] == 0
            assert rep["portals"]["databricks"]["gates"]["1b"]["delta_tables_verified"] == 1 and rep["portals"]["databricks"]["gates"]["1b"]["iceberg_schemas_checked"] == 0
            assert rep["portals"]["datarade"]["gates"]["1b"]["status"] == "SKIPPED" and rep["portals"]["carto"]["gates"]["1b"]["status"] == "SKIPPED"
            assert rep["portals"]["datarade"]["gates"]["2"]["status"] == "SKIPPED" and all(rep["portals"][p]["gates"]["2"]["status"] == "PASS" for p in ("snowflake", "databricks", "carto"))
            assert all(rep["portals"][p]["gates"]["3"]["status"] == "PASS" for p in ("snowflake", "databricks")) and all(rep["portals"][p]["gates"]["3"]["status"] == "SKIPPED" for p in ("datarade", "carto"))
            assert rep["portals"]["datarade"]["gates"]["4"]["gpkg_and_csv"]["csv_gz_files"] == 1 and rep["portals"]["carto"]["gates"]["4"]["geoparquet"]["geoparquet_files"] == 2
            assert rep["portals"]["snowflake"]["gates"]["4"]["status"] == "SKIPPED" and rep["portals"]["databricks"]["gates"]["4"]["status"] == "SKIPPED"
            exp_pngs = {"snowflake": 10, "datarade": 13, "databricks": 10, "carto": 10}
            assert len(EXPECTED_ASSET_SVGS) == 6 and all(rep["portals"][p]["gates"]["5"]["pngs_validated"] == exp_pngs[p] for p in PORTAL_ORDER) and rep["internal_qa"]["gates"]["5"]["pngs_validated"] == 1 and sum(rep["portals"][p]["gates"]["5"]["pngs_validated"] for p in PORTAL_ORDER) + 1 == 44
            assert (out_dir / "_internal_qa/reports/commercial_lots_map.png").is_file() and (out_dir / "_internal_qa/executed_notebooks/executive_demo.ipynb").is_file()

            # 4) CLI --portals subset + --skip-spark + Fail-Fast unknown portal
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = sandbox_main(["--release-dir", rel.as_posix(), "--out-dir", (self.tmp_path / "cli_out").as_posix(), "--portals", "snowflake,carto", "--gates", "1a,2,5", "--skip-spark", "--json"])
            cli_doc = json.loads(buf.getvalue())
            assert rc == 0 and cli_doc["portals_requested"] == ["snowflake", "carto"] and cli_doc["portals"]["snowflake"]["gates"]["1b"]["status"] == "SKIPPED"
            with pytest.raises(ValueError, match=r"\[REG-EXP-04\]"):
                sandbox_main(["--release-dir", rel.as_posix(), "--out-dir", out_dir.as_posix(), "--portals", "unknown"])

            # 5) Four Fail-Fast hygiene guards: cross-portal leak, uccle_churchill, banned internal col & broken SVG XML
            for leak_p, p_name, content, rx in (
                (rel / "snowflake/manifests/delta_sharing_config.json", "snowflake", "{}", r"\[REG-EXP-04\]"),
                (rel / "datarade/sql/leak.sql", "datarade", "SELECT 1;", r"\[REG-EXP-04\]"),
                (rel / "carto/notebooks/executive_demo.ipynb", "carto", nb_ok, r"\[REG-EXP-04\]"),
                (rel / "snowflake/assets/05a_corridor_and_countries.svg", "snowflake", svg_ok, r"\[REG-EXP-04\].*legacy_05_asset"),
            ):
                leak_p.parent.mkdir(parents=True, exist_ok=True); leak_p.write_text(content, encoding="utf-8")
                with pytest.raises(RuntimeError, match=rx):
                    tool.execute(release_dir=rel, out_dir=self.tmp_path / f"fail_{p_name}_{leak_p.stem}", portals=p_name, gates="1a")
                leak_p.unlink()
            miss_map = rel / "snowflake/assets/05_map_be_national.svg"; miss_map.unlink()
            with pytest.raises(RuntimeError, match=r"\[REG-EXP-04\].*missing_territory_map"):
                tool.execute(release_dir=rel, out_dir=self.tmp_path / "fail_miss_map", portals="snowflake", gates="1a")
            miss_map.write_text(svg_ok, encoding="utf-8")
            dr_mf_p, sf_mf_p = rel / "datarade/manifests/release_manifest.json", rel / "snowflake/manifests/release_manifest.json"
            dr_mf_bad, sf_mf_bad = json.loads(dr_mf_p.read_text(encoding="utf-8")), json.loads(sf_mf_p.read_text(encoding="utf-8"))
            dr_mf_bad["files"].append({"path": rollup_paths["res8"]["gpkg"].relative_to(src_data).as_posix()}); dr_mf_bad["files_count"] = len(dr_mf_bad["files"])
            sf_mf_bad["files"].append({"path": f"../{spine_rel}"}); sf_mf_bad["files_count"] = len(sf_mf_bad["files"])
            svg_low_txt = '<svg xmlns="http://www.w3.org/2000/svg"><text>Only</text><text>Two</text></svg>'
            for mut_p, p_name, bad_txt, rx in (
                (rel / "snowflake/docs/CHANGELOG.md", "snowflake", "Overture dataset: uccle_churchill\n", r"\[REG-EXP-04\]"),
                (rel / "carto/docs/DATA_DICTIONARY.csv", "carto", (rel / "carto/docs/DATA_DICTIONARY.csv").read_text(encoding="utf-8") + "ov_id,VARCHAR\nmagnet_id,VARCHAR\n", r"\[REG-EXP-04\]"),
                (rel / "snowflake/reports/coverage_map_snowflake.svg", "snowflake", "<svg><text>Lux & Bel</text></svg>", r"\[REG-EXP-04\]"),
                (rel / "snowflake/reports/coverage_map_snowflake.svg", "snowflake", svg_low_txt, r"\[REG-EXP-04\].*svg_insufficient_text"),
                (rel / "reports/commercial_lots_map.svg", "snowflake", "<svg><text>Lux & Bel</text></svg>", r"\[REG-EXP-04\]"),
                (rel / "reports/commercial_lots_map.svg", "snowflake", svg_low_txt, r"\[REG-EXP-04\].*fewer than 4"),
                (rel / "snowflake/reports/coverage_map_snowflake.svg", "snowflake", svg_ok.replace("</svg>", '<text paint-order="stroke">Bad</text></svg>'), r"\[REG-EXP-04\].*svg_banned_paint_order"),
                (dr_mf_p, "datarade", json.dumps(dr_mf_bad), r"\[REG-EXP-04\].*unrouted_rollup_res8"),
                (sf_mf_p, "snowflake", json.dumps(sf_mf_bad), r"\[REG-EXP-04\].*external_data_ref"),
            ):
                orig = mut_p.read_text(encoding="utf-8"); mut_p.write_text(bad_txt, encoding="utf-8")
                with pytest.raises(RuntimeError, match=rx):
                    tool.execute(release_dir=rel, out_dir=self.tmp_path / f"fail_{mut_p.stem}_{len(bad_txt)}", portals=p_name, gates="1a")
                mut_p.write_text(orig, encoding="utf-8")
            for setup_fn, undo_fn, rx, tag in (
                (lambda: (rel / "snowflake/data").rename(rel / "snowflake/_data_tmp"), lambda: (rel / "snowflake/_data_tmp").rename(rel / "snowflake/data"), r"\[REG-EXP-04\].*missing_autonomous_data_dir", "miss_data"),
                (lambda: (rel / "data").mkdir(), lambda: (rel / "data").rmdir(), r"\[REG-EXP-04\].*forbidden_shared_data_dir", "shared_data"),
            ):
                setup_fn()
                with pytest.raises(RuntimeError, match=rx):
                    tool.execute(release_dir=rel, out_dir=self.tmp_path / f"fail_{tag}", portals="snowflake", gates="1a")
                undo_fn()
            assert len(PORTAL_SQL_TARGETS["snowflake"]) == 2 and len(PORTAL_CLIENT_NOTEBOOKS["databricks"]) == 1
