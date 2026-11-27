# tests/tool/devex_cli/test_DEVEX_01_parse_aliases.py

import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.toggle_aliases import parse_aliases


class TestDevex01ParseAliases(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-01], [GLOBAL-ARC-35] & [GLOBAL-CFG-2] Validates combinatory string parsing for DAG stage activation."""

    def test_DEVEX_01_parse_aliases_dag(self) -> None:
        execution_order = [
            {"idx": 0, "id": "ingest_overture_transit"},
            {"idx": 10, "id": "build_entity_store"},
            {"idx": 11, "id": "build_entity_clipped_store"},
            {"idx": 12, "id": "filter_entity_store"},
            {"idx": 18, "id": "build_road_magnets_res12"},
            {"idx": 35, "id": "compute_tt_matrix_res12"},
        ]

        assert parse_aliases("10", execution_order) == {"build_entity_store"}
        assert parse_aliases("0-12", execution_order) == {
            "ingest_overture_transit",
            "build_entity_store",
            "build_entity_clipped_store",
            "filter_entity_store",
        }
        assert parse_aliases("10,compute_tt_matrix_res12", execution_order) == {
            "build_entity_store",
            "compute_tt_matrix_res12",
        }
        assert parse_aliases("99", execution_order) == set()

        with pytest.raises(KeyError, match=r"idx"):
            parse_aliases("10", [{"malformed_entry": 10}])
