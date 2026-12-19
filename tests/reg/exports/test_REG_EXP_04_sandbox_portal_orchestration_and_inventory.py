# tests/reg/exports/test_REG_EXP_04_sandbox_portal_orchestration_and_inventory.py

import ast, contextlib, csv, gzip, io, json, sys, types
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch
import geopandas as gpd, pyarrow as pa, pyarrow.parquet as pq, pyproj, pytest
from shapely.geometry import Polygon

from core.mixins.exp_assemble_portal_kits_and_map.mixin_datarade_html_portal import ROLLUP_RES9_AGG_SPEC
from tests.base_test import BaseGeoETLTest
from tools.mixins.sandbox_validator import (
    EXPECTED_ASSET_SVGS, INTERNAL_QA_NOTEBOOK_REL, PORTAL_CLIENT_NOTEBOOKS,
    PORTAL_REQUIRED_KIT_FILES, PORTAL_SQL_TARGETS, TEST_GUIDE_REF,
)
from tools.sandbox_validator import SandboxValidatorTool, main as sandbox_main


class TestRegExp04SandboxPortalOrchestrationAndInventory(BaseGeoETLTest):
    """[REG-EXP-04] [GLOBAL-ARC-10] [GLOBAL-ARC-27] [GLOBAL-ARC-30] [GLOBAL-ARC-31] Datarade flat portal orchestration, hygiene & flat_portal guards."""

    def test_REG_EXP_04_sandbox_portal_orchestration_and_inventory(self) -> None:
        # 1) AST & fractal line budget checks on sandbox mixins (incl. SandboxFlatPortalMixin)
        for rel_mx, cls_name, max_l, min_d in (
            ("tools/mixins/sandbox_validator/mixin_sandbox_portal_orchestrator.py", "SandboxPortalOrchestratorMixin", 210, 1),
            ("tools/mixins/sandbox_validator/mixin_sandbox_gis_assets.py", "SandboxGisAssetsMixin", 250, 1),
            ("tools/mixins/sandbox_validator/mixin_sandbox_lakehouse_sql.py", "SandboxLakehouseSqlMixin", 250, 1),
            ("tools/mixins/sandbox_validator/mixin_sandbox_flat_portal.py", "SandboxFlatPortalMixin", 175, 3),
            ("tools/mixins/sandbox_validator/mixin_sandbox_business_sql.py", "SandboxBusinessSqlMixin", 210, 3),
        ):
            mx_lines = Path(rel_mx).read_text(encoding="utf-8").splitlines()
            assert len(mx_lines) <= max_l
            mx_tree = ast.parse("\n".join(mx_lines))
            cls_nodes = [n for n in mx_tree.body if isinstance(n, ast.ClassDef)]
            assert len(cls_nodes) == 1 and cls_nodes[0].name == cls_name and not cls_nodes[0].bases
            all_defs = [n for n in ast.walk(mx_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            assert min_d <= len(all_defs) <= 4 and len([n for n in cls_nodes[0].body if isinstance(n, ast.FunctionDef)]) == len(all_defs)

        # 2) Build realistic mono-portal Datarade flat 01..06 release_v1.0 (0 snowflake/databricks/carto, 0 canonical/rollups, 0 release/data/)
        rel, out_dir = self.tmp_path / "EXP_20261214_demo/release_v1.0", self.tmp_path / "validation_out"; pdir = rel / "datarade"
        sku_dir = pdir / "data/free_sample/sample_brussels_uccle/FREE_SAMPLE"; sku_dir.mkdir(parents=True, exist_ok=True)
        kv_meta = {b"attribution": b"Overture CDLA-2.0", b"license": b"CDLA_2_0", b"schema_version": b"1.0.0", b"catalog_version": b"v1.0"}
        p_01, p_04 = sku_dir / "sample_01_address_grid_res12.parquet", sku_dir / "sample_04_urban_poles_ref.parquet"
        p_gpq, p_gpkg, p_csv = sku_dir / "sample_06_neighborhood_res9.geoparquet", sku_dir / "sample_06_neighborhood_res9.gpkg", sku_dir / "sample_06_neighborhood_res9.csv.gz"
        pq.write_table(pa.table({"h3_res12": pa.array([100, 200, 300], type=pa.int64()), "n_buildings": pa.array([1, 2, 3], type=pa.int32()), "qa_status_code": pa.array(["OK", "OK", "ENCLAVE_BARRIER"], type=pa.string())}).replace_schema_metadata(kv_meta), p_01.as_posix())
        pq.write_table(pa.table({"pole_id": pa.array(["p1", "p2"], type=pa.string()), "pole_lat": pa.array([50.81, 50.82], type=pa.float32())}).replace_schema_metadata(kv_meta), p_04.as_posix())
        crs84 = pyproj.CRS.from_user_input("OGC:CRS84")
        polys = [Polygon([(4.35, 50.81), (4.36, 50.81), (4.36, 50.82), (4.35, 50.82)]), Polygon([(4.36, 50.81), (4.37, 50.81), (4.37, 50.82), (4.36, 50.82)])]
        gdf = gpd.GeoDataFrame({"h3_res9": pa.array([10, 20], type=pa.int64()).to_pandas(), "h3_res9_hex": ["89a", "89b"], "n_buildings_sum": pa.array([3, 5], type=pa.int32()).to_pandas()}, geometry=polys, crs=crs84)
        gdf.to_parquet(p_gpq.as_posix(), schema_version="1.1.0", write_covering_bbox=True)
        gtbl = pq.read_table(p_gpq.as_posix()); gmd = dict(gtbl.schema.metadata or {}); gobj = json.loads(gmd[b"geo"].decode("utf-8"))
        gobj["columns"]["geometry"]["crs"] = crs84.to_json_dict(); gmd.update({**kv_meta, b"geo": json.dumps(gobj).encode("utf-8")})
        pq.write_table(gtbl.replace_schema_metadata(gmd), p_gpq.as_posix())
        gdf.to_file(p_gpkg.as_posix(), driver="GPKG", engine="pyogrio")
        with gzip.open(p_csv, "wt", encoding="utf-8", newline="") as gfh:
            csv.writer(gfh).writerows([["h3_res9", "h3_res9_hex", "n_buildings_sum"], [10, "89a", 3], [20, "89b", 5]])
        for pq_f in (p_01, p_04, p_gpq):
            pq_f.with_suffix(".txt").write_text(f"QA AUDIT {pq_f.name} | OGC:CRS84 | rows ok\n", encoding="utf-8")

        svg_ok = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900"><rect width="1600" height="900" fill="#F8FAFC"/><text font-family="DejaVu Sans">Title</text><text font-family="DejaVu Sans">KPI 1</text><text font-family="DejaVu Sans">KPI 2</text><text font-family="DejaVu Sans">Legend</text></svg>'
        nb_ok = json.dumps({"nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": [{"cell_type": "code", "execution_count": None, "outputs": [], "source": ["x = 1"]}]})
        routed = ["benelux_fr_de_corridor", "be_national", "lu_crossborder_basin", "scheldt_brabant_crossborder", "eurometropole_lille_courtrai_tournai", "hainaut_namur_ardennes_crossborder"]
        samples = ["sample_brussels_uccle", "sample_arlon_lux_border"]
        assert len(PORTAL_REQUIRED_KIT_FILES["datarade"]) == 16
        s1_p, s4_p = "data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.parquet", "data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_04_urban_poles_ref.parquet"
        s6_p = "data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_06_neighborhood_res9.geoparquet"
        q_items = tuple((f"m{i}", f"SELECT a.h3_res12, p.pole_id FROM read_parquet('{s1_p}') a CROSS JOIN read_parquet('{s4_p}') p WHERE a.n_buildings >= {i % 3 + 1} LIMIT {i};", f"SELECT a.h3_res12, p.pole_id FROM read_parquet('{s1_p}') a CROSS JOIN read_parquet('{s4_p}') p WHERE a.n_buildings >= {i % 3 + 1} ORDER BY 1 LIMIT {i};") for i in range(1, 6)) + (("m6", f"SELECT g.h3_res9_hex, g.n_buildings_sum FROM read_parquet('{s6_p}') g CROSS JOIN read_parquet('{s1_p}') a LIMIT 2;", f"SELECT g.h3_res9_hex, g.n_buildings_sum FROM read_parquet('{s6_p}') g CROSS JOIN read_parquet('{s1_p}') a ORDER BY 1 LIMIT 2;"),)
        svg_mm = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 560" width="1200" height="560"><defs><clipPath id="c1"><rect x="16" y="82" width="780" height="462"/></clipPath></defs><rect width="1200" height="560" fill="#F8FAFC"/><g clip-path="url(#c1)"><circle cx="200" cy="200" r="7" fill="#2563EB"/></g><text font-family="DejaVu Sans">dr_sample_brussels_free</text><text font-family="DejaVu Sans">Question</text><text font-family="DejaVu Sans">Top Preview Locations</text><text font-family="DejaVu Sans">1. Top 1</text></svg>'
        mm_dir = pdir / "docs/portal/assets"; mm_dir.mkdir(parents=True, exist_ok=True)
        for qid, _, _ in q_items: (mm_dir / f"dr_sample_brussels_free_{qid}.svg").write_text(svg_mm, encoding="utf-8"); (mm_dir / f"dr_sample_brussels_free_{qid}_alt.svg").write_text(svg_mm, encoding="utf-8")
        biz_md = "# Business SQL\n| 1 | [`dr_sample_brussels_free`](portal/sample_brussels_uccle/free_sample/FREE_SAMPLE/index.html) |\n\n## Showcase SQL & Top-10 Previews (12 Blocks)\n\n" + "\n\n".join(f"### [dr_sample_brussels_free] {qid} — Question {qid}\n- **Business and Commercial Value**: This demonstrates value {qid}\n```sql\n{q}\n```\n| col |\n| --- |\n| 1 |\n![Visual Preview — {qid}](portal/assets/dr_sample_brussels_free_{qid}.svg)\n\n### [dr_sample_brussels_free] {qid}_alt — Quick Alternative: alt {qid}\n- **Business and Commercial Value**: This demonstrates value {qid}\n```sql\n{qa}\n```\n| col |\n| --- |\n| 1 |\n![Visual Preview — {qid}_alt](portal/assets/dr_sample_brussels_free_{qid}_alt.svg)" for qid, q, qa in q_items) + "\n"
        dd_hdr = "col_name,block_id,pack_sku,tier_min,verticals_pipe,public_dtype,rollup_agg_rule,license_tag,qa_policy,unit,description"
        dd_r12 = [f"{c},B1_SPINE,{pk},FREE_SAMPLE,V1,VARCHAR,NONE,CDLA_2_0,ok,val,Desc {c}" for c, pk in (("h3_res12", "01_address_grid_res12"), ("n_buildings", "01_address_grid_res12"), ("qa_status_code", "01_address_grid_res12"), ("pole_id", "04_urban_poles_ref"), ("pole_lat", "04_urban_poles_ref"))]
        dd_r9 = [f"{c},ROLLUP_BI,06_neighborhood_res9,DISCOVERY,ALL,{dt},ROLLUP,{lc},rollup,val,Desc {c}" for c, dt, _, lc in ROLLUP_RES9_AGG_SPEC]
        for rel_f in PORTAL_REQUIRED_KIT_FILES["datarade"]:
            fp = pdir / rel_f; fp.parent.mkdir(parents=True, exist_ok=True)
            if rel_f.endswith(".svg"): fp.write_text(svg_ok, encoding="utf-8")
            elif rel_f == "docs/DATA_DICTIONARY.csv": fp.write_text("\n".join([dd_hdr, *dd_r12, *dd_r9]) + "\n", encoding="utf-8")
            elif rel_f == "docs/BUSINESS_USE_CASES_AND_SQL.md": fp.write_text(biz_md, encoding="utf-8")
            elif rel_f == "manifests/territory_boundaries.geojson": fp.write_text('{"type":"FeatureCollection","crs_name":"OGC:CRS84","features":[]}\n', encoding="utf-8")
            elif rel_f == "docs/portal/style.css": fp.write_text(":root{--bg:#0B1120;--cyan:#22D3EE;}body{background:var(--bg);color:#F8FAFC;}\n", encoding="utf-8")
            elif rel_f == "docs/portal/index.html": fp.write_text('<!DOCTYPE html><html><head><link rel="stylesheet" href="style.css"></head><body><a href="sample_brussels_uccle/index.html">Sample</a><a href="../DATA_DICTIONARY.csv">Dict</a><a href="../BUSINESS_USE_CASES_AND_SQL.md">SQL</a></body></html>\n', encoding="utf-8")
            elif rel_f not in ("manifests/release_manifest.json", "manifests/s3_upload_manifest.json"): fp.write_text(f"# datarade {rel_f} (sample_brussels_uccle ok)\n", encoding="utf-8")
        mk_c: Any = lambda items: "".join(f'<div class="sql-card" id="sql-{qid}"><button type="button" class="copy-sql-btn">Copy SQL</button><a class="tbl-link" href="sample_01_address_grid_res12.html"><code>t1</code></a><a class="tbl-link" href="sample_04_urban_poles_ref.html"><code>t4</code></a><ul class="angle-list"><li><span class="angle-pill">PropTech</span><span class="angle-desc">Urban insight</span></li></ul><pre class="sql-block"><code>{q}</code></pre><table class="sql-preview-tbl"><thead><tr><th>c</th></tr></thead><tbody><tr><td>1</td></tr></tbody></table><figure class="sql-map"><img src="../../../assets/dr_sample_brussels_free_{qid}.svg" alt="m"></figure><div class="sql-alt"><button type="button" class="copy-sql-btn">Copy SQL</button><pre class="sql-block"><code>{qa}</code></pre><table class="sql-preview-tbl"><thead><tr><th>c</th></tr></thead><tbody><tr><td>1</td></tr></tbody></table><figure class="sql-map"><img src="../../../assets/dr_sample_brussels_free_{qid}_alt.svg" alt="a"></figure></div></div>' for qid, q, qa in items)
        fs_d, l5_lnk = pdir / "docs/portal/sample_brussels_uccle/free_sample/FREE_SAMPLE", '<a class="tbl-link" href="index.html#sql-m1"><code>M1</code></a>'
        for hp, body in (
            (pdir / "docs/portal/sample_brussels_uccle/index.html", '<a href="../index.html">Home</a><a href="free_sample/index.html">Free</a>'),
            (pdir / "docs/portal/sample_brussels_uccle/free_sample/index.html", '<a href="FREE_SAMPLE/index.html">SKU</a>'),
            (fs_d / "index.html", '<a href="sample_01_address_grid_res12.html">Tbl</a>' + mk_c(q_items)),
            (fs_d / "sample_01_address_grid_res12.html", '<a href="../../../../../data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.txt">Audit</a>' + l5_lnk),
            (fs_d / "sample_04_urban_poles_ref.html", l5_lnk),
            (fs_d / "sample_06_neighborhood_res9.html", l5_lnk),
        ):
            hp.parent.mkdir(parents=True, exist_ok=True); hp.write_text(f"<!DOCTYPE html><html><body>{body}</body></html>\n", encoding="utf-8")
        for svg_n in (*EXPECTED_ASSET_SVGS, *(f"05_map_{s}.svg" for s in routed)):
            sp = pdir / "assets" / svg_n; sp.parent.mkdir(parents=True, exist_ok=True); sp.write_text(svg_ok, encoding="utf-8")

        s3_base = "s3://isfyou-geo-etl-commercial-eu-central-1/release_v1.0/datarade"
        s3_entries: List[Dict[str, Any]] = []
        p_files: List[Dict[str, Any]] = [{"path": "docs/CHANGELOG.md", "artifact_role": "portal_kit_doc"}]
        for df in sorted((pdir / "data").rglob("*")):
            if not df.is_file(): continue
            rp = df.relative_to(pdir).as_posix()
            if df.suffix == ".txt":
                tgt = df.with_suffix(".geoparquet" if df.with_suffix(".geoparquet").is_file() else ".parquet").relative_to(pdir).as_posix()
                s3_entries.append({"path": rp, "artifact_role": "qa_companion_txt", "upload_to_client_s3": False, "s3_uri": None, "target_deliverable_path": tgt})
                p_files.append({"path": rp, "artifact_role": "qa_companion_txt"})
            else:
                comp = Path(rp).with_suffix(".txt").as_posix() if df.suffix in (".parquet", ".geoparquet") else None
                s3_entries.append({"path": rp, "artifact_role": "deliverable", "upload_to_client_s3": True, "s3_uri": f"{s3_base}/{rp}", "companion_txt_path": comp})
                ent: Dict[str, Any] = {"path": rp, "artifact_role": "deliverable"}
                if df.suffix in (".parquet", ".geoparquet"): ent["num_rows"] = int(pq.read_metadata(df.as_posix()).num_rows)
                p_files.append(ent)
        s3_mf_p = pdir / "manifests/s3_upload_manifest.json"
        s3_doc = {"portal": "datarade", "deliverables_count": 5, "qa_companions_count": 3, "files_count": len(s3_entries), "files": s3_entries}
        s3_mf_p.write_text(json.dumps(s3_doc), encoding="utf-8")
        dr_mf_p = pdir / "manifests/release_manifest.json"
        dr_mf_doc = {"catalog_version": "v1.0", "release_mode": "COMMERCIAL", "portal": "datarade", "crs": "OGC:CRS84", "routed_territories": routed, "sample_territories": samples, "required_formats": ["parquet_res12", "geoparquet_res9", "gpkg_res9", "csv_res9"], "kit_files_count": 1, "data_files_count": 8, "files_count": len(p_files), "files": p_files}
        dr_mf_p.write_text(json.dumps(dr_mf_doc), encoding="utf-8")
        for d in (rel / "manifests", rel / "reports", (rel / INTERNAL_QA_NOTEBOOK_REL).parent):
            d.mkdir(parents=True, exist_ok=True)
        (rel / "manifests/release_manifest.json").write_text(json.dumps({"catalog_version": "v1.0", "release_mode": "COMMERCIAL", "crs": "OGC:CRS84", "files_count": 1, "files": [{"path": f"datarade/{p_01.relative_to(pdir).as_posix()}", "num_rows": 3}]}), encoding="utf-8")
        (rel / "reports/commercial_lots_map.svg").write_text(svg_ok, encoding="utf-8"); (rel / INTERNAL_QA_NOTEBOOK_REL).write_text(nb_ok, encoding="utf-8")

        # 3) Stub PIL/cairosvg/nbconvert only; Gates 1a, 4 & flat_portal run 100% natively
        png_sizes: Any = {}
        mk_img: Any = lambda p: types.SimpleNamespace(size=png_sizes.get(str(p), (1600, 900)), mode="RGBA", convert=lambda _m: types.SimpleNamespace(quantize=lambda colors=256: types.SimpleNamespace(save=lambda q, format="PNG", optimize=True: Path(q).write_bytes(b"P" * 512))))
        fake_pil, fake_img, fake_chops, fake_stat, fake_cairo = types.ModuleType("PIL"), types.ModuleType("PIL.Image"), types.ModuleType("PIL.ImageChops"), types.ModuleType("PIL.ImageStat"), types.ModuleType("cairosvg")
        setattr(fake_img, "open", lambda p: contextlib.nullcontext(mk_img(p))); setattr(fake_chops, "difference", lambda _a, _b: "DIFF")
        setattr(fake_stat, "Stat", lambda im: types.SimpleNamespace(stddev=[35.0, 32.0, 29.0], sum=[900.0, 900.0, 900.0] if im == "DIFF" else [1.0, 1.0, 1.0]))
        setattr(fake_pil, "Image", fake_img); setattr(fake_pil, "ImageChops", fake_chops); setattr(fake_pil, "ImageStat", fake_stat)
        setattr(fake_cairo, "svg2png", lambda url=None, write_to=None, bytestring=None, output_width=1600, output_height=900: (png_sizes.__setitem__(str(write_to), (output_width, output_height)), Path(write_to).write_bytes(b"P" * 512))[1] if write_to else b"P" * 512)
        fake_sub: Any = lambda cmd, **kw: ((Path(cmd[cmd.index("--output-dir") + 1]) / Path(cmd[-1]).name).write_text(json.dumps({"nbformat": 4, "cells": [{"cell_type": "code", "execution_count": 1, "outputs": []}]}), encoding="utf-8"), types.SimpleNamespace(returncode=0, stderr=""))[1]
        stubs = {"PIL": fake_pil, "PIL.Image": fake_img, "PIL.ImageChops": fake_chops, "PIL.ImageStat": fake_stat, "cairosvg": fake_cairo}
        tool = SandboxValidatorTool(root_dir=Path("."), config=self.config)
        with patch.dict(sys.modules, stubs), patch("tools.mixins.sandbox_validator.mixin_sandbox_lakehouse_sql.subprocess.run", side_effect=fake_sub):
            rep = tool.execute(release_dir=rel, out_dir=out_dir, portals="datarade", sample_only=True)
            assert rep["status"] == "PASS" and rep["global_status"] == "PASS" and rep["exit_code"] == 0 and rep["test_guide_ref"] == TEST_GUIDE_REF
            assert set(rep["command_inventory"].keys()) == {"make_sandbox_build", "make_sandbox_validate", "docker_compose_cmd", "docker_run_cmd", "validator_cli_cmd"}
            dr_g = rep["portals"]["datarade"]["gates"]
            assert dr_g["hygiene"]["status"] == "PASS" and dr_g["flat_portal"]["status"] == "PASS" and dr_g["flat_portal"]["business_sql"]["status"] == "PASS" and dr_g["1a"]["status"] == "PASS"
            assert dr_g["flat_portal"]["business_sql"]["route_links_count"] == 1 and dr_g["flat_portal"]["business_sql"]["svg_minimaps_validated"] == 12 and dr_g["flat_portal"]["business_sql"]["markdown_queries_count"] == 12
            assert all(dr_g[g]["status"] == "SKIPPED" for g in ("1b", "2", "3"))
            assert dr_g["4"]["status"] == "PASS" and dr_g["4"]["geoparquet"]["geoparquet_files"] == 1 and dr_g["4"]["gpkg_and_csv"]["csv_gz_files"] == 1 and dr_g["4"]["gpkg_and_csv"]["gpkg_files"] == 1
            assert dr_g["5"]["pngs_validated"] == 25 and rep["internal_qa"]["gates"]["5"]["pngs_validated"] == 1 and (out_dir / "datarade/docs/portal/assets/dr_sample_brussels_free_m1.png").is_file() and any(a["png"] == "dr_sample_brussels_free_m1.png" and a["size"] == [1200, 560] for a in dr_g["5"]["assets"])
            assert (out_dir / "_internal_qa/reports/commercial_lots_map.png").is_file() and (out_dir / "_internal_qa/executed_notebooks/executive_demo.ipynb").is_file()

            # 4) CLI default --portals (datarade) + Fail-Fast unknown portal
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = sandbox_main(["--release-dir", rel.as_posix(), "--out-dir", (self.tmp_path / "cli_out").as_posix(), "--gates", "1a,4,5", "--skip-spark", "--json"])
            cli_doc = json.loads(buf.getvalue())
            assert rc == 0 and cli_doc["portals_requested"] == ["datarade"] and cli_doc["portals"]["datarade"]["gates"]["flat_portal"]["status"] == "PASS"
            with pytest.raises(ValueError, match=r"\[REG-EXP-04\]"):
                sandbox_main(["--release-dir", rel.as_posix(), "--out-dir", out_dir.as_posix(), "--portals", "unknown"])

            # 5) Fail-Fast flat_portal, Gate 4b parity & hygiene negative guards
            for leak_p, content, rx in ((pdir / "sql/leak.sql", "SELECT 1;", r"forbidden_sql_dir"), (pdir / "notebooks/nb.ipynb", nb_ok, r"forbidden_notebooks_dir"), (pdir / "assets/05a_legacy.svg", svg_ok, r"legacy_05_asset")):
                leak_p.parent.mkdir(parents=True, exist_ok=True); leak_p.write_text(content, encoding="utf-8")
                with pytest.raises(RuntimeError, match=rx):
                    tool.execute(release_dir=rel, out_dir=self.tmp_path / f"fail_{leak_p.stem}", portals="datarade", gates="1a")
                leak_p.unlink()
                if leak_p.parent.name in ("sql", "notebooks"): leak_p.parent.rmdir()
            for setup_fn, undo_fn, rx, tag, gates_s in (
                (lambda: (rel / "snowflake").mkdir(), lambda: (rel / "snowflake").rmdir(), r"inactive_portal_dir:snowflake", "inact_sf", "1a"),
                (lambda: (pdir / "data/canonical").mkdir(), lambda: (pdir / "data/canonical").rmdir(), r"forbidden_legacy_dir:data/canonical", "leg_can", "1a"),
                (lambda: (pdir / "data/rollups").mkdir(), lambda: (pdir / "data/rollups").rmdir(), r"forbidden_legacy_dir:data/rollups", "leg_rol", "1a"),
                (lambda: p_01.with_suffix(".txt").rename(p_01.with_suffix(".txt.bak")), lambda: p_01.with_suffix(".txt.bak").rename(p_01.with_suffix(".txt")), r"missing_companion_txt", "miss_txt", "1a"),
                (lambda: (sku_dir / "orphan_extra.txt").write_text("x", encoding="utf-8"), lambda: (sku_dir / "orphan_extra.txt").unlink(), r"orphan_companion_txt", "orph_txt", "1a"),
                (lambda: (pdir / "assets/05_map_be_national.svg").unlink(), lambda: (pdir / "assets/05_map_be_national.svg").write_text(svg_ok, encoding="utf-8"), r"missing_territory_map", "miss_map", "1a"),
                (lambda: (rel / "data").mkdir(), lambda: (rel / "data").rmdir(), r"forbidden_shared_data_dir", "shared_d", "1a"),
                (lambda: (pdir / "docs/business_sql").mkdir(), lambda: (pdir / "docs/business_sql").rmdir(), r"gate 'hygiene'.*forbidden_legacy_business_sql_dir", "leg_bs", "1a"),
                (lambda: (pdir / "docs/portal/routes").mkdir(), lambda: (pdir / "docs/portal/routes").rmdir(), r"gate 'hygiene'.*forbidden_legacy_portal_routes_dir", "leg_rt", "1a"),
            ):
                setup_fn()
                with pytest.raises(RuntimeError, match=rx):
                    tool.execute(release_dir=rel, out_dir=self.tmp_path / f"fail_{tag}", portals="datarade", gates=gates_s)
                undo_fn()

            s3_bad = json.loads(s3_mf_p.read_text(encoding="utf-8")); s3_bad["files"][0]["upload_to_client_s3"] = not s3_bad["files"][0]["upload_to_client_s3"]
            dr_mf_r8 = json.loads(dr_mf_p.read_text(encoding="utf-8")); dr_mf_r8["files"].append({"path": "data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_06_neighborhood_res8.gpkg", "artifact_role": "deliverable"}); dr_mf_r8["files_count"] = len(dr_mf_r8["files"])
            dr_mf_ext = json.loads(dr_mf_p.read_text(encoding="utf-8")); dr_mf_ext["files"].append({"path": "../outside.parquet", "artifact_role": "portal_kit_doc"}); dr_mf_ext["files_count"] = len(dr_mf_ext["files"])
            svg_low = '<svg xmlns="http://www.w3.org/2000/svg"><text>Only</text><text>Two</text></svg>'
            dd_p = pdir / "docs/DATA_DICTIONARY.csv"; dd_orig = dd_p.read_text(encoding="utf-8")
            for mut_p, bad_txt, rx in (
                (s3_mf_p, json.dumps(s3_bad), r"invalid_(?:deliverable_s3|qa_companion)_flags"),
                (pdir / "docs/portal/index.html", '<!DOCTYPE html><html><body><a href="missing_page.html">Bad</a></body></html>', r"broken_portal_link"),
                (pdir / "docs/portal/index.html", '<!DOCTYPE html><html><body><a href="https://example.com">Ext</a></body></html>', r"non_relative_portal_link"),
                (pdir / "docs/CHANGELOG.md", "Overture dataset: uccle_churchill\n", r"uccle_churchill_leak"),
                (pdir / "docs/datarade_business_sql_templates.yaml", "dataset: uccle_churchill\n", r"uccle_churchill_leak"),
                (dd_p, dd_orig + "ov_id,B1,01_address_grid_res12,FREE_SAMPLE,V1,VARCHAR,NONE,CDLA_2_0,ok,id,bad\n", r"banned_internal_col"),
                (dd_p, dd_orig.replace(",unit,description", ""), r"missing_dict_columns"),
                (dd_p, dd_orig.replace("Desc h3_res12", ""), r"empty_dict_unit_or_desc"),
                (dd_p, dd_orig.replace("01_address_grid_res12", "pack_spine_res12", 1), r"internal_pack_sku_in_dict"),
                (dd_p, "\n".join(dd_orig.splitlines()[:-1]) + "\n", r"incomplete_res9_dictionary"),
                (pdir / "reports/coverage_map_datarade.svg", "<svg><text>Lux & Bel</text></svg>", r"invalid_svg_xml"),
                (pdir / "reports/coverage_map_datarade.svg", svg_low, r"svg_insufficient_text"),
                (pdir / "reports/coverage_map_datarade.svg", svg_ok.replace("</svg>", '<text paint-order="stroke">Bad</text></svg>'), r"svg_banned_paint_order"),
                (dr_mf_p, json.dumps(dr_mf_r8), r"unrouted_rollup_res8"),
                (dr_mf_p, json.dumps(dr_mf_ext), r"external_data_ref"),
            ):
                orig = mut_p.read_text(encoding="utf-8"); mut_p.write_text(bad_txt, encoding="utf-8")
                with pytest.raises(RuntimeError, match=rx):
                    tool.execute(release_dir=rel, out_dir=self.tmp_path / f"fail_{mut_p.stem}_{len(bad_txt)}", portals="datarade", gates="1a")
                mut_p.write_text(orig, encoding="utf-8")

            with gzip.open(p_csv, "wt", encoding="utf-8", newline="") as gfh:
                csv.writer(gfh).writerows([["h3_res9", "h3_res9_hex", "n_buildings_sum"], [10, "89a", 3]])
            with pytest.raises(RuntimeError, match=r"Gate 4b CSV header/row mismatch"):
                tool.execute(release_dir=rel, out_dir=self.tmp_path / "fail_csv_parity", portals="datarade", gates="4")
            assert len(PORTAL_SQL_TARGETS["snowflake"]) == 2 and len(PORTAL_CLIENT_NOTEBOOKS["databricks"]) == 1
