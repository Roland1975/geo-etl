# tests/mixin_builder_fixture.py

import json
import shutil
from pathlib import Path
from typing import Any, Dict, List, Tuple


class BuilderFixtureMixin:
    """[BUILDER-ARCH-01] [BUILDER-BUILD-03] Hermetic fixture factory for isfyou-builder unit tests."""

    @staticmethod
    def create_hermetic_workspace(tmp_path: Path, with_ssot: bool = False) -> Path:
        """Builds an isolated workspace under tmp_path with zero external disk or upstream runtime dependencies."""
        repo_root = Path(__file__).resolve().parent.parent
        ws = tmp_path / "ws_builder"
        ws.mkdir(parents=True, exist_ok=True)

        for rel in ("config/ini/portal_build.ini", "config/site_public_catalog.yaml"):
            src = repo_root / rel
            dst = ws / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        for rel_dir in ("config/static", "config/templates"):
            shutil.copytree(repo_root / rel_dir, ws / rel_dir)

        logo_dst = ws / "config/static/img/logo.jpeg"
        if not logo_dst.is_file():
            logo_dst.parent.mkdir(parents=True, exist_ok=True)
            logo_dst.write_bytes(b"\xff\xd8\xff\xe0MOCKJPEG")

        datarade = ws / "data/pins/exports/commercial_v1_01/release_v1.01/datarade"
        for sub in ("manifests", "legal", "assets", "docs/portal/assets"):
            (datarade / sub).mkdir(parents=True, exist_ok=True)

        features: List[Dict[str, Any]] = []
        territories: List[Tuple[str, str, int, int, float]] = [
            ("benelux_fr_de_corridor", "Benelux & Border Regions", 14968592, 476200, 3200.5),
            ("be_national", "Belgium National", 6650000, 210000, 1450.2),
            ("lu_crossborder_basin", "Luxembourg & Greater Region", 1550000, 52000, 410.8),
            ("sample_brussels_uccle", "Brussels Uccle & Ixelles", 25000, 820, 14.5),
            ("sample_arlon_lux_border", "Arlon & Luxembourg Border", 48000, 1420, 22.1),
        ]
        for slug, name, r12, r9, mb in territories:
            features.append({
                "type": "Feature",
                "properties": {
                    "territory_slug": slug,
                    "display_name": name,
                    "res12_cells": r12,
                    "res9_cells": r9,
                    "res6_tiles": 42,
                    "total_zstd_mb": mb,
                    "bounds_caveat_note": "OGC:CRS84 boundary notice.",
                },
                "geometry": None,
            })
        (datarade / "manifests/territory_boundaries.geojson").write_text(
            json.dumps({"type": "FeatureCollection", "crs_name": "OGC:CRS84", "features": features}),
            encoding="utf-8",
        )
        (datarade / "manifests/release_manifest.json").write_text(
            json.dumps({"catalog_version": "v1.01", "drop_date": "2026-12-09", "crs": "OGC:CRS84"}),
            encoding="utf-8",
        )

        (datarade / "legal/ATTRIBUTION_AND_LICENSES.txt").write_text(
            "Overture CDLA-2.0 | OSM ODbL-1.0 | GTFS\n", encoding="utf-8"
        )
        (datarade / "legal/DIRECT_B2B_EULA_TEMPLATE.md").write_text(
            "# Direct B2B EULA\nInternal analytics allowed.\n", encoding="utf-8"
        )
        (datarade / "legal/PRIVACY_GDPR_STATEMENT.md").write_text(
            "# Privacy\n0 PII. GDPR-safe.\n", encoding="utf-8"
        )

        for svg_name in (
            "05_map_benelux_fr_de_corridor.svg",
            "05_map_be_national.svg",
            "05_map_lu_crossborder_basin.svg",
            "05_map_samples.svg",
        ):
            (datarade / "assets" / svg_name).write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900"></svg>\n',
                encoding="utf-8",
            )

        (datarade / "docs/portal/style.css").write_text(
            "body{background:#0B1120;color:#F8FAFC;}\n", encoding="utf-8"
        )
        (datarade / "docs/portal/interactive_map.js").write_text(
            "(function(){'use strict';})();\n", encoding="utf-8"
        )

        sample_specs: List[Tuple[str, str]] = [
            ("sample_brussels_uccle", "dr_sample_brussels_free"),
            ("sample_arlon_lux_border", "dr_sample_arlon_lux_free"),
        ]
        for t_slug, route_id in sample_specs:
            s_dir = datarade / "docs/portal" / t_slug / "free_sample" / "FREE_SAMPLE"
            s_dir.mkdir(parents=True, exist_ok=True)
            d_dir = datarade / "data/free_sample" / t_slug / "FREE_SAMPLE"
            d_dir.mkdir(parents=True, exist_ok=True)
            (d_dir / "sample_01_address_grid_res12.txt").write_text(
                "QA AUDIT PASS (OGC:CRS84)\n", encoding="utf-8"
            )
            (d_dir / "sample_01_address_grid_res12.parquet").write_bytes(b"PAR1MOCK")
            (datarade / "docs/portal/assets" / f"{route_id}_sample_m1.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 560"></svg>\n',
                encoding="utf-8",
            )
            (s_dir / "index.html").write_text(
                f'<!DOCTYPE html><html lang="en"><head><link rel="stylesheet" href="../../../style.css"></head><body>'
                f'<nav class="breadcrumb"><a href="../../../index.html">Catalog</a></nav>'
                f'<a href="../../../../legal/DIRECT_B2B_EULA_TEMPLATE.md">EULA</a>'
                f'<a href="sample_01_address_grid_res12.html">Table 01</a>'
                f'<a href="../../../../data/free_sample/{t_slug}/FREE_SAMPLE/sample_01_address_grid_res12.txt">QA</a>'
                f'<img src="../../../assets/{route_id}_sample_m1.svg" alt="Preview">'
                f'<script src="../../../interactive_map.js" defer></script></body></html>\n',
                encoding="utf-8",
            )
            (s_dir / "sample_01_address_grid_res12.html").write_text(
                f'<!DOCTYPE html><html lang="en"><head><link rel="stylesheet" href="../../../style.css"></head><body>'
                f'<nav class="breadcrumb"><a href="../../../index.html">Catalog</a></nav>'
                f'<a href="../../../../data/free_sample/{t_slug}/FREE_SAMPLE/sample_01_address_grid_res12.txt">QA</a>'
                f'<a href="index.html">Back</a></body></html>\n',
                encoding="utf-8",
            )

        if with_ssot:
            ssot_dir = ws / "data/ssot/b671-lot295.1"
            ssot_dir.mkdir(parents=True, exist_ok=True)
            (ssot_dir / "ssot_manifest.json").write_text(
                json.dumps({"build_id": "b671-lot295.1", "scope": "portable"}),
                encoding="utf-8",
            )

        site_out = tmp_path / "isfyou_site_out"
        (site_out / ".git").mkdir(parents=True, exist_ok=True)
        (site_out / ".git/HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        return ws
