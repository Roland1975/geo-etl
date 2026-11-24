# tests/reg/valhalla/test_REG_VAL_10_valhalla_gtfs_invariants.py

from pathlib import Path
import yaml

from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest


class TestRegVal10ValhallaGtfsInvariants(BaseGeoETLTest):
    """[REG-VAL-10] & [REG-VAL-06] Static guardrails for Valhalla 3.5.1 isolated UID 1000:1000 build, workarounds & SSOT specs."""

    def test_REG_VAL_10_valhalla_build_order_workarounds_and_ssot_specs(self) -> None:
        graph_logic = Path("core/logic_infra_build_valhalla_graph.py").read_text(encoding="utf-8")
        graph_mixin = Path(
            "core/mixins/infra_build_valhalla_graph/mixin_infra_valhalla_docker.py"
        ).read_text(encoding="utf-8")
        graph_ini = Path("config/ini/infra_build_valhalla_graph.ini").read_text(encoding="utf-8")

        pos_cfg = graph_logic.find("20.1_config_support")
        pos_tr = graph_logic.find("20.2_ingest_convert_transit")
        pos_tl = graph_logic.find("20.3_build_tiles")
        pos_ex = graph_logic.find("20.4_build_tar")
        assert 0 < pos_cfg < pos_tr < pos_tl < pos_ex, (
            "Canonical Valhalla build order must run config+support -> transit -> tiles -> build_tar"
        )
        assert "/tmp/vbt" in graph_logic and "-4789" in graph_logic, (
            "infra_build_valhalla_graph must retain the TransitBuilder::Build SIGSEGV (-4789 /tmp/vbt) workaround"
        )
        assert "0x4004" in graph_logic and "if any(" not in graph_logic, (
            "infra_build_valhalla_graph must clear kBicycleAccess (0x4004) on ALL Level-3 transit/connection edges without any() short-circuiting"
        )
        assert "valhalla_build_extract" in graph_logic, (
            "infra_build_valhalla_graph must build valhalla_tiles.tar via valhalla_build_extract"
        )
        assert '"--user", uid_gid' in graph_mixin and '1000:1000' in graph_ini

        mk_devex = Path("makefiles/01_pipeline_devex.mk").read_text(encoding="utf-8")
        mk_val = Path("makefiles/02_datalake_valhalla.mk").read_text(encoding="utf-8")
        for target in ("infra:", "infra-activate:"):
            assert target in mk_devex, f"Missing target {target} in makefiles/01_pipeline_devex.mk"
        for target in ("infra-status:", "infra-check:", "prep-transit:", "build-valhalla:", "check-valhalla:", "start-valhalla:"):
            assert target in mk_val, f"Missing target {target} in makefiles/02_datalake_valhalla.mk"
        assert "tools/build_transit_baseline.py --infra-check" in mk_val
        assert "tools/build_transit_baseline.py --infra-status" in mk_val
        for forbidden in ("clean-valhalla", "59999", "condaforge/miniforge3", "build-extract"):
            assert forbidden not in mk_val, f"Obsolete root/duplicated token '{forbidden}' must be removed from 02_datalake_valhalla.mk"

        doc_ver = get_latest_doc_version()
        spec_10_path = Path(f"docs/{doc_ver}/yaml/specs/reg/REG_VAL_10.yaml")
        spec_06_path = Path(f"docs/{doc_ver}/yaml/specs/reg/REG_VAL_06.yaml")
        for sp_path, expected_id in ((spec_10_path, "REG-VAL-10"), (spec_06_path, "REG-VAL-06")):
            assert sp_path.is_file(), f"Missing SSOT spec file: {sp_path}"
            raw_lines = sp_path.read_text(encoding="utf-8").splitlines()
            assert len(raw_lines) <= 45, f"SSOT spec {sp_path} exceeds 45L ({len(raw_lines)}L)"
            parsed = yaml.safe_load("\n".join(raw_lines))
            spec_entry = parsed["specifications"][0]
            assert spec_entry["id"] == expected_id
            assert set(spec_entry.keys()) == {"id", "perimeters", "title", "description", "implementation", "test_binding"}

        desc_10 = yaml.safe_load(spec_10_path.read_text(encoding="utf-8"))["specifications"][0]["description"]
        for token in (
            "config+support -> transit -> tiles -> valhalla_build_extract",
            "SIGSEGV",
            "-4789",
            "0x4004",
            "max_matrix_location_pairs = 0",
            "max_contours = 4",
        ):
            assert token in desc_10, f"REG_VAL_10.yaml description missing invariant token: {token}"

        desc_06 = yaml.safe_load(spec_06_path.read_text(encoding="utf-8"))["specifications"][0]["description"]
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
