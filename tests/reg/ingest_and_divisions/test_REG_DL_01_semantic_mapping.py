# tests/reg/ingest_and_divisions/test_REG_DL_01_semantic_mapping.py

from typing import Any, Dict

from core.logic_ingest_overture_transit import SemanticMappingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegDl01SemanticMapping(BaseGeoETLTest):
    """
    [REG-DL-01], [GLOBAL-ARC-12] & [GLOBAL-DEF-TOI] Validates Overture 2026-10-21.0 taxonomy.primary,
    TOI spatial filtering, CSV config rules, SNCB rail replacement, and Parquet->ASCII audit report.
    """

    def test_REG_DL_01_data_driven_semantic_mapping(self) -> None:
        out_file = self.tmp_path / "places_place.parquet"
        contract_raw = {
            "id": "VARCHAR", "geometry": "GEOMETRY", "version": "INTEGER",
            "names": "STRUCT(primary VARCHAR)",
            "taxonomy": "STRUCT(primary VARCHAR, hierarchy VARCHAR[], alternates VARCHAR[])",
            "basic_category": "VARCHAR", "operating_status": "VARCHAR",
            "addresses": "STRUCT(freeform VARCHAR, locality VARCHAR, postcode VARCHAR, region VARCHAR)[]",
            "websites": "VARCHAR[]", "emails": "VARCHAR[]", "socials": "VARCHAR[]",
            "phones": "VARCHAR[]", "confidence": "DOUBLE",
        }
        rows = [{
            "id": "'uuid-1'", "geometry": "ST_GeomFromText('POINT(4.35 50.81)')", "version": "1",
            "names": "{'primary': 'Test Cafe - Proefcafe'}",
            "taxonomy": "{'primary': 'cafe', 'hierarchy': ['food_and_drink', 'cafe'], 'alternates': ['coffee_shop']}",
            "basic_category": "'cafe'", "operating_status": "'open'",
            "addresses": "[{'freeform': 'Chaussée de Waterloo 10', 'locality': 'Uccle', 'postcode': '1180', 'region': 'BRU'}]",
            "websites": "['https://cafe.be']::VARCHAR[]", "emails": "[]::VARCHAR[]",
            "socials": "[]::VARCHAR[]", "phones": "[]::VARCHAR[]", "confidence": "0.95",
        }]
        raw_file = self.given_parquet("mock_raw", contract_raw, rows, filename="raw_test.parquet")

        dim_pairs = ParquetContractValidator.get_semantic_dim_pairs()
        assert dim_pairs.get("places_place") == ("misc.basic_category", "misc.category")
        assert dim_pairs.get("buildings_building") == ("misc.subtype", "misc.class")

        ssot = ParquetContractValidator._load_yaml()
        places_contract: Dict[str, Any] = next(
            c for c in ssot["contracts"] if c.get("theme") == "places" and c.get("type") == "place"
        )
        proc = SemanticMappingProcessor(self.db, config=self.config)
        cfg_rows = proc.get_schemas_cfg()
        assert cfg_rows["transit_route"]["hygiene_rule_enum"] == "GTFS_STANDARD_GAUGE_RAIL_REPLACE"
        proc.process_raw_download(raw_file, out_file, places_contract, schema_cfg=cfg_rows["places_place"])

        res = self.db.execute(
            f"SELECT theme, type, misc.name_fr, misc.name_nl, misc.name_de, misc.name_lb, misc.name_local, "
            f"misc.category, misc.basic_category, misc.operating_status, misc.locality, misc.postcode, misc.region "
            f"FROM read_parquet('{out_file.as_posix()}')"
        ).fetchone()
        assert res == (
            "places", "place", "Test Cafe", "Proefcafe", None, None, "Test Cafe - Proefcafe",
            "cafe", "cafe", "open", "Uccle", "1180", "BRU",
        )

        # Multilingual names.common MAP (fr, nl, de, lb) -> name_de, name_lb, name_local + FR/NL parity
        ml_raw = self.given_parquet(
            "mock_raw_ml",
            {**contract_raw, "names": "STRUCT(primary VARCHAR, common MAP(VARCHAR, VARCHAR))"},
            [{
                **rows[0],
                "id": "'uuid-ml'",
                "names": "{'primary': 'Gare de Luxembourg', 'common': MAP(['fr', 'nl', 'de', 'lb'], ['Gare de Luxembourg', 'Station Luxemburg', 'Bahnhof Luxemburg', 'Gare Lëtzebuerg'])}",
            }],
            filename="raw_test_ml.parquet",
        )
        out_ml_file = self.tmp_path / "places_place_ml.parquet"
        proc.process_raw_download(ml_raw, out_ml_file, places_contract, schema_cfg=cfg_rows["places_place"])
        res_ml = self.db.execute(
            f"SELECT misc.name_fr, misc.name_nl, misc.name_de, misc.name_lb, misc.name_local "
            f"FROM read_parquet('{out_ml_file.as_posix()}')"
        ).fetchone()
        assert res_ml == ("Gare de Luxembourg", "Station Luxemburg", "Bahnhof Luxemburg", "Gare Lëtzebuerg", "Gare de Luxembourg")

        ov_dir = self.tmp_path / "data/in/overture/2026-10-21.0/test_toi"
        ov_dir.mkdir(parents=True, exist_ok=True)
        self.config["global.overture_base_dir"] = (self.tmp_path / "data/in/overture").as_posix()
        self.config["ingest_overture_transit.overture_release"] = "2026-10-21.0"
        self.config["ingest_overture_transit.overture_source_dataset"] = "test_toi"

        seg_raw_contract = {
            "id": "VARCHAR", "geometry": "GEOMETRY", "version": "INTEGER",
            "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR", "service": "VARCHAR",
        }
        seg_pq = ov_dir / "raw_transportation_segment_test_toi.parquet"
        self.given_table(
            "mock_raw_seg_rail", seg_raw_contract,
            [
                {"id": "'rail_line_26'", "geometry": "ST_GeomFromText('LINESTRING(4.35 50.80, 4.36 50.81)')", "version": "1", "names": "{'primary': 'Ligne 26 SNCB'}", "subtype": "'rail'", "class": "'standard_gauge'", "service": "NULL"},
                {"id": "'rail_out_toi'", "geometry": "ST_GeomFromText('LINESTRING(3.80 50.40, 3.85 50.41)')", "version": "1", "names": "{'primary': 'Hors TOI'}", "subtype": "'rail'", "class": "'standard_gauge'", "service": "NULL"},
                {"id": "'tram_track_51'", "geometry": "ST_GeomFromText('LINESTRING(4.34 50.81, 4.35 50.81)')", "version": "1", "names": "{'primary': 'Voie Tram'}", "subtype": "'rail'", "class": "'tram'", "service": "NULL"},
                {"id": "'rail_yard_1'", "geometry": "ST_GeomFromText('LINESTRING(4.35 50.80, 4.355 50.805)')", "version": "1", "names": "{'primary': 'Voie de garage'}", "subtype": "'rail'", "class": "'standard_gauge'", "service": "'yard'"},
            ],
        )
        self.db.execute(f"COPY mock_raw_seg_rail TO '{seg_pq.as_posix()}' (FORMAT PARQUET)")

        tr_base_dir = self.tmp_path / "data/baselines/transit"
        tr_base_dir.mkdir(parents=True, exist_ok=True)
        tr_raw_pq = tr_base_dir / "transit_route_baseline.parquet"
        tr_contract: Dict[str, Any] = next(
            c for c in ssot["contracts"] if c.get("theme") == "transit" and c.get("type") == "route"
        )
        self.given_table(
            "mock_tr_base",
            ParquetContractValidator.get_transit_route_baseline_contract(),
            [
                {"id": "'STIB_51'", "geometry": "ST_GeomFromText('LINESTRING(4.34 50.81, 4.35 50.81)')", "theme": "'transit'", "type": "'route'", "version": "1", "misc": "{'operator': 'STIB', 'route_short_name': '51', 'route_long_name': 'Stade - Van Haelen', 'route_type': '0'}"},
                {"id": "'TEC_OUT_TOI'", "geometry": "ST_GeomFromText('LINESTRING(3.80 50.40, 3.85 50.41)')", "theme": "'transit'", "type": "'route'", "version": "1", "misc": "{'operator': 'TEC', 'route_short_name': '1', 'route_long_name': 'Mons', 'route_type': '3'}"},
                {"id": "'SNCB_chord_1'", "geometry": "ST_GeomFromText('LINESTRING(4.30 50.75, 4.40 50.85)')", "theme": "'transit'", "type": "'route'", "version": "1", "misc": "{'operator': 'SNCB', 'route_short_name': 'IC', 'route_long_name': 'Chord Line', 'route_type': '2'}"},
            ],
        )
        self.db.execute(f"COPY mock_tr_base TO '{tr_raw_pq.as_posix()}' (FORMAT PARQUET)")

        out_tr_file = self.tmp_path / "transit_route.parquet"
        assert proc.process_raw_download(tr_raw_pq, out_tr_file, tr_contract, schema_cfg=cfg_rows["transit_route"]) == 2
        rail_rows = self.db.execute(
            f"SELECT id, h3_cell > 0, has_name, misc.operator, misc.route_type FROM read_parquet('{out_tr_file.as_posix()}') WHERE misc.route_type = 'route_rail'"
        ).fetchall()
        assert rail_rows == [("SNCB_rail_line_26", True, True, "SNCB", "route_rail")]

        summary_pq, rep_txt = proc.generate_ingest_audit_report(
            self.tmp_path, [out_file, out_tr_file], cfg_rows
        )
        assert summary_pq.exists() and rep_txt.exists()
        txt_body = rep_txt.read_text(encoding="utf-8")
        assert "PROBE_SNCB_RAIL_HYGIENE" in txt_body and "chords=0, overture_rail_segs=1" in txt_body
        assert "PROBE_BILINGUAL_SPLIT" in txt_body
