# tests/reg/valhalla/test_REG_VAL_11_multi_pbf_fingerprint_parity.py

import json
from pathlib import Path
from typing import Any, List
from unittest.mock import patch
import pytest

from config.settings import load_config
from core.logic_infra_build_valhalla_graph import InfraBuildValhallaGraphProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.infra_preflight_guard import verify_infra_preflight
from core.utils.execution.exec_gtfs_profiles import compute_gtfs_bundle_fingerprint
from core.utils.utils_execution import (
    compute_required_h3_res6, compute_valhalla_graph_fingerprint, format_h3_res6_partition_filename, resolve_valhalla_cache_paths,
)
from core.utils.geometry.halo_envelope import compute_halo_bbox
from tests.base_test import BaseValhallaTest


class TestRegVal11MultiPbfFingerprintParity(BaseValhallaTest):
    """[REG-VAL-11] [REG-VAL-10] [GLOBAL-ARC-14] Multi-PBF fingerprint parity, osmium merge idempotence & halo preflight."""

    def test_REG_VAL_11_multi_pbf_fingerprint_parity_osmium_and_halo_preflight(self) -> None:
        # 1) Live Silver mono-PBF determinism & mono-PBF manifest structure
        prod_cfg = load_config(apply_override=False)
        live_gh, _ = compute_gtfs_bundle_fingerprint(prod_cfg)
        live_th, live_man = compute_valhalla_graph_fingerprint(prod_cfg)
        assert len(live_gh) == 16 and live_gh == compute_gtfs_bundle_fingerprint(prod_cfg)[0]
        assert len(live_th) == 16 and live_th == compute_valhalla_graph_fingerprint(prod_cfg)[0]
        assert "osm_pbf" in live_man and "osm_pbfs" not in live_man

        # 2) Country-agnostic gtfs_sources_cfg_sha256: invariant to active_countries & disabled rows, sensitive to enabled=true
        gtfs_csv_full = Path("config/csv/gtfs_sources_cfg.csv").read_text(encoding="utf-8")
        cfg_be = dict(prod_cfg, **{"global.active_countries": ["*", "BE"]})
        h_be, m_be = compute_gtfs_bundle_fingerprint(cfg_be, operators_resolved=[])
        for c_list in (["*", "BE", "LU"], ["*", "LU"]):
            h_alt, m_alt = compute_gtfs_bundle_fingerprint(dict(prod_cfg, **{"global.active_countries": c_list}), operators_resolved=[])
            assert h_alt == h_be and m_alt["gtfs_sources_cfg_sha256"] == m_be["gtfs_sources_cfg_sha256"]
        en_only_csv = self.tmp_path / "gtfs_enabled_only.csv"
        en_only_csv.write_text("".join(ln for ln in gtfs_csv_full.splitlines(keepends=True) if ln.lstrip().startswith("#") or ln.startswith("operator_name,") or ",true," in ln), encoding="utf-8")
        h_en, m_en = compute_gtfs_bundle_fingerprint(dict(cfg_be, **{"global.gtfs_sources_cfg_csv": en_only_csv.as_posix()}), operators_resolved=[])
        assert h_en == h_be and m_en["gtfs_sources_cfg_sha256"] == m_be["gtfs_sources_cfg_sha256"]
        no_lu_csv = self.tmp_path / "gtfs_no_lu.csv"
        no_lu_csv.write_text(gtfs_csv_full.replace("Mobiliteit_LU,LU,Mobiliteit_LU,MOBILITEIT_LU_,true,", "Mobiliteit_LU,LU,Mobiliteit_LU,MOBILITEIT_LU_,false,"), encoding="utf-8")
        h_nolu, m_nolu = compute_gtfs_bundle_fingerprint(dict(cfg_be, **{"global.gtfs_sources_cfg_csv": no_lu_csv.as_posix()}), operators_resolved=[])
        assert m_nolu["gtfs_sources_cfg_sha256"] != m_be["gtfs_sources_cfg_sha256"] and h_nolu != h_be

        # 3) Multi-PBF deterministic fingerprint: sorted by merge_order, no path/mtime, mutation-sensitive, Fail-Fast
        osm_dir = self.tmp_path / "osm_in" / "20261002"
        osm_dir.mkdir(parents=True)
        pbf_be = osm_dir / "belgium.osm.pbf"
        pbf_lu = osm_dir / "luxembourg.osm.pbf"
        pbf_be.write_bytes(b"BE_PBF_PAYLOAD_V1" * 16)
        pbf_lu.write_bytes(b"LU_PBF_PAYLOAD_V1" * 16)
        osm_csv = self.tmp_path / "osm_sources_cfg.csv"
        osm_hdr = "osm_source_id,osm_bundle_id,country_iso2,pbf_filename,geofabrik_region,merge_order,enabled,contract_ref,code_entrypoint\n"
        osm_csv.write_text(
            osm_hdr
            + "OSM_BE_NATIONAL_BE,be_national,BE,belgium.osm.pbf,europe/belgium,1,true,NONE,core/logic_infra_build_valhalla_graph.py\n"
            + "OSM_BE_LU_LU,be_lu_crossborder,LU,luxembourg.osm.pbf,europe/luxembourg,2,true,NONE,core/logic_infra_build_valhalla_graph.py\n"
            + "OSM_BE_LU_BE,be_lu_crossborder,BE,belgium.osm.pbf,europe/belgium,1,true,NONE,core/logic_infra_build_valhalla_graph.py\n",
            encoding="utf-8",
        )
        cfg_multi = dict(
            self.config,
            **{
                "global.osm_sources_cfg_csv": osm_csv.as_posix(),
                "global.active_osm_bundle": "be_lu_crossborder",
                "global.valhalla_osm_pbf_path": pbf_be.as_posix(),
                "global.gtfs_root_dir": (self.tmp_path / "no_gtfs").as_posix(),
            },
        )
        th1, man1 = compute_valhalla_graph_fingerprint(cfg_multi)
        th2, _ = compute_valhalla_graph_fingerprint(cfg_multi)
        assert th1 == th2
        assert "osm_pbfs" in man1 and "osm_pbf" not in man1
        assert [e["osm_source_id"] for e in man1["osm_pbfs"]] == ["OSM_BE_LU_BE", "OSM_BE_LU_LU"]
        assert all("path" not in e and "mtime" not in e for e in man1["osm_pbfs"])

        pbf_lu.write_bytes(b"LU_PBF_PAYLOAD_V2" * 16)
        th_mut, _ = compute_valhalla_graph_fingerprint(cfg_multi)
        assert th_mut != th1

        osm_csv_swapped = self.tmp_path / "osm_sources_swapped.csv"
        osm_csv_swapped.write_text(
            osm_hdr
            + "OSM_BE_LU_LU,be_lu_crossborder,LU,luxembourg.osm.pbf,europe/luxembourg,1,true,NONE,core/logic_infra_build_valhalla_graph.py\n"
            + "OSM_BE_LU_BE,be_lu_crossborder,BE,belgium.osm.pbf,europe/belgium,2,true,NONE,core/logic_infra_build_valhalla_graph.py\n",
            encoding="utf-8",
        )
        th_ord, _ = compute_valhalla_graph_fingerprint(dict(cfg_multi, **{"global.osm_sources_cfg_csv": osm_csv_swapped.as_posix()}))
        assert th_ord != th_mut

        with pytest.raises(ValueError, match="REG-VAL-11"):
            compute_valhalla_graph_fingerprint(dict(cfg_multi, **{"global.active_osm_bundle": "ghost_bundle"}))

        # 4) InfraBuildValhallaGraphProcessor: 0 osmium in mono-PBF, idempotent osmium merge + sidecar in multi-PBF
        tiles_base = self.tmp_path / "infra" / "valhalla_tiles"
        proc_mono = InfraBuildValhallaGraphProcessor(self.db, config=dict(cfg_multi, **{"global.active_osm_bundle": "be_national"}))
        _, mono_man = compute_valhalla_graph_fingerprint(proc_mono.config)
        b_mono, pbfs_mono = proc_mono._resolve_osm_bundle_pbfs(pbf_be)
        with patch("core.logic_infra_build_valhalla_graph.subprocess.run") as m_sub_mono:
            eff_mono = proc_mono._prepare_input_pbf(b_mono, pbfs_mono, "20261002", tiles_base, mono_man)
            assert eff_mono == pbf_be and not m_sub_mono.called

        proc_multi = InfraBuildValhallaGraphProcessor(self.db, config=cfg_multi)
        b_mul, pbfs_mul = proc_multi._resolve_osm_bundle_pbfs(pbf_be)
        _, mul_man = compute_valhalla_graph_fingerprint(cfg_multi)
        osmium_calls: List[List[str]] = []

        def _fake_osmium_run(cmd: List[str], **_kwargs: Any) -> None:
            osmium_calls.append(cmd)
            if "-o" in cmd:
                Path(cmd[cmd.index("-o") + 1]).write_bytes(b"MERGED_PBF_BYTES")
            else:
                (tiles_base.parent / "osm_merged" / "20261002" / cmd[-1].split("-o /out/")[1].split()[0]).write_bytes(b"DOOD_PBF")

        with patch("core.logic_infra_build_valhalla_graph.shutil.which", return_value="/usr/bin/osmium"), \
             patch("core.logic_infra_build_valhalla_graph.subprocess.run", side_effect=_fake_osmium_run):
            merged_1 = proc_multi._prepare_input_pbf(b_mul, pbfs_mul, "20261002", tiles_base, mul_man)
            assert merged_1 == tiles_base.parent / "osm_merged" / "20261002" / "be_lu_crossborder.osm.pbf"
            assert merged_1.is_file() and Path(f"{merged_1.as_posix()}.sha256").is_file()
            assert len(osmium_calls) == 1 and "merge" in osmium_calls[0] and "--overwrite" in osmium_calls[0]
            # 2nd call -> cache hit, 0 osmium call
            merged_2 = proc_multi._prepare_input_pbf(b_mul, pbfs_mul, "20261002", tiles_base, mul_man)
            assert merged_2 == merged_1 and len(osmium_calls) == 1
            # Mutate source PBF -> recompute manifest -> triggers re-merge
            pbf_lu.write_bytes(b"LU_PBF_PAYLOAD_V3" * 16)
            _, mul_man_v3 = compute_valhalla_graph_fingerprint(cfg_multi)
            merged_3 = proc_multi._prepare_input_pbf(b_mul, pbfs_mul, "20261002", tiles_base, mul_man_v3)
            assert merged_3 == merged_1 and len(osmium_calls) == 2
        merged_1.unlink()
        with patch("core.logic_infra_build_valhalla_graph.shutil.which", side_effect=lambda b: "/usr/bin/docker" if b == "docker" else None), \
             patch("core.logic_infra_build_valhalla_graph.subprocess.run", side_effect=_fake_osmium_run):
            merged_dood = proc_multi._prepare_input_pbf(b_mul, pbfs_mul, "20261002", tiles_base, mul_man_v3)
            assert merged_dood == merged_1 and len(osmium_calls) == 3 and "debian:bookworm-slim" in osmium_calls[-1]
        merged_1.unlink()
        with patch("core.logic_infra_build_valhalla_graph.shutil.which", return_value=None):
            with pytest.raises(FileNotFoundError, match="REG-VAL-10"):
                proc_multi._prepare_input_pbf(b_mul, pbfs_mul, "20261002", tiles_base, mul_man_v3)

        # 5) verify_infra_preflight with halo_buffer_km=15.0 requires halo H3 Res 6 tiles
        infra_root = self.tmp_path / "infra_halo"
        toi_bbox = [5.75, 49.55, 6.22, 49.75]
        core_tiles = set(compute_required_h3_res6(toi_bbox))
        halo_tiles = compute_required_h3_res6(compute_halo_bbox(toi_bbox, 15.0))
        assert len(halo_tiles) > len(core_tiles)

        cfg_halo = dict(
            cfg_multi,
            **{
                "global.active_toi": "arlon_luxembourg",
                "global.active_osm_bundle": "benelux_fr_de__osm",
                "global.osm_sources_cfg_csv": "config/csv/osm_sources_cfg.csv",
                "global.active_gtfs_profile": "benelux_fr_de__gtfs_peak",
                "global.toi_arlon_luxembourg": toi_bbox,
                "global.halo_buffer_km": 15.0,
                "global.infra_manifest_path": (infra_root / "manifests" / "infra_manifest.json").as_posix(),
                "global.valhalla_tiles_base_dir": (infra_root / "valhalla_tiles").as_posix(),
                "global.valhalla_cache_dir": (infra_root / "valhalla_cache").as_posix(),
                "global.gtfs_patched_base_dir": (infra_root / "gtfs_patched").as_posix(),
                "global.transit_baseline_dir": (infra_root / "transit_baseline").as_posix(),
                "route_valhalla_sparse_res11.use_isochrones_prefilter": False,
                "build_wide_feature_table_res12.use_isochrones_res9_mask": True,
            },
        )
        ci_halo = resolve_valhalla_cache_paths(cfg_halo)
        t_hash, b_hash, c_layout = str(ci_halo["tiles_hash"]), str(ci_halo["gtfs_bundle_hash"]), str(ci_halo["cache_layout"])
        t_dir = infra_root / "valhalla_tiles" / t_hash
        t_dir.mkdir(parents=True)
        (t_dir / "valhalla_tiles_manifest.json").write_text(json.dumps({"tiles_hash": t_hash, "graph_hash": t_hash, "gtfs_bundle_hash": b_hash}), encoding="utf-8")
        (infra_root / "valhalla_tiles" / "active").symlink_to(t_dir)
        c_dir, p_dir, iso_dir = ci_halo["cache_dir"], ci_halo["profile_cache_dir"], ci_halo["isochrones_res9_dir"]
        iso_dir.mkdir(parents=True)
        (c_dir / "cache_manifest.json").write_text(json.dumps({"tiles_hash": t_hash, "graph_fingerprint": t_hash, "gtfs_bundle_hash": b_hash}), encoding="utf-8")
        tiles_idx = {h: {"status": "complete", "covered_tois": ["arlon_luxembourg"]} for h in halo_tiles}
        (p_dir / "profile_cache_manifest.json").write_text(
            json.dumps({
                "schema_version": "infra_v3", "cache_layout": c_layout, "profile_id": "benelux_fr_de__gtfs_peak",
                "tiles_hash": t_hash, "gtfs_bundle_hash": b_hash, "transit_reference_date": str(ci_halo["transit_reference_date"]),
                "transit_reference_time": str(ci_halo["transit_reference_time"]), "tables": {"valhalla_isochrones_res9": {"tiles": tiles_idx}},
            }),
            encoding="utf-8",
        )
        (infra_root / "manifests").mkdir(parents=True)
        (infra_root / "manifests" / "infra_manifest.json").write_text(
            json.dumps({
                "schema_version": "infra_v3", "cache_layout": c_layout, "active_gtfs_profile": "benelux_fr_de__gtfs_peak",
                "osm_bundle_id": "benelux_fr_de__osm", "gtfs_bundle_hash": b_hash, "tiles_hash": t_hash, "graph_hash": t_hash, "osm_release": str(cfg_halo["global.osm_release"]).strip('"'),
                "transit_reference_date": str(ci_halo["transit_reference_date"]), "transit_reference_time": str(ci_halo["transit_reference_time"]),
                "active_artifacts": {"valhalla_cache": c_dir.as_posix(), "valhalla_profile_cache": p_dir.as_posix()},
            }),
            encoding="utf-8",
        )
        halo_pq = self.given_parquet("mock_iso_halo", ParquetContractValidator.get_valhalla_isochrones_res9_contract(), [{"origin_h3": 617618153587777535, "origin_res": 9, "target_res9": 617618153587777535, "mode": "'auto'", "min_contour_min": 5}], filename="halo_tile.parquet")
        halo_bytes = halo_pq.read_bytes()
        for h in halo_tiles[:-1]:
            (iso_dir / format_h3_res6_partition_filename(h, "isochrones_res9", b_hash)).write_bytes(halo_bytes)
        with pytest.raises(FileNotFoundError, match="REG-VAL-12"):
            verify_infra_preflight(cfg_halo, ["build_wide_feature_table_res12"])
        (iso_dir / format_h3_res6_partition_filename(halo_tiles[-1], "isochrones_res9", b_hash)).write_bytes(halo_bytes)
        res_ok = verify_infra_preflight(cfg_halo, ["build_wide_feature_table_res12"])
        assert res_ok["isochrones_checked"] is True
