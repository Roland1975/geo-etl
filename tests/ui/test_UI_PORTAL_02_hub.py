# tests/ui/test_UI_PORTAL_02_hub.py
# VERSION ID: 14

from core.logic_40_qa_hub import QAHubExtractor
from tests.base_test import BaseGeoETLTest
from tests.utils_mock import QAHubMockFactory


class TestUiPortal02Hub(BaseGeoETLTest):
    """
    [UI-PORTAL-02] QA Hub & Spoke MVC Extractor.
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Uses QAHubMockFactory and BaseGeoETLTest.
    """

    def test_UI_PORTAL_02_hub_extraction_bilevel_and_siblings(self) -> None:
        """
        [UI-PORTAL-02], [GLOBAL-ARC-45] & [GLOBAL-ARC-47] Validates that DuckDB extracts and formats
        the GeoJSON and Semantic Data using the decoupled 25/26/27 contracts and Flat H3 Schema without UNNEST.
        [REG-FLT-SEM-01] & [REG-FLT-DEDUP-01] Validates bi-level hydration (basic_category / category,
        subtype / class) and siblings_ids reconciliation for transit stops and POIs.
        """
        role_dirs = QAHubMockFactory.build_qa_hub_environment(self.db, self.tmp_path, toi_name="test")

        extractor = QAHubExtractor(self.db)
        context = extractor.extract_hub_context(
            self.tmp_path,
            role_dirs,
            "test",
            costing="pedestrian",
            contour=15,
            limit=1
        )

        assert "error" not in context, f"QA Hub Extractor failed: {context.get('error')}"
        assert len(context["origins"]) == 1, "Failed to extract origin data."

        origin_data = context["origins"][0]
        assert origin_data["origin_h3_str"] == hex(origin_data["origin_h3"])[2:], (
            "H3 BIGINT to hexadecimal string conversion failed."
        )
        assert origin_data["metrics"]["places_count"] == 1
        assert origin_data["metrics"]["transit_count"] == 2
        assert origin_data["metrics"]["buildings_count"] == 1
        assert len(origin_data["geojson"]["features"]) == 3, (
            "Triple Geometry (Valhalla, Hull, Cells) should have 3 features."
        )

        # Verify Bi-level POI hydration
        assert len(origin_data["pois"]) == 1, "POI Semantic Extraction failed."
        assert origin_data["pois"][0]["name"] == "Test Trattoria", "Flat misc.name parsing of POI failed."
        assert origin_data["pois"][0]["category"] == "restaurant / italian_restaurant", (
            "Bi-level POI category formatting failed."
        )

        # Verify Transit siblings_ids reconciliation
        assert len(origin_data["stops"]) == 1, "Master transit station extraction failed."
        assert origin_data["stops"][0]["name"] == "Churchill"
        assert origin_data["stops"][0]["category"] == "STIB"
        assert origin_data["stops"][0]["represented_count"] == 2, (
            "[REG-FLT-DEDUP-01] Transit station failed to reconcile sibling stop_hub_2 into represented_count == 2."
        )

        # Verify Bi-level Building hydration
        assert len(origin_data["buildings"]) == 1, "Building extraction failed."
        assert origin_data["buildings"][0]["category"] == "residential / house", (
            "Bi-level building subtype / class formatting failed."
        )

        # [GLOBAL-ARC-14] Verify graceful degradation when Alias 27 (isochrone_smoothing) is disabled/absent
        smooth_pq = role_dirs["isochrone_smoothing"] / "isochrones_pedestrian_15m_test.parquet"
        if smooth_pq.exists():
            smooth_pq.unlink()
        role_dirs_no_smooth = {k: v for k, v in role_dirs.items() if k != "isochrone_smoothing"}

        context_degraded = extractor.extract_hub_context(
            self.tmp_path,
            role_dirs_no_smooth,
            "test",
            costing="pedestrian",
            contour=15,
            limit=1
        )
        assert "error" not in context_degraded
        assert len(context_degraded["origins"][0]["geojson"]["features"]) == 2, (
            "[GLOBAL-ARC-14] When Alias 27 is disabled, QA Hub must gracefully degrade to Dual Geometry (Valhalla + Cells)."
        )