# tests/reg/ingest_and_divisions/test_REG_DL_01_semantic_mapping.py

import csv
from pathlib import Path

from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegDl01SemanticMapping(BaseGeoETLTest):
    """[REG-DL-01], [GLOBAL-ARC-12] & [GLOBAL-DEF-TOI] Validates Bronze Overture contract YAML semantic mappings and schema registry CSV."""

    def test_REG_DL_01_data_driven_semantic_mapping(self) -> None:
        mappings = ParquetContractValidator.get_semantic_filter_mappings()
        assert mappings["places_place"] == "basic_category"
        assert mappings["buildings_building"] == "subtype"
        assert mappings["transportation_segment"] == "class"
        assert mappings["base_land_use"] == "subtype"

        csv_p = Path("config/csv/ingest_overture_transit_cfg.csv")
        rows = list(csv.DictReader([ln for ln in csv_p.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]))
        by_key = {r["schema_key"].strip(): r for r in rows}
        assert len(by_key) == 10
        assert by_key["places_place"]["source_kind"] == "OVERTURE_RAW" and by_key["places_place"]["enabled"] == "true"
        assert by_key["transit_route"]["source_kind"] == "GTFS_BASELINE" and by_key["transit_route"]["enabled"] == "true"
        assert by_key["divisions_division"]["enabled"] == "false"

        ssot = ParquetContractValidator._load_yaml()
        places_contract = next(c for c in ssot["contracts"] if c.get("theme") == "places" and c.get("type") == "place")
        misc_map = places_contract["semantic_mapping"]["misc"]
        for k in ("name_fr", "name_nl", "name_de", "name_lb", "name_local", "basic_category", "category", "brand_wikidata", "operating_status"):
            assert k in misc_map, f"Missing semantic mapping key '{k}' in 04_places_place.yaml"
