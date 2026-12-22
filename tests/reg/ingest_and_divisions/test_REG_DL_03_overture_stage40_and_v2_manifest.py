# tests/reg/ingest_and_divisions/test_REG_DL_03_overture_stage40_and_v2_manifest.py

import csv
import hashlib
import json
from typing import Any, Dict, List
import h3
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_dag_routing import get_stage_run_dir
from executors.exec_overture_profile_territory_rules import run as run_ov_stage40
from tests.base_test import BaseGeoETLTest
from tools.overture_admin import OvertureAdminTool

_ACTIVE_8 = (
    "addresses_address", "base_land_use", "base_water", "buildings_building",
    "places_place", "transportation_segment", "divisions_division", "divisions_division_area",
)
_DIV_KEYS = (
    ("L1_country", "division_L1_country.parquet"), ("L2_region", "division_L2_region.parquet"),
    ("L3_admin", "division_L3_admin.parquet"), ("L4_locality", "division_L4_locality.parquet"),
    ("L5_neighborhood", "division_L5_neighborhood.parquet"),
    ("division_h3_res9_bridge", "division_h3_res9_bridge.parquet"), ("country_envelopes", "country_envelopes.parquet"),
)


class TestRegDl03OvertureStage40AndV2Manifest(BaseGeoETLTest):
    """[REG-DL-03], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] OVERTURE Stage 40 territory profiler (building_part 4A) & overture_v2 atomic promote."""

    def test_REG_DL_03_overture_stage40_and_v2_manifest(self) -> None:
        rel, ds = "2026-10-21.0", "crossborder_mock"
        ov_root = self.tmp_path / "data" / "in" / "overture"
        ds_dir = ov_root / rel / ds
        runs_root = self.tmp_path / "data" / "runs"
        prev_run = runs_root / "overture" / f"OVERTURE_20261222T090000_{rel}_{ds}"
        run_dir = runs_root / "overture" / f"OVERTURE_20261222T100000_{rel}_{ds}"
        prev_div_dir = prev_run / "derived" / "divisions"
        prev_div_dir.mkdir(parents=True, exist_ok=True)
        run_dir.mkdir(parents=True, exist_ok=True)
        man_path = ov_root / "manifests" / "overture_manifest.json"

        cfg: Dict[str, Any] = dict(self.config)
        cfg.update({
            "global.output_base_dir": runs_root.as_posix(),
            "global.overture_base_dir": ov_root.as_posix(), "global.overture_manifest_path": man_path.as_posix(),
            "global.overture_swap_lock_path": (ov_root / ".overture_swap.lock").as_posix(), "global.export_parquet": True,
            "overture_fetch_raw.candidate_release": rel, "overture_fetch_raw.candidate_dataset": ds,
            "overture_profile_territory_rules.building_3d_rules_cfg_csv": "config/csv/building_3d_rules_cfg.csv",
            "overture_profile_territory_rules.street_lexical_rules_cfg_csv": "config/csv/street_lexical_rules_cfg.csv",
            "overture_profile_territory_rules.profiler_memory_limit_gb": 4, "overture_profile_territory_rules.unit_3d_signal_min_pct": 5.0,
            "overture_profile_territory_rules.warn_unit_unmatched_pct": 5.0, "overture_profile_territory_rules.residuals_top_k": 100,
            "overture_profile_territory_rules.min_chain_occurrences": 2, "overture_profile_territory_rules.export_ascii_reports": True,
        })
        pts = {"BE": (50.84, 4.35, "BE-BRU", "FR_NL"), "FR": (50.63, 3.06, "FR-HDF", "FR"), "NL": (50.85, 5.69, "NL-LI", "NL"), "DE": (50.77, 6.08, "DE-NW", "DE"), "LU": (49.61, 6.13, "LU-LU", "FR_DE_LB")}
        bridge_rows: List[Dict[str, Any]] = []
        for c, (lat, lon, reg, lz) in pts.items():
            h9 = int(h3.latlng_to_cell(lat, lon, 9), 16)
            h8 = int(h3.cell_to_parent(h3.int_to_str(h9), 8), 16)
            bridge_rows.append({
                "h3_cell": str(h9), "parent_h3_cell": str(h8), "hierarchy_level": "4",
                "division_id": f"'div_{c}'", "parent_division_id": f"'c_{c}'", "subtype": "'locality'",
                "country_iso2": f"'{c}'", "region_scope": f"'{reg}'", "language_zone": f"'{lz}'",
                "name": f"'{c}'", "name_fr": f"'{c}'", "name_nl": f"'{c}'", "name_de": f"'{c}'", "name_lb": f"'{c}'", "name_local": f"'{c}'",
            })
        self.given_parquet(
            "mock_ov_bridge", ParquetContractValidator.get_overture_division_bridge_contract(), bridge_rows,
            filename=f"data/runs/overture/{prev_run.name}/derived/divisions/division_h3_res9_bridge.parquet",
        )

        addr_c = {
            "id": "VARCHAR", "street": "VARCHAR", "number": "VARCHAR", "unit": "VARCHAR", "postcode": "VARCHAR",
            "country": "VARCHAR", "geometry": "GEOMETRY('OGC:CRS84')", "sources": "STRUCT(dataset VARCHAR)[]",
            "bbox": "STRUCT(xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE)",
        }
        mk_pt = lambda c: f"ST_GeomFromText('POINT({pts[c][1]} {pts[c][0]})')::GEOMETRY('OGC:CRS84')"
        mk_bb = lambda c: f"{{'xmin': {pts[c][1]}, 'xmax': {pts[c][1]}, 'ymin': {pts[c][0]}, 'ymax': {pts[c][0]}}}"
        addr_rows = [
            {"id": "'a1'", "street": "'Rue Haute - Hoogstraat'", "number": "'10'", "unit": "'0201'", "postcode": "'1000'", "country": "'BE'", "geometry": mk_pt("BE"), "sources": "[{'dataset': 'BOSA'}]", "bbox": mk_bb("BE")},
            {"id": "'a2'", "street": "'Rue Haute - Hoogstraat'", "number": "'12'", "unit": "'WEIRD_99'", "postcode": "'1000'", "country": "'BE'", "geometry": mk_pt("BE"), "sources": "[{'dataset': 'BOSA'}]", "bbox": mk_bb("BE")},
            {"id": "'a3'", "street": "'Rue de Paris'", "number": "'5'", "unit": "NULL", "postcode": "'59000'", "country": "'FR'", "geometry": mk_pt("FR"), "sources": "[{'dataset': 'BAN'}]", "bbox": mk_bb("FR")},
            {"id": "'a4'", "street": "'Markt'", "number": "'1'", "unit": "'a-2'", "postcode": "'6211 AA'", "country": "'NL'", "geometry": mk_pt("NL"), "sources": "[{'dataset': 'BAG'}]", "bbox": mk_bb("NL")},
            {"id": "'a5'", "street": "'Hauptstraße'", "number": "'3'", "unit": "NULL", "postcode": "'52062'", "country": "'DE'", "geometry": mk_pt("DE"), "sources": "[{'dataset': 'DE_OA'}]", "bbox": mk_bb("DE")},
            {"id": "'a6'", "street": "'Grand-Rue'", "number": "'7'", "unit": "NULL", "postcode": "'L-1660'", "country": "'LU'", "geometry": mk_pt("LU"), "sources": "[{'dataset': 'LU_CACLR'}]", "bbox": mk_bb("LU")},
        ]
        self.given_parquet("mock_ov_addr", addr_c, addr_rows, filename=f"data/in/overture/{rel}/{ds}/raw_addresses_address_{ds}.parquet")

        bld_c = {"id": "VARCHAR", "subtype": "VARCHAR", "class": "VARCHAR", "height": "DOUBLE", "num_floors": "INTEGER", "geometry": "GEOMETRY('OGC:CRS84')", "bbox": "STRUCT(xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE)"}
        bp_c = {"id": "VARCHAR", "building_id": "VARCHAR", "height": "DOUBLE", "num_floors": "INTEGER", "geometry": "GEOMETRY('OGC:CRS84')", "bbox": "STRUCT(xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE)"}
        self.given_parquet("mock_ov_bld", bld_c, [{"id": "'b1'", "subtype": "'residential'", "class": "'apartments'", "height": "12.4", "num_floors": "4", "geometry": mk_pt("BE"), "bbox": mk_bb("BE")}], filename=f"data/in/overture/{rel}/{ds}/raw_buildings_building_{ds}.parquet")
        self.given_parquet("mock_ov_bp", bp_c, [{"id": "'bp1'", "building_id": "'b1'", "height": "9.3", "num_floors": "3", "geometry": mk_pt("BE"), "bbox": mk_bb("BE")}], filename=f"data/in/overture/{rel}/{ds}/raw_buildings_building_part_{ds}.parquet")

        plc_c = {
            "id": "VARCHAR", "confidence": "DOUBLE", "operating_status": "VARCHAR", "basic_category": "VARCHAR",
            "brand": "STRUCT(wikidata VARCHAR, names STRUCT(primary VARCHAR))",
            "names": "STRUCT(primary VARCHAR)", "geometry": "GEOMETRY('OGC:CRS84')",
            "bbox": "STRUCT(xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE)",
        }
        plc_rows = [
            {"id": "'p1'", "confidence": "0.9", "operating_status": "'open'", "basic_category": "'grocery'", "brand": "{'wikidata': 'Q123', 'names': {'primary': 'Delhaize'}}", "names": "{'primary': 'Delhaize'}", "geometry": mk_pt("BE"), "bbox": mk_bb("BE")},
            {"id": "'p2'", "confidence": "0.8", "operating_status": "'open'", "basic_category": "'bakery'", "brand": "{'wikidata': NULL, 'names': {'primary': 'Paul'}}", "names": "{'primary': 'Paul'}", "geometry": mk_pt("FR"), "bbox": mk_bb("FR")},
            {"id": "'p3'", "confidence": "0.7", "operating_status": "NULL", "basic_category": "'cafe'", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "names": "{'primary': 'Café Weiß'}", "geometry": mk_pt("LU"), "bbox": mk_bb("LU")},
            {"id": "'p4'", "confidence": "0.8", "operating_status": "NULL", "basic_category": "'cafe'", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "names": "{'primary': 'Cafe Weiss'}", "geometry": mk_pt("DE"), "bbox": mk_bb("DE")},
            {"id": "'p5'", "confidence": "0.85", "operating_status": "'open'", "basic_category": "'bakery'", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "names": "{'primary': 'Boulangerie Dupuis'}", "geometry": mk_pt("BE"), "bbox": mk_bb("BE")},
            {"id": "'p6'", "confidence": "0.95", "operating_status": "'open'", "basic_category": "'ev_charging_station'", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "names": "{'primary': 'ENGIE Vianeo'}", "geometry": mk_pt("FR"), "bbox": mk_bb("FR")},
        ]
        self.given_parquet("mock_ov_plc", plc_c, plc_rows, filename=f"data/in/overture/{rel}/{ds}/raw_places_place_{ds}.parquet")

        # 1. Fail-Fast when divisions missing (no local derived/divisions and empty inputs_dict)
        empty_run = runs_root / "overture" / f"OVERTURE_20261222T080000_{rel}_{ds}"
        empty_run.mkdir(parents=True, exist_ok=True)
        with pytest.raises(FileNotFoundError, match=r"\[REG-DL-03\]"):
            run_ov_stage40(cfg, empty_run, "overture_profile_territory_rules", {})

        # 1b. Execute incremental Stage 40 (hardlink divisions from prev_run) & validate 6 Parquets + 4 CSVs + manifest
        run_ov_stage40(cfg, run_dir, "overture_profile_territory_rules", {"overture_build_division_store": prev_div_dir})
        assert not (ds_dir / "derived").exists()
        div_dir = run_dir / "derived" / "divisions"
        assert (prev_div_dir / "division_h3_res9_bridge.parquet").stat().st_ino == (div_dir / "division_h3_res9_bridge.parquet").stat().st_ino
        prof_dir = run_dir / "derived" / "profiles"
        p_man = json.loads((prof_dir / "profiles_manifest.json").read_text(encoding="utf-8"))
        assert p_man["manifest_schema"] == "overture_profiles_v1" and len(p_man["artifacts"]) == 6 and "poi_brand_catalog_full" in p_man["artifacts"] and len(p_man["derived_csvs"]) == 4

        ap_rows = {r[0]: r for r in self.db.execute(f"SELECT country_iso2, pct_unit_unmatched, pct_street_eszett, pct_street_bilingual_dash, has_unit_3d_signal, postcode_regex_dominant FROM read_parquet('{(prof_dir / 'address_profile_by_cell.parquet').as_posix()}')").fetchall()}
        assert ap_rows["BE"][1] == 50.0 and ap_rows["BE"][3] == 100.0 and ap_rows["BE"][4] is True and ap_rows["BE"][5] == "DDDD"
        assert ap_rows["NL"][4] is True and ap_rows["NL"][5] == "DDDD AA" and ap_rows["FR"][4] is False and ap_rows["LU"][4] is False and ap_rows["DE"][2] == 100.0
        b_row = self.db.execute(f"SELECT n_buildings, n_building_parts, med_floor_height_m FROM read_parquet('{(prof_dir / 'building_3d_calibration.parquet').as_posix()}') WHERE country_iso2='BE' AND subtype='residential'").fetchone()
        assert b_row == (1, 1, 3.1)

        cat_rows = {r[0]: r for r in self.db.execute(f"SELECT brand_key, occurrence_count, is_chain, countries_pipe, primary_categories_pipe, dominant_basic_category, inferred_brand_kind FROM read_parquet('{(prof_dir / 'poi_brand_catalog_full.parquet').as_posix()}')").fetchall()}
        assert cat_rows["nm:boulangerie dupuis"][1:3] == (1, False) and cat_rows["nm:boulangerie dupuis"][6] == "HOSPITALITY_CHAIN"
        assert cat_rows["nm:cafe weiss"][3:7] == ("DE|LU", "cafe", "cafe", "HOSPITALITY_CHAIN")
        assert cat_rows["wd:Q123"][6] == "RETAIL_LOCOMOTIVE" and cat_rows["nm:engie vianeo"][6] == "EV_CHARGING"
        ch_keys = {r[0] for r in self.db.execute(f"SELECT brand_key FROM read_parquet('{(prof_dir / 'poi_brand_chains.parquet').as_posix()}')").fetchall()}
        assert {"wd:Q123", "bp:paul", "nm:cafe weiss"}.issubset(ch_keys) and "nm:boulangerie dupuis" not in ch_keys

        with (prof_dir / "poi_brand_chains_review.csv").open("r", encoding="utf-8", newline="") as fh:
            rev_by_k = {r["brand_key"]: r for r in csv.DictReader(fh)}
        assert rev_by_k["wd:Q123"]["is_in_brands_cfg"] == "true" and rev_by_k["bp:paul"]["is_in_brands_cfg"] == "true"
        assert rev_by_k["nm:cafe weiss"]["is_in_brands_cfg"] == "false" and "nm:boulangerie dupuis" not in rev_by_k
        for csv_fn in ("address_unmatched_residuals.csv", "building_3d_calibration.csv", "places_quality_calibration.csv"):
            assert len((prof_dir / csv_fn).read_text(encoding="utf-8").splitlines()) >= 2

        lu_null = self.db.execute(f"SELECT pct_status_null FROM read_parquet('{(prof_dir / 'places_quality_calibration.parquet').as_posix()}') WHERE country_iso2='LU'").fetchone()
        assert lu_null is not None and lu_null[0] == 100.0
        rep_txt = (get_stage_run_dir(cfg, run_dir, "overture_profile_territory_rules") / "reports" / "01_report_overture_territory_profiles.txt").read_text(encoding="utf-8")
        assert "PROBE_UNIT_UNMATCHED_RATE" in rep_txt and "WARN" in rep_txt and "artifacts=6/6 | derived_csvs=4/4" in rep_txt

        # 2. Negative Z-Order tests [GLOBAL-ARC-50] on poi_brand_chains & poi_brand_catalog_full
        bad_ch = self.given_parquet("mock_bad_ch", ParquetContractValidator.get_poi_brand_chains_contract(), [
            {"brand_key": "'wd:Q2'", "key_source": "'wikidata'", "brand_wikidata": "'Q2'", "brand_name_primary": "'B'", "norm_name": "'b'", "occurrence_count": "2", "n_countries": "1", "has_explicit_brand": "TRUE", "is_chain": "TRUE"},
            {"brand_key": "'wd:Q1'", "key_source": "'wikidata'", "brand_wikidata": "'Q1'", "brand_name_primary": "'A'", "norm_name": "'a'", "occurrence_count": "2", "n_countries": "1", "has_explicit_brand": "TRUE", "is_chain": "TRUE"},
        ], filename="bad_poi_brand_chains.parquet")
        with pytest.raises(ValueError, match="GLOBAL-ARC-50"):
            ParquetContractValidator.validate_file(self.db, bad_ch, ParquetContractValidator.get_poi_brand_chains_contract(), require_misc=False)
        cat_c = ParquetContractValidator().get_contract("poi_brand_catalog_full")
        bad_cat = self.given_parquet("mock_bad_cat", cat_c, [
            {"brand_key": "'nm:z'", "key_source": "'name_primary'", "brand_wikidata": "NULL", "brand_name_primary": "'Z'", "norm_name": "'z'", "occurrence_count": "1", "n_countries": "1", "countries_pipe": "'BE'", "primary_categories_pipe": "'cafe'", "dominant_basic_category": "'cafe'", "has_explicit_brand": "FALSE", "is_chain": "FALSE", "inferred_brand_kind": "'HOSPITALITY_CHAIN'"},
            {"brand_key": "'nm:a'", "key_source": "'name_primary'", "brand_wikidata": "NULL", "brand_name_primary": "'A'", "norm_name": "'a'", "occurrence_count": "1", "n_countries": "1", "countries_pipe": "'BE'", "primary_categories_pipe": "'cafe'", "dominant_basic_category": "'cafe'", "has_explicit_brand": "FALSE", "is_chain": "FALSE", "inferred_brand_kind": "'HOSPITALITY_CHAIN'"},
        ], filename="bad_poi_brand_catalog_full.parquet")
        with pytest.raises(ValueError, match="GLOBAL-ARC-50"):
            ParquetContractValidator.validate_file(self.db, bad_cat, cat_c, require_misc=False)

        # 3. Promote overture_v2 Fail-Fast (missing divisions, SHA-256 tamper) + multi-dataset merge preservation
        for sk in _ACTIVE_8:
            p_raw = ds_dir / f"raw_{sk}_{ds}.parquet"
            if not p_raw.is_file():
                pq.write_table(pa.table({"id": ["x1"]}), p_raw, compression="SNAPPY")
        (ds_dir / "dataset_manifest.json").write_text(json.dumps({"schema_version": "overture_v1", "contract_compatible": True, "diff_severity": "INFO"}), encoding="utf-8")
        tool = OvertureAdminTool(config=cfg)
        with pytest.raises(FileNotFoundError, match=r"\[REG-DL-03\].*derived_divisions"):
            tool.execute(overture_promote=True, release=rel, dataset=ds)

        div_arts: Dict[str, Any] = {}
        for k, fn in _DIV_KEYS:
            fp = div_dir / fn
            if not fp.is_file():
                pq.write_table(pa.table({"id": ["d1"]}), fp, compression="ZSTD")
            with fp.open("rb") as fh:
                div_arts[k] = {"filename": fn, "row_count": 1, "size_bytes": fp.stat().st_size, "sha256": hashlib.file_digest(fh, "sha256").hexdigest()}
        (div_dir / "divisions_manifest.json").write_text(json.dumps({"manifest_schema": "overture_divisions_v1", "artifacts": div_arts}), encoding="utf-8")

        # Tamper SHA-256 in profiles_manifest.json -> ValueError Fail-Fast
        tampered = dict(p_man)
        tampered["artifacts"] = dict(p_man["artifacts"])
        tampered["artifacts"]["poi_brand_chains"] = dict(p_man["artifacts"]["poi_brand_chains"], sha256="0" * 64)
        (prof_dir / "profiles_manifest.json").write_text(json.dumps(tampered), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[REG-DL-03\].*SHA-256"):
            tool.execute(overture_promote=True, release=rel, dataset=ds)
        (prof_dir / "profiles_manifest.json").write_text(json.dumps(p_man), encoding="utf-8")

        prom1 = tool.execute(overture_promote=True, release=rel, dataset=ds)
        assert prom1["schema_version"] == "overture_v2" and ds in prom1["datasets"]
        ov_m1 = json.loads(man_path.read_text(encoding="utf-8"))
        assert ov_m1["datasets"][ds]["derived_run_id"] == run_dir.name and ov_m1["datasets"][ds]["derived_dir"] == (run_dir / "derived").as_posix()
        ds_m1 = json.loads((ds_dir / "dataset_manifest.json").read_text(encoding="utf-8"))
        assert ds_m1["schema_version"] == "overture_v1" and not any(k.startswith("derived_") for k in ds_m1)
        assert not (ds_dir / "derived").exists()

        # Seed second dataset capsule & verify filtered promote merges without erasing first dataset
        ds2 = "brussels"
        ds2_dir = ov_root / rel / ds2
        ds2_run = runs_root / "overture" / f"OVERTURE_20261222T100500_{rel}_{ds2}"
        for sub, keys in (("divisions", _DIV_KEYS), ("profiles", [(k, f"{k}.parquet") for k in p_man["artifacts"]])):
            sd = ds2_run / "derived" / sub
            sd.mkdir(parents=True, exist_ok=True)
            arts = {}
            for k, fn in keys:
                fp = sd / fn
                pq.write_table(pa.table({"id": ["z1"]}), fp, compression="ZSTD")
                with fp.open("rb") as fh:
                    arts[k] = {"filename": fn, "row_count": 1, "size_bytes": fp.stat().st_size, "sha256": hashlib.file_digest(fh, "sha256").hexdigest()}
            (sd / f"{sub}_manifest.json").write_text(json.dumps({"manifest_schema": f"overture_{sub}_v1", "artifacts": arts}), encoding="utf-8")
        ds2_dir.mkdir(parents=True, exist_ok=True)
        for sk in _ACTIVE_8:
            pq.write_table(pa.table({"id": ["y1"]}), ds2_dir / f"raw_{sk}_{ds2}.parquet", compression="SNAPPY")
        (ds2_dir / "dataset_manifest.json").write_text(json.dumps({"schema_version": "overture_v1", "contract_compatible": True, "diff_severity": "INFO"}), encoding="utf-8")

        prom2 = tool.execute(overture_promote=True, release=rel, dataset=ds2)
        assert set(prom2["datasets"]) == {ds, ds2}
        ov_m2 = json.loads(man_path.read_text(encoding="utf-8"))
        assert ov_m2["schema_version"] == "overture_v2" and ov_m2["datasets"][ds2]["derived_run_id"] == ds2_run.name
        assert json.loads((ds2_dir / "dataset_manifest.json").read_text(encoding="utf-8"))["schema_version"] == "overture_v1"
        assert not (ds2_dir / "derived").exists()
