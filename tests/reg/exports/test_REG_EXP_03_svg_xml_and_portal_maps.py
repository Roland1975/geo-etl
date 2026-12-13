# tests/reg/exports/test_REG_EXP_03_svg_xml_and_portal_maps.py

import json
from pathlib import Path
from typing import Any, Dict, List
import xml.etree.ElementTree as ET
import h3
import pytest

from core.logic_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapProcessor
from core.mixins.exp_assemble_portal_kits_and_map import (
    ASSET_SVG_FILENAMES,
    BANNED_VIOLET_HEX_CODES,
    PORTAL_ORDER,
    VIOLET_FREE_PALETTE,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.config.exports_catalog_loader import load_commercial_territories_cfg, validate_commercial_exports_catalog
from tests.base_test import BaseGeoETLTest

_BANNED_CRS_4326 = "EPSG" + ":4326"
_BANNED_CRS_3812 = "EPSG" + ":3812"
_SVG_NS = "{http://www.w3.org/2000/svg}"


class TestRegExp03SvgXmlAndPortalMaps(BaseGeoETLTest):
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-30] [GLOBAL-ARC-31] Strict SVG XML/CDATA, violet-free 1600x900 canvas, static fills, CTM & portal maps."""

    def test_REG_EXP_03_svg_xml_cdata_palette_1600x900_and_portal_maps(self) -> None:
        v3 = ParquetContractValidator()
        spine_c, r9_c, r8_c = v3.get_contract("pack_spine_res12"), v3.get_contract("rollup_res9"), v3.get_contract("rollup_res8")
        pts = [
            (50.815, 4.355, "BE", "BE-BRU", "Uccle"), (49.683, 5.817, "BE", "BE-WAL", "Arlon"),
            (49.660, 5.915, "LU", "LU", "Steinfort"), (50.629, 3.057, "FR", "FR-HDF", "Lille"),
            (50.851, 5.691, "NL", "NL-LI", "Maastricht"), (50.775, 6.084, "DE", "DE-NW", "Aachen"),
        ]
        synth_rows: List[Dict[str, Any]] = []
        for lat, lon, c_iso, reg, muni in pts:
            h12 = h3.str_to_int(h3.latlng_to_cell(lat, lon, 12))
            h9 = h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h12), 9))
            h8 = h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h12), 8))
            synth_rows.append({
                "h3_res12": h12, "h3_res12_hex": f"'{h12:x}'", "h3_res9": h9, "h3_res8": h8,
                "lat": lat, "lon": lon, "country_iso2": f"'{c_iso}'", "region_scope": f"'{reg}'",
                "municipality_name": f"'{muni}'", "street_name": "'Rue Test'",
                "is_xborder_local": c_iso in ("BE", "LU"), "is_xborder_rail_hub": False,
                "data_confidence_score": 0.9, "qa_status_code": "'OK'",
            })

        territories = load_commercial_territories_cfg(Path("."))
        rel_dir = self.tmp_path / "release_v1.0"
        canonical_root, rollups_root = rel_dir / "data" / "canonical", rel_dir / "data" / "rollups"
        for slug in territories:
            if slug == "benelux_fr_de_corridor":
                sub = synth_rows
            elif slug == "be_national":
                sub = [r for r in synth_rows if r["country_iso2"] == "'BE'"]
            elif slug == "lu_national":
                sub = [r for r in synth_rows if r["country_iso2"] == "'LU'"]
            elif slug in ("lu_crossborder_basin", "sample_arlon_lux_border"):
                sub = [r for r in synth_rows if r["country_iso2"] in ("'BE'", "'LU'")]
            elif slug == "sample_brussels_uccle":
                sub = [synth_rows[0]]
            else:
                sub = [synth_rows[3]] if "lille" in slug else ([synth_rows[4], synth_rows[5]] if "euregio" in slug else [synth_rows[0]])
            s_dir = canonical_root / "pack_spine_res12" / f"territory={slug}"
            r9_dir = rollups_root / "parquet" / "rollup_res9" / f"territory={slug}"
            r8_dir = rollups_root / "parquet" / "rollup_res8" / f"territory={slug}"
            for d in (s_dir, r9_dir, r8_dir):
                d.mkdir(parents=True, exist_ok=True)
            (s_dir / "part-00000.parquet").write_bytes(self.given_parquet(f"sp_{slug}", spine_c, sub, filename=f"sp_{slug}.parquet").read_bytes())
            r9_rows = [{"h3_res9": r["h3_res9"], "h3_res9_hex": f"'{r['h3_res9']:x}'", "lat": r["lat"], "lon": r["lon"], "country_iso2_dominant": r["country_iso2"], "active_cells_res12_cnt": 1} for r in sub]
            r8_rows = [{"h3_res8": r["h3_res8"], "h3_res8_hex": f"'{r['h3_res8']:x}'", "lat": r["lat"], "lon": r["lon"], "country_iso2_dominant": r["country_iso2"], "active_cells_res12_cnt": 1} for r in sub]
            (r9_dir / "rollup_res9.parquet").write_bytes(self.given_parquet(f"r9_{slug}", r9_c, r9_rows, filename=f"r9_{slug}.parquet").read_bytes())
            (r8_dir / "rollup_res8.parquet").write_bytes(self.given_parquet(f"r8_{slug}", r8_c, r8_rows, filename=f"r8_{slug}.parquet").read_bytes())

        cfg_s30 = dict(self.config, **{"exp_build_canonical_packs.catalog_version": "v1.0", "exp_build_canonical_packs.release_mode": "COMMERCIAL", "exp_assemble_portal_kits_and_map.export_ascii_reports": True})
        proc = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30)
        run_rep_dir = self.tmp_path / "run_reports"
        res = proc.process_portal_kits_and_map(
            canonical_root=canonical_root, rollups_root=rollups_root, release_dir=rel_dir,
            reports_out_dir=self.tmp_path / "stage30_out", run_reports_dir=run_rep_dir,
            lineage_meta={"parent_iso_run_id": "ISO_REF_BENELUX", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "drop_date": "2026-12-09"},
            root_dir=Path("."),
        )

        # 1) Exact 30 SVGs inventory, root==mirror parity, < 1.5 MB ceiling & summary metrics
        assert res["summary_metrics"]["portal_coverage_maps_count"] == 4 and res["summary_metrics"]["asset_svgs_count"] == 24
        root_map, mirror_map = rel_dir / "reports" / "commercial_lots_map.svg", run_rep_dir / "commercial_lots_map.svg"
        assert root_map.is_file() and mirror_map.is_file() and root_map.read_text(encoding="utf-8") == mirror_map.read_text(encoding="utf-8")
        portal_cov_maps = {p: rel_dir / p / "reports" / f"coverage_map_{p}.svg" for p in PORTAL_ORDER}
        portal_hero_maps = {p: rel_dir / p / "assets" / "05_territory_coverage_map.svg" for p in PORTAL_ORDER}
        editorial_svgs = [rel_dir / p / "assets" / f for p in PORTAL_ORDER for f in ASSET_SVG_FILENAMES if f != "05_territory_coverage_map.svg"]
        all_30_svgs = [root_map, mirror_map, *portal_cov_maps.values(), *portal_hero_maps.values(), *editorial_svgs]
        assert len(all_30_svgs) == 30 and all(p.is_file() and p.stat().st_size < 1_500_000 for p in all_30_svgs)

        # 2) Strict ET.fromstring(), native 1600x900, 0 violet hexes & 0 legacy CRS on 30/30 SVGs + Light-Mode B2B on 20 editorial SVGs
        for svg_p in all_30_svgs:
            txt = svg_p.read_text(encoding="utf-8")
            root = ET.fromstring(txt)
            assert root.attrib["viewBox"] == "0 0 1600 900" and root.attrib["width"] == "1600" and root.attrib["height"] == "900"
            assert "1600 960" not in txt and _BANNED_CRS_4326 not in txt.upper() and _BANNED_CRS_3812 not in txt.upper()
            assert all(code.upper() not in txt.upper() for code in BANNED_VIOLET_HEX_CODES), f"Violet color leaked in {svg_p}"
        banned_jargon = ("B1_SPINE", "is_partial_border_hex", "0 WKB overhead, 100k row groups", "ENCLAVE_BARRIER")
        for ed_p in editorial_svgs:
            ed_txt = ed_p.read_text(encoding="utf-8")
            assert 'fill="#F8FAFC"' in ed_txt and 'fill="#FFFFFF"' in ed_txt and 'fill="#0F172A"' in ed_txt
            assert "#0B1120" not in ed_txt.upper() and "#162032" not in ed_txt.upper() and "#1E293B" not in ed_txt.upper()
            assert "~10 m" in ed_txt and "~175 m" in ed_txt and all(j not in ed_txt for j in banned_jargon)
            ed_root = ET.fromstring(ed_txt)
            ed_texts = [el for el in ed_root.iter(f"{_SVG_NS}text") if "".join(el.itertext()).strip()]
            assert len(ed_texts) >= 10, f"Too few rendered <text> elements in {ed_p}: {len(ed_texts)}"
            assert all(bool(el.attrib.get("font-family", "").strip()) for el in ed_texts), f"Missing direct font-family in {ed_p}"
            assert all(len("".join(el.itertext()).strip()) <= 110 for el in ed_texts), f"Text overflow >110 chars in {ed_p}"

        # 3) CDATA JSON validity (raw '&' in territory names) + CTM tooltip & clamping on interactive maps
        interactive_maps = [root_map, *portal_cov_maps.values()]
        active_fills = set(VIOLET_FREE_PALETTE) | {"url(#overlap-hatch)"}
        for imap in interactive_maps:
            txt = imap.read_text(encoding="utf-8")
            assert '<script type="application/json" id="lots-data"><![CDATA[' in txt
            for tok in ("getScreenCTM", "inverse()", "createSVGPoint", "Math.min(1300", "Math.min(876"):
                assert tok in txt, f"Missing CTM/clamping token '{tok}' in {imap}"
            assert "e.offsetX" not in txt and "e.offsetY" not in txt
            root = ET.fromstring(txt)
            data_el = next((el for el in root.iter(f"{_SVG_NS}script") if el.attrib.get("id") == "lots-data"), None)
            assert data_el is not None and data_el.text is not None
            payload = json.loads(data_el.text)
            assert any("&" in str(lot["name"]) for lot in payload["lots"])

        # 4) Static pre-colored hex fill/fill-opacity (0 black render without JS) on all 10 map SVGs
        for map_p in [root_map, mirror_map, *portal_cov_maps.values(), *portal_hero_maps.values()]:
            root = ET.fromstring(map_p.read_text(encoding="utf-8"))
            hex_g = next((el for el in root.iter(f"{_SVG_NS}g") if el.attrib.get("id") == "hex-grid"), None)
            assert hex_g is not None
            hex_paths = list(hex_g.findall(f"{_SVG_NS}path"))
            assert len(hex_paths) > 0
            fills = [hp.attrib.get("fill", "") for hp in hex_paths]
            ops = [hp.attrib.get("fill-opacity", "") for hp in hex_paths]
            assert all(f and f.lower() not in ("black", "#000", "#000000") for f in fills) and all(ops)
            assert any(f in active_fills for f in fills)

        # 5) Inter-portal sealing on the 8 portal maps + manifest indexing
        root_mf_paths = {f["path"] for f in json.loads((rel_dir / "manifests" / "release_manifest.json").read_text(encoding="utf-8"))["files"]}
        assert "reports/commercial_lots_map.svg" in root_mf_paths
        for portal in PORTAL_ORDER:
            other_portals = [o for o in PORTAL_ORDER if o != portal]
            cov_txt = portal_cov_maps[portal].read_text(encoding="utf-8")
            hero_txt = portal_hero_maps[portal].read_text(encoding="utf-8")
            assert "<script" not in hero_txt
            assert all(other not in cov_txt.lower() and other not in hero_txt.lower() for other in other_portals)
            p_mf_paths = {f["path"] for f in json.loads((rel_dir / portal / "manifests" / "release_manifest.json").read_text(encoding="utf-8"))["files"]}
            assert f"reports/coverage_map_{portal}.svg" in p_mf_paths and "assets/05_territory_coverage_map.svg" in p_mf_paths

        # 6) CDATA ']]>' escaping round-trip & Fail-Fast negative guards on validate_svg_xml_and_palette
        catalog = validate_commercial_exports_catalog(root_dir=Path("."))
        _, t_metrics = proc.build_territory_boundaries_geojson(canonical_root, rollups_root, catalog["territories"])
        t_metrics["benelux_fr_de_corridor"]["bounds_caveat_note"] = "Escape test ]]> & XML guard"
        map_geom = proc._extract_res6_tile_matrix_and_contours(canonical_root, catalog["territories"], None, 500.0)
        esc_res = proc.render_commercial_lots_map_svg(self.tmp_path / "esc_map.svg", catalog, t_metrics, map_geom, 1_500_000, "v1.0")
        assert r"]]\u003e" in esc_res["svg_text"]
        esc_root = ET.fromstring(esc_res["svg_text"])
        esc_el = next(el for el in esc_root.iter(f"{_SVG_NS}script") if el.attrib.get("id") == "lots-data")
        assert "]]>" in json.loads(str(esc_el.text))["lots"][0]["caveat"]

        valid_head = '<?xml version="1.0" encoding="UTF-8"?><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900" width="1600" height="900">'
        four_texts = "".join(f'<text font-family="DejaVu Sans">Line {i}</text>' for i in range(4))
        three_texts = "".join(f'<text font-family="DejaVu Sans">Line {i}</text>' for i in range(3))
        missing_font_svg = (
            valid_head
            + '<g font-family="DejaVu Sans">'
            + "".join(f'<text font-family="DejaVu Sans">Ok {i}</text>' for i in range(3))
            + "<text>Inherited font only</text></g></svg>"
        )
        for bad_svg in (
            valid_head + "<text>broken & unescaped</text></svg>",
            '<?xml version="1.0" encoding="UTF-8"?><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 960" width="1600" height="960"></svg>',
            valid_head + f'<rect fill="{BANNED_VIOLET_HEX_CODES[0]}"/>{four_texts}</svg>',
            valid_head + f'<rect fill="{BANNED_VIOLET_HEX_CODES[1]}"/>{four_texts}</svg>',
            valid_head + f'<rect fill="{BANNED_VIOLET_HEX_CODES[2]}"/>{four_texts}</svg>',
            valid_head + f"<text>{_BANNED_CRS_4326}</text>{four_texts}</svg>",
            valid_head + "</svg>",
            valid_head + three_texts + "</svg>",
        ):
            with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
                proc.validate_svg_xml_and_palette(bad_svg, "neg_case.svg")
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\].*font-family"):
            proc.validate_svg_xml_and_palette(missing_font_svg, "generic.svg", require_explicit_text_font=True)
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\].*font-family"):
            proc.validate_svg_xml_and_palette(missing_font_svg, "snowflake/assets/01_architecture_h3_res12.svg")
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\].*svg_max_bytes"):
            proc.validate_svg_xml_and_palette(valid_head + four_texts + "</svg>", "size_case.svg", svg_max_bytes=50)
