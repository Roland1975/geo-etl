# tests/tool/devex_cli/test_TOOL_DEVEX_12_cockpit_e2e_timeline.py

import json
import os
import re
from typing import Any, Dict, List
import pyarrow as pa
import pyarrow.parquet as pq

from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.datalake_cockpit import DatalakeCockpitTool
import tools.mixins.datalake_cockpit as cockpit_pkg
from tools.mixins.datalake_cockpit import (
    CORRIDOR_DATASET,
    CockpitE2eTimelineMixin,
    CockpitE2eVerticalSvgMixin,
    CockpitHtmlRenderer,
    CockpitReleasePinsMixin,
)


class TestToolDevex12CockpitE2eTimeline(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-12] [TOOL-DEVEX-09] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Hermetic test for offline e2e.html SVG timeline, vertical SVG & OVERTURE fix."""

    def test_TOOL_DEVEX_12_cockpit_e2e_timeline(self) -> None:
        for mx in (CockpitE2eTimelineMixin, CockpitE2eVerticalSvgMixin):
            assert mx in CockpitHtmlRenderer.__mro__ and mx in DatalakeCockpitTool.__mro__ and mx.__name__ in cockpit_pkg.__all__
        assert CockpitReleasePinsMixin in DatalakeCockpitTool.__mro__ and "CockpitReleasePinsMixin" in cockpit_pkg.__all__

        ws = self.tmp_path / "e2e_html_ws"
        ov_base, inf_base, runs_base, met_dir = ws / "data/in/overture", ws / "data/infra", ws / "data/runs", ws / "data/metrics"
        for d in (ov_base / "manifests", inf_base / "manifests", runs_base / "iso", runs_base / "infra", runs_base / "overture", met_dir):
            d.mkdir(parents=True, exist_ok=True)

        rel_act, rel_old = "2026-11-18.0", "2026-10-21.0"
        dd_act, dd_old, prof = "2026-12-04", "2026-11-26", "benelux_fr_de__gtfs_peak"
        (ov_base / "manifests/overture_manifest.json").write_text(
            json.dumps({"schema_version": "overture_v3", "active_release": rel_act, "datasets": {CORRIDOR_DATASET: {"total_rows": 100}}}),
            encoding="utf-8",
        )
        (inf_base / "manifests/infra_manifest.json").write_text(
            json.dumps({"schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "revision_id": "REV_ACT", "overture_release": rel_act, "overture_dataset": CORRIDOR_DATASET, "drop_date": dd_act, "active_gtfs_profile": prof, "compiled_h3_res6_tiles": [f"t{i}" for i in range(10)]}),
            encoding="utf-8",
        )

        # Disk capsules: 1 OVERTURE, 2 INFRA (full + warm ON_DISK), 1 ISO corridor + 1 standalone brussels (must be excluded from e2e.html)
        ov_disk = "OVERTURE_20261207T100000_2026-11-18.0_benelux_border_corridor"
        inf_disk = "INFRA_20261207T140000_2026-12-04_benelux_fr_de__gtfs_peak_benelux_fr_de"
        inf_warm_disk = "INFRA_20261207T153000_2026-12-04_benelux_fr_de__gtfs_peak_brussels"
        iso_disk = "ISO_20261207T180000_2026-11-18.0_benelux_border_corridor_brussels"
        iso_standalone = "ISO_20261207T190000_2026-11-18.0_brussels_standalone"
        for sub, rid, payload in (
            ("overture", ov_disk, {"dag_name": "overture", "overture_release": rel_act, "overture_dataset": CORRIDOR_DATASET, "created_at_utc": "2026-12-07T10:00:00+00:00"}),
            ("infra", inf_disk, {"dag_name": "infra", "overture_release": rel_act, "overture_dataset": CORRIDOR_DATASET, "drop_date": dd_act, "profile": prof, "active_toi": "benelux_fr_de", "created_at_utc": "2026-12-07T14:00:00+00:00"}),
            ("infra", inf_warm_disk, {"dag_name": "infra", "overture_release": rel_act, "overture_dataset": CORRIDOR_DATASET, "drop_date": dd_act, "profile": prof, "active_toi": "brussels", "created_at_utc": "2026-12-07T15:30:00+00:00"}),
            ("iso", iso_disk, {"dag_name": "iso", "overture_release": rel_act, "overture_dataset": CORRIDOR_DATASET, "drop_date": dd_act, "profile": prof, "active_toi": "brussels", "created_at_utc": "2026-12-07T18:00:00+00:00"}),
            ("iso", iso_standalone, {"dag_name": "iso", "overture_release": rel_act, "overture_dataset": "brussels", "drop_date": dd_act, "profile": prof, "active_toi": "brussels", "created_at_utc": "2026-12-07T19:00:00+00:00"}),
        ):
            rdir = runs_base / sub / rid
            rdir.mkdir(parents=True, exist_ok=True)
            (rdir / "lineage_manifest.json").write_text(json.dumps({"run_id": rid, **payload}), encoding="utf-8")

        inf_warm_metrics = "INFRA_20261207T150000_warm_metrics_only"
        inf_failed_metrics = "INFRA_20261207T120000_failed_corridor"
        iso_full_metrics = "ISO_20261207T184000_full_metrics_only"
        rm_records: List[Dict[str, Any]] = [
            {"run_id": ov_disk, "dag_name": "overture", "ts_utc": "2026-12-07T10:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": "", "profile_id": "", "active_toi": "uccle_churchill", "res6_tiles_count": 3, "res6_tiles_computed": 0, "wall_duration_s": 120.0, "max_rss_mb": 4096.0},
            {"run_id": "INFRA_20261207T110000_118", "dag_name": "infra", "ts_utc": "2026-12-07T11:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "ring3", "res6_tiles_count": 118, "res6_tiles_computed": 118, "wall_duration_s": 210.0, "max_rss_mb": 8192.0},
            {"run_id": inf_failed_metrics, "dag_name": "infra", "ts_utc": "2026-12-07T12:00:00+00:00", "status": "FAILED", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 100, "wall_duration_s": 50.0, "max_rss_mb": 4000.0},
            {"run_id": inf_disk, "dag_name": "infra", "ts_utc": "2026-12-07T14:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 2564, "wall_duration_s": 900.0, "max_rss_mb": 16384.0},
            {"run_id": inf_warm_metrics, "dag_name": "infra", "ts_utc": "2026-12-07T15:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "ring3", "res6_tiles_count": 118, "res6_tiles_computed": 0, "wall_duration_s": 15.0, "max_rss_mb": 2048.0},
            {"run_id": inf_warm_disk, "dag_name": "infra", "ts_utc": "2026-12-07T15:30:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "brussels", "res6_tiles_count": 28, "res6_tiles_computed": 0, "wall_duration_s": 12.0, "max_rss_mb": 2048.0},
            {"run_id": "ISO_20261207T170000_bxl_old", "dag_name": "iso", "ts_utc": "2026-12-07T17:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "brussels", "res6_tiles_count": 28, "res6_tiles_computed": 0, "wall_duration_s": 115.0, "max_rss_mb": 12000.0},
            {"run_id": iso_disk, "dag_name": "iso", "ts_utc": "2026-12-07T18:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "brussels", "res6_tiles_count": 28, "res6_tiles_computed": 0, "wall_duration_s": 118.5, "max_rss_mb": 12500.0},
            {"run_id": "ISO_20261207T182000_hainaut", "dag_name": "iso", "ts_utc": "2026-12-07T18:20:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "hainaut", "res6_tiles_count": 448, "res6_tiles_computed": 0, "wall_duration_s": 420.0, "max_rss_mb": 18000.0},
            {"run_id": iso_full_metrics, "dag_name": "iso", "ts_utc": "2026-12-07T18:40:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 0, "wall_duration_s": 2400.0, "max_rss_mb": 30000.0},
            {"run_id": "OVERTURE_20261126T080000_old", "dag_name": "overture", "ts_utc": "2026-11-26T08:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_old, "drop_date": dd_old, "profile_id": prof, "active_toi": "uccle_churchill", "res6_tiles_count": 3, "res6_tiles_computed": 0, "wall_duration_s": 110.0, "max_rss_mb": 4000.0},
            {"run_id": "ISO_20261204T100000_old_full", "dag_name": "iso", "ts_utc": "2026-12-04T10:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_old, "drop_date": dd_act, "profile_id": prof, "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 0, "wall_duration_s": 2500.0, "max_rss_mb": 29000.0},
            {"run_id": iso_standalone, "dag_name": "iso", "ts_utc": "2026-12-07T19:00:00+00:00", "status": "SUCCESS", "dataset": "brussels", "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "brussels", "res6_tiles_count": 28, "res6_tiles_computed": 0, "wall_duration_s": 90.0, "max_rss_mb": 8000.0},
        ]
        pq.write_table(pa.Table.from_pylist(rm_records), (met_dir / "run_metrics.parquet").as_posix())
        cm_records: List[Dict[str, Any]] = [
            {"cell_id": "P1_A1", "palier": "P1", "axe": "A1", "title": "Brussels", "status": "DONE", "run_id": "ISO_20261207T170000_bxl_old", "active_toi": "brussels", "overture_release": rel_act, "drop_date": dd_act, "res6_tiles_count": 28},
            {"cell_id": "P3_A4", "palier": "P3", "axe": "A4", "title": "Full", "status": "DONE", "run_id": iso_full_metrics, "active_toi": "benelux_fr_de", "overture_release": rel_act, "drop_date": dd_act, "res6_tiles_count": 2682},
            {"cell_id": "P1_A4", "palier": "P1", "axe": "A4", "title": "Todo", "status": "TODO", "run_id": "", "active_toi": "brussels", "overture_release": "", "drop_date": "", "res6_tiles_count": 0},
        ]
        pq.write_table(pa.Table.from_pylist(cm_records), (met_dir / "crescendo_matrix.parquet").as_posix())
        sm_records: List[Dict[str, Any]] = [
            {"run_id": ov_disk, "stage_id": "overture_fetch_raw", "cost_bucket": "overture_io", "wall_duration_s": 5.0, "cpu_time_s": 5.0, "max_rss_mb": 1024.0, "valhalla_max_rss_mb": 0.0, "temp_spill_mb": 0.0, "duckdb_spill_mb": None, "app_chunks_mb": None, "output_rows": 1000, "output_size_mb": 1.0},
            {"run_id": ov_disk, "stage_id": "overture_build_morphology_store", "cost_bucket": "overture_morpho", "wall_duration_s": 115.0, "cpu_time_s": 220.0, "max_rss_mb": 4096.0, "valhalla_max_rss_mb": 0.0, "temp_spill_mb": 512.0, "duckdb_spill_mb": None, "app_chunks_mb": None, "output_rows": 50000, "output_size_mb": 20.0},
            {"run_id": inf_disk, "stage_id": "infra_build_routing_pillars", "cost_bucket": "infra_routing", "wall_duration_s": 900.0, "cpu_time_s": 1800.0, "max_rss_mb": 16384.0, "valhalla_max_rss_mb": 8192.0, "temp_spill_mb": 1024.0, "duckdb_spill_mb": None, "app_chunks_mb": None, "output_rows": 200000, "output_size_mb": 80.0},
            {"run_id": inf_warm_metrics, "stage_id": "infra_build_transit_probes", "cost_bucket": "infra_probes", "wall_duration_s": 15.0, "cpu_time_s": 20.0, "max_rss_mb": 2048.0, "valhalla_max_rss_mb": 512.0, "temp_spill_mb": 0.0, "duckdb_spill_mb": None, "app_chunks_mb": None, "output_rows": 2000, "output_size_mb": 1.5},
            {"run_id": iso_full_metrics, "stage_id": "build_wide_feature_table_res12", "cost_bucket": "iso_wide", "wall_duration_s": 2400.0, "cpu_time_s": 4000.0, "max_rss_mb": 30000.0, "valhalla_max_rss_mb": 0.0, "temp_spill_mb": 2048.0, "duckdb_spill_mb": 48.0, "app_chunks_mb": 2000.0, "output_rows": 900000, "output_size_mb": 350.0},
        ]
        pq.write_table(pa.Table.from_pylist(sm_records), (met_dir / "stage_metrics.parquet").as_posix())

        cfg = {
            "global.output_base_dir": "data/runs", "global.metrics_dir": "data/metrics",
            "global.overture_base_dir": "data/in/overture", "global.overture_manifest_path": "data/in/overture/manifests/overture_manifest.json",
            "global.infra_manifest_path": "data/infra/manifests/infra_manifest.json", "global.valhalla_cache_dir": "data/infra/valhalla_cache",
        }
        out_dir = ws / "data/cockpit"
        tool = DatalakeCockpitTool(root_dir=ws, config=cfg)
        idx = tool.execute(out_dir=out_dir)
        assert idx["rendered_portal"]["overview_pages"] == 5 and (out_dir / "e2e.html").is_file()

        # 1. Zero http(s):// / file:// and 100% valid relative hrefs across all generated files (including inline SVG)
        href_re = re.compile(r'href="([^"]+)"')
        for gen_f in sorted(out_dir.rglob("*")):
            if gen_f.is_file() and gen_f.suffix in (".html", ".css", ".js"):
                txt = gen_f.read_text(encoding="utf-8")
                assert re.search(r"(?:https?|file)://", txt, re.IGNORECASE) is None, f"Forbidden URL scheme in {gen_f}"
                if gen_f.suffix == ".html":
                    for target_href in href_re.findall(txt):
                        path_only = target_href.split("?", 1)[0].split("#", 1)[0]
                        assert (gen_f.parent / path_only).resolve().exists(), f"Broken href '{target_href}' in {gen_f}"

        # 2. Inline SVG tracks, 0%-100% axis, dashed gaps, warm-cache sub-track & anti-collision, FAILED sub-track, xN, Crescendo tags
        e2e_txt = (out_dir / "e2e.html").read_text(encoding="utf-8")
        assert '<svg class="e2e-svg" viewBox="0 0 960 220"' in e2e_txt and "xmlns=" not in e2e_txt
        assert 'stroke-dasharray="4 4"' in e2e_txt and "OVERTURE v3" in e2e_txt and "INFRA Cache" in e2e_txt and "ISO Runs" in e2e_txt
        assert "2,682" in e2e_txt and "+0t WARM" in e2e_txt and 'class="e2e-warm"' in e2e_txt
        assert ">x2<" in e2e_txt and "P1_A1" in e2e_txt and "P3_A4" in e2e_txt and "Shared OVERTURE" in e2e_txt
        # Constat 1: Coverage Gaps TOI names without 't' suffix + HTML escaping + numeric fallback
        assert "brussels &rarr; hainaut" in e2e_txt and "hainaut &rarr; benelux_fr_de" in e2e_txt
        assert "hainautt" not in e2e_txt and "benelux_fr_det" not in e2e_txt
        # Constat 2: WARM sub-track y=89.0 (83..95), distinct anti-collision cx (925.0 & 912.0), text-anchor="end" y="80.0", ON_DISK painted after METRICS_ONLY
        assert 'y="80.0" text-anchor="end"' in e2e_txt
        warm_polys = re.findall(r'<polygon class="e2e-warm" points="([^"]+)"', e2e_txt)
        assert any("925.0,83.0" in p and "925.0,95.0" in p for p in warm_polys)
        assert any("912.0,83.0" in p and "912.0,95.0" in p for p in warm_polys)
        inf_warm_href = tool.detail_page_relpath("infra_run", inf_warm_disk)
        assert f'href="{inf_warm_href}"' in e2e_txt
        assert e2e_txt.index(inf_warm_metrics) < e2e_txt.index(f'href="{inf_warm_href}"')
        # Constat 3: FAILED INFRA excluded from polyline and rendered on y_fail=120.0
        poly_m = re.search(r'<polyline points="([^"]+)" fill="none" stroke="var\(--accent\)"', e2e_txt)
        assert poly_m is not None and len(poly_m.group(1).split()) == 5
        assert re.search(r'<circle cx="[^"]+" cy="120\.0" r="6"[^>]*><title>' + re.escape(inf_failed_metrics), e2e_txt) is not None
        ov_href = tool.detail_page_relpath("ov_run", ov_disk)
        inf_href = tool.detail_page_relpath("infra_run", inf_disk)
        iso_href = tool.detail_page_relpath("iso", iso_disk)
        assert f'href="{ov_href}"' in e2e_txt and f'href="{inf_href}"' in e2e_txt and f'href="{iso_href}"' in e2e_txt
        assert tool.detail_page_relpath("infra_run", inf_warm_metrics) not in e2e_txt
        assert tool.detail_page_relpath("iso", iso_full_metrics) not in e2e_txt
        assert inf_warm_metrics in e2e_txt and iso_full_metrics in e2e_txt
        assert iso_standalone not in e2e_txt

        # 3. Vertical 100% SVG, sortable table, zero uccle_churchill/3t (100.0%), nav bar, index card & CSS
        assert "uccle_churchill" not in e2e_txt and "3t (100.0%)" not in e2e_txt
        assert "e2e-vsvg" in e2e_txt and "vsvg-wrap" in e2e_txt and "e2e-dag-strip" in e2e_txt and "100.0%" in e2e_txt
        assert 'stage_metrics=<code>OK</code>' in e2e_txt and 'width="4.0"' in e2e_txt and "<th data-sort>Stage</th>" in e2e_txt
        assert "<th data-sort>Spill MB</th><th data-sort>DuckDB Spill MB</th><th data-sort>App Chunks MB</th>" in e2e_txt
        assert "duckdb_spill=48.0 MB" in e2e_txt and "app_chunks=2000.0 MB" in e2e_txt and "duckdb_spill=-" in e2e_txt and "app_chunks=-" in e2e_txt
        assert "<td>2048.0</td><td>48.0</td><td>2000.0</td>" in e2e_txt and "<td>0.0</td><td>-</td><td>-</td>" in e2e_txt
        st_by_id = {st["stage_id"]: st for st in idx["e2e_timeline"]["drops"][0]["e2e_ingestion"]["stages"]}
        assert st_by_id["build_wide_feature_table_res12"]["temp_spill_mb"] == 2048.0 and st_by_id["build_wide_feature_table_res12"]["duckdb_spill_mb"] == 48.0 and st_by_id["build_wide_feature_table_res12"]["app_chunks_mb"] == 2000.0
        assert st_by_id["overture_fetch_raw"]["duckdb_spill_mb"] is None and st_by_id["overture_fetch_raw"]["app_chunks_mb"] is None
        fc_st = next(st for st in idx["e2e_timeline"]["drops"][0]["e2e_ingestion"]["stages"] if st.get("source_run_id") == "FORECAST_COLD")
        assert fc_st["temp_spill_mb"] is None and fc_st["duckdb_spill_mb"] is None and fc_st["app_chunks_mb"] is None
        assert "00_overture_fetch_raw" in e2e_txt and "50_infra_build_routing_pillars" in e2e_txt and "52_build_wide_feature_table_res12" in e2e_txt
        assert "e2e-scope-banner" in e2e_txt and "data-filterable" in e2e_txt and 'data-filter-col="drop"' in e2e_txt and 'data-filter-col="dag"' in e2e_txt
        assert '<option value="exports">EXPORTS</option>' in e2e_txt and "EXPORTS=" not in e2e_txt
        assert 'data-filter-col="storage"' in e2e_txt and 'data-filter-col="status"' in e2e_txt and 'data-filter-col="role"' in e2e_txt
        assert 'stroke-dasharray="4 3"' in e2e_txt and 'fill-opacity="0.32"' in e2e_txt and "PURGED (FORECAST)" in e2e_txt and "FORECAST" in e2e_txt
        assert "e2e-baseline-strip" in e2e_txt and 'data-role="INCREMENTAL_MILESTONE"' in e2e_txt and "badge-milestone" in e2e_txt and "badge-forecast" in e2e_txt
        assert "badge-ok" in e2e_txt and "badge-metrics" in e2e_txt and "badge-warm" in e2e_txt
        assert "On Disk" in e2e_txt and "Metrics Only" in e2e_txt
        for pg in ("index.html", "overture.html", "infra.html", "iso.html", "e2e.html"):
            pg_txt = (out_dir / pg).read_text(encoding="utf-8")
            assert 'href="e2e.html"' in pg_txt and "E2E Timeline" in pg_txt
        idx_txt = (out_dir / "index.html").read_text(encoding="utf-8")
        ov_det_txt = (out_dir / ov_href).read_text(encoding="utf-8")
        assert "uccle_churchill" not in idx_txt and "uccle_churchill" not in ov_det_txt and "3 / 0" not in ov_det_txt and "2682" in ov_det_txt
        assert "E2E Corridor Timeline" in idx_txt and 'href="e2e.html"' in idx_txt and CORRIDOR_DATASET in idx_txt
        css_txt = (out_dir / "assets/cockpit.css").read_text(encoding="utf-8")
        for cls_tok in ("--iso:", ".vsvg-wrap", ".e2e-vsvg", ".e2e-dag-strip", ".e2e-ingestion-block", ".svg-wrap", ".e2e-svg", ".badge-metrics", ".badge-warm", ".badge-baseline", ".badge-milestone", ".badge-forecast", ".e2e-baseline-strip{display:flex;flex-wrap:wrap;", "gap:0.4rem", ".e2e-baseline-strip>span{min-width:0;max-width:100%;overflow-wrap:anywhere;}", ".e2e-scope-banner", "min-width:0", "overflow-wrap:anywhere", "minmax(min(220px,100%),1fr)"):
            assert cls_tok in css_txt
        assert "OVERTURE drop: 2026-11-26" in e2e_txt and e2e_txt.count("OVERTURE drop:") == 1

        # Synthetic gap escaping, empty vertical SVG state & same-date OVERTURE drop omission
        same_ov = [{**r, "drop_date": dd_act} for r in (idx["e2e_timeline"]["drops"][0].get("overture_runs") or [])]
        syn_idx = {**idx, "e2e_timeline": {**idx["e2e_timeline"], "drops": [{**idx["e2e_timeline"]["drops"][0], "overture_runs": same_ov, "e2e_ingestion": {"status": "MISSING", "stages": []}, "gaps": [{"from_toi": "", "from_tiles": 28, "to_toi": "a<b>&c", "to_tiles": 448, "from_pct": 1.0, "to_pct": 16.7, "delta_pct": 15.7, "kind": "step<1>"}]}]}}
        syn_p = tool.render_e2e_page(syn_idx, ws / "syn_out", ws)
        syn_txt = syn_p.read_text(encoding="utf-8")
        assert "28t &rarr; a&lt;b&gt;&amp;c (+15.7%, step&lt;1&gt;)" in syn_txt and 'viewBox="0 0 960 90"' in syn_txt and "status=MISSING" in syn_txt and "OVERTURE drop:" not in syn_txt

        # 4. Empty-state resilience (drops == [] and missing e2e_timeline)
        empty_ws = self.tmp_path / "e2e_empty_ws"
        for d in (empty_ws / "data/in/overture/manifests", empty_ws / "data/infra/manifests", empty_ws / "data/runs", empty_ws / "data/metrics"):
            d.mkdir(parents=True, exist_ok=True)
        (empty_ws / "data/in/overture/manifests/overture_manifest.json").write_text(json.dumps({"schema_version": "overture_v3", "active_release": "", "datasets": {}}), encoding="utf-8")
        (empty_ws / "data/infra/manifests/infra_manifest.json").write_text(json.dumps({"schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "compiled_h3_res6_tiles": []}), encoding="utf-8")
        empty_out = empty_ws / "data/cockpit"
        empty_idx = DatalakeCockpitTool(root_dir=empty_ws, config=cfg).execute(out_dir=empty_out)
        assert empty_idx["e2e_timeline"]["drops"] == [] and (empty_out / "e2e.html").is_file()
        assert "No Corridor Drops Indexed" in (empty_out / "e2e.html").read_text(encoding="utf-8")
        assert "E2E Corridor Timeline" in CockpitE2eTimelineMixin.render_index_e2e_card({"summary": {}})

        # 5. Pinned releases (v1.02 + v1.03 LATEST), collapsible beta branch (v1.04_beta001), sentinels exclusion & vertical SVG
        pins_dir, ov_raw_dir, rev_p, verdict_p = ws / "data/pins", ov_base / rel_act, inf_base / "manifests/revisions/REV_ACT.json", ws / "data/batches/verdict_v103.md"
        exp_disk = "EXP_20261207T200000_2026-11-18.0_benelux_border_corridor_benelux_fr_de_v1.03"
        for d in (ov_raw_dir, rev_p.parent, runs_base / "exports" / exp_disk, verdict_p.parent, pins_dir / "sentinels", pins_dir / "exports", pins_dir / "_meta"): d.mkdir(parents=True, exist_ok=True)
        rev_p.write_text(json.dumps({"revision_id": "REV_ACT", "producer_run_id": inf_disk}), encoding="utf-8")
        (runs_base / "exports" / exp_disk / "lineage_manifest.json").write_text(json.dumps({"run_id": exp_disk, "dag_name": "exports", "overture_release": rel_act, "overture_dataset": CORRIDOR_DATASET, "parent_iso_run_id": iso_disk}), encoding="utf-8")
        verdict_p.write_text("# Verdict: GO\n", encoding="utf-8")
        tgts = {"overture_raw": ov_raw_dir, "overture": runs_base / "overture" / ov_disk, "infra": rev_p, "iso": runs_base / "iso" / iso_disk, "exports": runs_base / "exports" / exp_disk}
        for rname, status_r, parent_r, own_r, inh_r, mode_r, ver_r, broken_exp in (
            ("v1.02", "RELEASE", None, ["overture_raw", "overture", "infra", "iso", "exports"], {}, "E2E_FULL", "data/batches/verdict_v103.md", False),
            ("v1.03", "RELEASE", "v1.02", ["overture", "infra", "iso", "exports"], {"overture_raw": "v1.02"}, "QUASI_E2E_COLD", "data/batches/verdict_v103.md", False),
            ("v1.04_beta001", "BETA", "v1.03", ["iso"], {"overture_raw": "v1.03", "overture": "v1.03", "infra": "v1.03", "exports": "v1.03"}, None, None, True),
        ):
            rdir = pins_dir / rname; rdir.mkdir(parents=True, exist_ok=True)
            for dk, tp in tgts.items(): os.symlink("../../runs/exports/MISSING_EXP" if (broken_exp and dk == "exports") else os.path.relpath(tp, rdir), rdir / dk)
            (rdir / "release.json").write_text(json.dumps({"schema_version": "release_pin_v1", "release_id": rname, "status": status_r, "promotion_mode": mode_r, "parent": parent_r, "created_at": "2026-12-07T21:00:00+01:00", "build_id": "b720-lot312.8", "git_commit": "eaee09aa", "go_verdict_report": ver_r, "own": own_r, "inherited": inh_r, "overture_raw": {"source_run_id": rel_act, "target_rel": f"in/overture/{rel_act}"}, "overture": {"source_run_id": ov_disk, "target_rel": f"runs/overture/{ov_disk}"}, "infra": {"source_run_id": inf_disk, "revision_id": "REV_ACT", "target_rel": "infra/manifests/revisions/REV_ACT.json"}, "iso": {"source_run_id": iso_disk, "target_rel": f"runs/iso/{iso_disk}"}, "exports": {"source_run_id": exp_disk, "target_rel": f"runs/exports/{exp_disk}"}}), encoding="utf-8")
        os.symlink("v1.03", pins_dir / "latest")
        os.symlink(os.path.relpath(runs_base / "iso" / iso_disk, pins_dir / "sentinels"), pins_dir / "sentinels/brussels_sentinel_excluded")
        pin_out = ws / "data/cockpit_pins"
        pin_idx = tool.execute(out_dir=pin_out)
        pr = pin_idx["pinned_releases"]
        assert pr["latest_release_id"] == "v1.03" and [r["release_id"] for r in pr["official_releases"]] == ["v1.03", "v1.02"]
        assert pr["official_releases"][0]["is_latest"] is True and pr["official_releases"][1]["is_latest"] is False and [b["release_id"] for b in pr["betas_by_parent"]["v1.03"]] == ["v1.04_beta001"]
        assert pr["official_releases"][0]["release_ingestion"]["stages_count"] >= 2 and round(sum(st["duration_pct"] for st in pr["official_releases"][0]["release_ingestion"]["stages"]), 2) == 100.0
        pin_e2e_txt, pin_idx_txt = (pin_out / "e2e.html").read_text(encoding="utf-8"), (pin_out / "index.html").read_text(encoding="utf-8")
        assert "Official Pinned Releases (2)" in pin_e2e_txt and pin_e2e_txt.index("<code>v1.03</code>") < pin_e2e_txt.index("<code>v1.02</code>")
        assert '<span class="badge badge-latest">LATEST</span>' in pin_e2e_txt and '<details class="beta-branch"><summary>Beta iterations from v1.03 (1 betas' in pin_e2e_txt and '<details class="beta-branch" open' not in pin_e2e_txt
        assert "v1.04_beta001" in pin_e2e_txt and "PURGEABLE" in pin_e2e_txt and "badge-own" in pin_e2e_txt and "badge-inh" in pin_e2e_txt and "BROKEN" in pin_e2e_txt and "brussels_sentinel_excluded" not in pin_e2e_txt
        assert '<details class="release-svg-details">' in pin_e2e_txt and "Pinned Release v1.03 Stage Flow" in pin_e2e_txt and "xmlns=" not in pin_e2e_txt
        assert "Pinned Releases" in pin_idx_txt and "<code>v1.03</code> &middot; 2 official &middot; 1 betas" in pin_idx_txt
        for gen_f in sorted(pin_out.rglob("*")):
            if gen_f.is_file() and gen_f.suffix in (".html", ".css", ".js"):
                txt = gen_f.read_text(encoding="utf-8"); assert re.search(r"(?:https?|file)://", txt, re.IGNORECASE) is None
                if gen_f.suffix == ".html":
                    for target_href in href_re.findall(txt): assert (gen_f.parent / target_href.split("?", 1)[0].split("#", 1)[0]).resolve().exists(), f"Broken pinned href '{target_href}' in {gen_f}"
