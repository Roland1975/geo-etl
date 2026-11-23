# tests/reg/valhalla/test_REG_VAL_10_valhalla_gtfs_invariants.py

from pathlib import Path
import yaml

from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest


class TestRegVal10ValhallaGtfsInvariants(BaseGeoETLTest):
    """[REG-VAL-10] & [REG-VAL-06] Static guardrails for Valhalla 3.5.1 GTFS Level-3 compilation order, binary workarounds and SSOT specs."""

    def test_REG_VAL_10_valhalla_build_order_workarounds_and_ssot_specs(self) -> None:
        mk_path = Path("makefiles/02_datalake_valhalla.mk")
        assert mk_path.is_file(), "Missing makefiles/02_datalake_valhalla.mk"
        mk_text = mk_path.read_text(encoding="utf-8")

        assert (
            "build-valhalla: build-support build-transit build-tiles build-extract-transit"
            in mk_text
        ), "Canonical Valhalla build order must link GTFS transit before road tiles"
        assert "/tmp/vbt" in mk_text and "-4789" in mk_text, (
            "build-tiles must retain the TransitBuilder::Build SIGSEGV (-4789 /tmp/vbt) workaround"
        )
        assert "0x4004" in mk_text, (
            "build-tiles must clear kBicycleAccess (0x4004) on Level-3 transit/connection edges"
        )
        assert "tools/build_transit_baseline.py --check-valhalla" in mk_text, (
            "check-valhalla target must invoke tools/build_transit_baseline.py --check-valhalla"
        )

        doc_ver = get_latest_doc_version()
        spec_10_path = Path(f"docs/{doc_ver}/yaml/specs/reg/REG_VAL_10.yaml")
        spec_06_path = Path(f"docs/{doc_ver}/yaml/specs/reg/REG_VAL_06.yaml")
        for sp_path, expected_id in (
            (spec_10_path, "REG-VAL-10"),
            (spec_06_path, "REG-VAL-06"),
        ):
            assert sp_path.is_file(), f"Missing SSOT spec file: {sp_path}"
            raw_lines = sp_path.read_text(encoding="utf-8").splitlines()
            assert len(raw_lines) <= 45, (
                f"SSOT spec {sp_path} exceeds 45-line fractal ceiling ({len(raw_lines)}L)"
            )
            parsed = yaml.safe_load("\n".join(raw_lines))
            assert isinstance(parsed, dict) and "specifications" in parsed
            spec_entry = parsed["specifications"][0]
            assert spec_entry["id"] == expected_id
            assert set(spec_entry.keys()) == {
                "id",
                "perimeters",
                "title",
                "description",
                "implementation",
                "test_binding",
            }

        desc_10 = yaml.safe_load(spec_10_path.read_text(encoding="utf-8"))["specifications"][0][
            "description"
        ]
        for token in (
            "build-support -> build-transit -> build-tiles -> build-extract-transit",
            "SIGSEGV",
            "-4789",
            "0x4004",
            "max_matrix_location_pairs = 0",
            "max_contours = 4",
        ):
            assert token in desc_10, f"REG_VAL_10.yaml description missing invariant token: {token}"

        desc_06 = yaml.safe_load(spec_06_path.read_text(encoding="utf-8"))["specifications"][0][
            "description"
        ]
        for token in ("--check-valhalla", "/transit_available", "istransit=True", "[REG-VAL-10]"):
            assert token in desc_06, f"REG_VAL_06.yaml description missing invariant token: {token}"

        banned_literals = (
            ("tools/mixins/build_transit_baseline/mixin_gtfs_pruner.py", ("bel_wkt", "20250101", "20301231")),
            ("tools/mixins/build_transit_baseline/mixin_gtfs_exporter.py", ("50.8456", "50.8126")),
            ("core/utils/execution/exec_batch_runner.py", ("(171, 442)",)),
            ("core/utils/execution/exec_valhalla_cache.py", ("_SAMPLE_BYTES = 65536", '"om_c1_v1"')),
            ("core/sql/probe_regional_macro_routes/02_finalize_macro_edges.sql", ("/ 1.33", "/ 6.5", "/ 4.8")),
        )
        for rel_p, tokens in banned_literals:
            txt = Path(rel_p).read_text(encoding="utf-8")
            for tok in tokens:
                assert tok not in txt, f"[REG-VAL-10] Extracted constant '{tok}' must not remain hardcoded in {rel_p}"
