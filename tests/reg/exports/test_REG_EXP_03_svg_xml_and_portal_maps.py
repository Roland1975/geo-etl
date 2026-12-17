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
    THEMATIC_MAP_ASSET_FILENAMES,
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

        ov_div_dir = self.tmp_path / "ov_div"
        ov_div_dir.mkdir(parents=True, exist_ok=True)
        env_rows = [
            {"country_iso2": "'BE'", "geometry": "ST_GeomFromText('MULTIPOLYGON(((2.5 49.5,6.4 49.5,6.4 51.5,2.5 51.5,2.5 49.5)))')"},
            {"country_iso2": "'LU'", "geometry": "ST_GeomFromText('MULTIPOLYGON(((5.7 49.4,6.5 49.4,6.5 50.2,5.7 50.2,5.7 49.4)))')"},
        ]
        (ov_div_dir / "country_envelopes.parquet").write_bytes(self.given_parquet("env_belu", v3.get_contract("country_envelopes"), env_rows, filename="country_envelopes.parquet").read_bytes())
        cfg_s30 = dict(self.config, **{"exp_build_canonical_packs.catalog_version": "v1.0", "exp_build_canonical_packs.release_mode": "COMMERCIAL", "exp_assemble_portal_kits_and_map.export_ascii_reports": True})
        proc = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30)
        run_rep_dir = self.tmp_path / "run_reports"
        res = proc.process_portal_kits_and_map(
            canonical_root=canonical_root, rollups_root=rollups_root, release_dir=rel_dir,
            reports_out_dir=self.tmp_path / "stage30_out", run_reports_dir=run_rep_dir,
            lineage_meta={"parent_iso_run_id": "ISO_REF_BENELUX", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "drop_date": "2026-12-09"},
            overture_divisions_dir=ov_div_dir, root_dir=Path("."),
        )

        # 1) Exact 15 SVGs inventory (12 Datarade assets + 1 coverage map + 2 lots maps), root==mirror parity, < 1.5 MB ceiling & summary metrics
        active_portals = ("datarade",)
        assert res["summary_metrics"]["portal_coverage_maps_count"] == 1 and res["summary_metrics"]["asset_svgs_count"] == 12 and THEMATIC_MAP_ASSET_FILENAMES == ("05_map_samples.svg",)
        assert all(not (rel_dir / p).exists() for p in PORTAL_ORDER if p not in active_portals)
        root_map, mirror_map = rel_dir / "reports" / "commercial_lots_map.svg", run_rep_dir / "commercial_lots_map.svg"
        assert root_map.is_file() and mirror_map.is_file() and root_map.read_text(encoding="utf-8") == mirror_map.read_text(encoding="utf-8")
        portal_cov_maps = {p: rel_dir / p / "reports" / f"coverage_map_{p}.svg" for p in active_portals}
        editorial_svgs = [rel_dir / p / "assets" / f for p in active_portals for f in ASSET_SVG_FILENAMES if not f.startswith("05")]
        samples_svgs = [rel_dir / p / "assets" / "05_map_samples.svg" for p in active_portals]
        terr_map_svgs = [p_svg for p in active_portals for p_svg in sorted((rel_dir / p / "assets").glob("05_map_*.svg")) if p_svg.name != "05_map_samples.svg"]
        all_15_svgs = [root_map, mirror_map, *portal_cov_maps.values(), *editorial_svgs, *samples_svgs, *terr_map_svgs]
        assert len(editorial_svgs) == 5 and len(samples_svgs) == 1 and len(terr_map_svgs) == 6 and len(all_15_svgs) == 15
        assert all(p.is_file() and p.stat().st_size < 1_500_000 for p in all_15_svgs)
        assert all(not any((rel_dir / p / "assets" / leg).exists() for leg in ("05_territory_coverage_map.svg", "05a_corridor_and_countries.svg", "05b_regional_packs_split.svg", "05c_free_samples_zoom.svg")) for p in active_portals)

        # 2) Strict ET.fromstring(), 1600x900, 0 violet, 0 paint-order, 0 legacy CRS, Light-Mode #F8FAFC & explicit font-family on 12 assets
        for svg_p in all_15_svgs:
            txt = svg_p.read_text(encoding="utf-8")
            root = ET.fromstring(txt)
            assert root.attrib["viewBox"] == "0 0 1600 900" and root.attrib["width"] == "1600" and root.attrib["height"] == "900"
            assert 'fill="#F8FAFC"' in txt and "#0B1120" not in txt.upper() and "paint-order" not in txt.lower() and _BANNED_CRS_4326 not in txt.upper() and _BANNED_CRS_3812 not in txt.upper()
            assert all(code.upper() not in txt.upper() for code in BANNED_VIOLET_HEX_CODES), f"Violet color leaked in {svg_p}"
        banned_jargon = ("B1_SPINE", "is_partial_border_hex", "0 WKB overhead, 100k row groups", "ENCLAVE_BARRIER")
        for asset_p in [*editorial_svgs, *samples_svgs, *terr_map_svgs]:
            a_txt = asset_p.read_text(encoding="utf-8")
            a_texts = [el for el in ET.fromstring(a_txt).iter(f"{_SVG_NS}text") if "".join(el.itertext()).strip()]
            assert len(a_texts) >= 8 and all(bool(el.attrib.get("font-family", "").strip()) for el in a_texts) and "<script" not in a_txt
        for ed_p in editorial_svgs:
            ed_txt = ed_p.read_text(encoding="utf-8")
            assert 'fill="#FFFFFF"' in ed_txt and 'fill="#0F172A"' in ed_txt and "~10 m" in ed_txt and "~175 m" in ed_txt and all(j not in ed_txt for j in banned_jargon)

        # 3) Dissociated 05_map_{slug}.svg (6) & 05_map_samples.svg: double-text halo, sapphire palette, 0 #005A9C & inter-portal sealing
        exp_tmaps = {"datarade": 6}
        halo_toks = ('fill="none" stroke="#FFFFFF"', 'stroke-linejoin="round"', 'fill="#0F172A" stroke="none"')
        for portal in active_portals:
            other_p = [o for o in PORTAL_ORDER if o != portal]
            p_tmaps = [p_svg for p_svg in sorted((rel_dir / portal / "assets").glob("05_map_*.svg")) if p_svg.name != "05_map_samples.svg"]
            assert len(p_tmaps) == exp_tmaps[portal]
            p_mf_paths = {f["path"] for f in json.loads((rel_dir / portal / "manifests" / "release_manifest.json").read_text(encoding="utf-8"))["files"]}
            assert f"reports/coverage_map_{portal}.svg" in p_mf_paths and "assets/05_map_samples.svg" in p_mf_paths
            for mp in [*p_tmaps, rel_dir / portal / "assets" / "05_map_samples.svg"]:
                m_txt = mp.read_text(encoding="utf-8")
                assert f"assets/{mp.name}" in p_mf_paths and "<clipPath" in m_txt and "#1E40AF" in m_txt and "#2563EB" in m_txt and "#005A9C" not in m_txt.upper()
                assert all(ht in m_txt for ht in halo_toks) and all(o not in m_txt.lower() for o in other_p)
            be_txt = (rel_dir / portal / "assets" / "05_map_be_national.svg").read_text(encoding="utf-8")
            corr_txt = (rel_dir / portal / "assets" / "05_map_benelux_fr_de_corridor.svg").read_text(encoding="utf-8")
            assert 'id="country-contours"' in be_txt and "Exact H3 Res 6 Union" in be_txt and "Tight Concave Hull" not in be_txt and "QA_MISSING_ADMIN" not in be_txt and "QA_MISSING_ADMIN" not in corr_txt
            s_txt = (rel_dir / portal / "assets" / "05_map_samples.svg").read_text(encoding="utf-8")
            assert "clip-sample-0" in s_txt and "Uccle" in s_txt and "Arlon" in s_txt and "Individual H3 Res 6 Tiles (" in s_txt and "Tight Concave Hull" not in s_txt

        # 4) Interactive maps: clip-path, borders AFTER hex-grid, double-text halo, #kpi-cc-1/#kpi-cc-2, CTM, CDATA & 0 initial overlap on 4 portals
        active_fills = set(VIOLET_FREE_PALETTE) | {"url(#overlap-hatch)"}
        for imap in [root_map, *portal_cov_maps.values()]:
            txt = imap.read_text(encoding="utf-8")
            assert '<clipPath id="map-clip">' in txt and txt.index('id="hex-grid"') < txt.index('id="country-contours"')
            assert all(ht in txt for ht in halo_toks) and 'id="kpi-cc-1"' in txt and 'id="kpi-cc-2"' in txt and 'id="kpi-cc"' not in txt
            assert '<script type="application/json" id="lots-data"><![CDATA[' in txt and "e.offsetX" not in txt
            assert all(tok in txt for tok in ("getScreenCTM", "inverse()", "createSVGPoint", "Math.min(1300", "Math.min(876"))
            root = ET.fromstring(txt)
            payload = json.loads(str(next(el for el in root.iter(f"{_SVG_NS}script") if el.attrib.get("id") == "lots-data").text))
            assert any("&" in str(lot["name"]) for lot in payload["lots"])
            hex_paths = list(next(el for el in root.iter(f"{_SVG_NS}g") if el.attrib.get("id") == "hex-grid").findall(f"{_SVG_NS}path"))
            fills = [hp.attrib.get("fill", "") for hp in hex_paths]
            assert len(hex_paths) > 0 and all(f and f.lower() not in ("black", "#000", "#000000") for f in fills) and any(f in active_fills for f in fills)
            if imap != root_map:
                assert bin(int(payload["initial_sel"])).count("1") == 1 and "(Overlap: 0)" in txt and "url(#overlap-hatch)" not in fills
                assert all(o not in txt.lower() for o in PORTAL_ORDER if o != imap.parent.parent.name)

        # 5) Root manifest + CDATA ']]>' escaping round-trip & Fail-Fast negative guards
        assert "reports/commercial_lots_map.svg" in {f["path"] for f in json.loads((rel_dir / "manifests" / "release_manifest.json").read_text(encoding="utf-8"))["files"]}
        catalog = validate_commercial_exports_catalog(root_dir=Path("."))
        _, t_metrics = proc.build_territory_boundaries_geojson(canonical_root, rollups_root, catalog["territories"])
        t_metrics["benelux_fr_de_corridor"]["bounds_caveat_note"] = "Escape test ]]> & XML guard"
        map_geom = proc._extract_res6_tile_matrix_and_contours(canonical_root, catalog["territories"], ov_div_dir, 500.0)
        assert "BE" in map_geom["country_rings_xy"] and "LU" in map_geom["country_rings_xy"]
        esc_res = proc.render_commercial_lots_map_svg(self.tmp_path / "esc_map.svg", catalog, t_metrics, map_geom, 1_500_000, "v1.0")
        assert r"]]\u003e" in esc_res["svg_text"] and "]]>" in json.loads(str(next(el for el in ET.fromstring(esc_res["svg_text"]).iter(f"{_SVG_NS}script") if el.attrib.get("id") == "lots-data").text))["lots"][0]["caveat"]
        pb_tpl = proc._load_yaml_template(Path("config/templates/exports/playbooks_and_legal_templates.yaml"))
        synth_ring = [(3900000.0, 3080000.0), (3940000.0, 3080000.0), (3940000.0, 3110000.0), (3900000.0, 3110000.0), (3900000.0, 3080000.0)]
        mg_both = {**map_geom, "territory_hull_xy": {s: {"rings": [synth_ring], "bounds": (3900000.0, 3940000.0, 3080000.0, 3110000.0)} for s in ("be_national", "sample_brussels_uccle", "sample_arlon_lux_border")}}
        be_m_qa = {**t_metrics["be_national"], "bounds_caveat_note": "Full BE; includes 99 QA_MISSING_ADMIN cells"}
        be_h_svg, _ = proc._render_single_territory_map_svg("datarade", "Datarade", "be_national", be_m_qa, mg_both, pb_tpl, "v1.0", 1_500_000)
        smp_h_svg, _ = proc._render_samples_map_svg("datarade", "Datarade", t_metrics, mg_both, pb_tpl, "v1.0", 1_500_000)
        assert '<path d="M' in be_h_svg.split('class="territory-coverage-fill"', 1)[1].split("</g>", 1)[0] and "Exact H3 Res 6 Union" in be_h_svg and "Tight Concave Hull" not in be_h_svg and "QA_MISSING_ADMIN" not in be_h_svg
        smp_g_blocks = [seg.split("</g>", 1)[0] for seg in smp_h_svg.split('class="sample-hex-tiles"')[1:]]
        assert len(smp_g_blocks) == 2 and "Individual H3 Res 6 Tiles (" in smp_h_svg and "Tight Concave Hull" not in smp_h_svg
        assert smp_g_blocks[0].count('<path d="M') == len(map_geom["slug_r6"]["sample_brussels_uccle"]) and smp_g_blocks[1].count('<path d="M') == len(map_geom["slug_r6"]["sample_arlon_lux_border"])

        valid_head = '<?xml version="1.0" encoding="UTF-8"?><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900" width="1600" height="900">'
        four_texts = "".join(f'<text font-family="DejaVu Sans">Line {i}</text>' for i in range(4))
        missing_font_svg = valid_head + '<g font-family="DejaVu Sans">' + "".join(f'<text font-family="DejaVu Sans">Ok {i}</text>' for i in range(3)) + "<text>Inherited</text></g></svg>"
        for bad_svg in (
            valid_head + "<text>broken & unescaped</text></svg>",
            '<?xml version="1.0" encoding="UTF-8"?><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 960" width="1600" height="960"></svg>',
            *(valid_head + f'<rect fill="{h}"/>{four_texts}</svg>' for h in BANNED_VIOLET_HEX_CODES),
            valid_head + f"<text>{_BANNED_CRS_4326}</text>{four_texts}</svg>", valid_head + "</svg>",
            valid_head + "".join(f'<text font-family="DejaVu Sans">L{i}</text>' for i in range(3)) + "</svg>",
        ):
            with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
                proc.validate_svg_xml_and_palette(bad_svg, "neg_case.svg")
        for lbl in ("generic.svg", "datarade/assets/05_map_be_national.svg"):
            with pytest.raises(ValueError, match=r"\[REG-EXP-03\].*font-family"):
                proc.validate_svg_xml_and_palette(missing_font_svg, lbl, require_explicit_text_font=(lbl == "generic.svg"))
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\].*svg_max_bytes"):
            proc.validate_svg_xml_and_palette(valid_head + four_texts + "</svg>", "size_case.svg", svg_max_bytes=50)
