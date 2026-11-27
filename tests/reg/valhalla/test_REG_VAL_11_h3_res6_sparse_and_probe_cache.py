# tests/reg/valhalla/test_REG_VAL_11_h3_res6_sparse_and_probe_cache.py

import time
from typing import Dict, List, Tuple
import h3

from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_matrix import _h3_int_to_parent
from core.utils.execution.exec_valhalla_cache_sql import (
    bind_cached_edges_view,
    split_edge_cache_delta,
    upsert_edge_cache_atomic,
)
from core.utils.execution.exec_valhalla_probe_cache import (
    split_probe_cache_delta,
    upsert_probe_cache_atomic,
)
from core.utils.utils_execution import format_h3_res6_partition_filename, list_h3_res6_partitions, resolve_valhalla_cache_dir_names
from tests.base_test import BaseValhallaTest


class TestRegVal11H3Res6SparseAndProbeCache(BaseValhallaTest):
    """[REG-VAL-11] Validates H3 Res 6 partitioned pushdown, selective atomic upsert (mtime intact), negative caching & legacy monolith fallback."""

    def test_REG_VAL_11_h3_res6_sparse_and_probe_cache(self) -> None:
        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        raw_r11 = [
            lat_fn(50.8120, 4.3550, 11),
            lat_fn(50.8140, 4.3580, 11),
            lat_fn(50.8160, 4.3610, 11),
            lat_fn(51.2190, 4.4020, 11),
            lat_fn(51.2210, 4.4050, 11),
            lat_fn(51.2230, 4.4080, 11),
            lat_fn(50.4670, 4.8720, 11),
        ]
        oa11, ta11_ok, ta11_neg, ob11, tb11_1, tb11_2, oc11 = [
            c if isinstance(c, int) else int(str(c), 16) for c in raw_r11
        ]
        oa9, ob9 = _h3_int_to_parent(oa11, 9), _h3_int_to_parent(ob11, 9)
        oa8, ob8 = _h3_int_to_parent(oa11, 8), _h3_int_to_parent(ob11, 8)
        tile_a = f"{_h3_int_to_parent(oa11, 6):x}"
        tile_b = f"{_h3_int_to_parent(ob11, 6):x}"
        tile_c = f"{_h3_int_to_parent(oc11, 6):x}"
        assert len({tile_a, tile_b, tile_c}) == 3

        g_dir_name, p_dir_name = resolve_valhalla_cache_dir_names("benelux_fr_de__osm", "deadbeef01234567", "weekday_peak_0800", "cafebabe89abcdef")
        cache_root = self.tmp_path / "valhalla_cache" / g_dir_name
        edges_dir = cache_root / "edges_res11_cache"
        macro_dir = cache_root / "macro_edges_res9_cache"
        probes_dir = cache_root / "profiles" / p_dir_name / "transit_probes_res9_cache"

        edge_c = ParquetContractValidator.get_valhalla_edges_res11_cache_contract()
        macro_c = ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract()
        probe_c = ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract()

        # 1) Initial atomic upsert across 2 H3 Res 6 tiles (including -1 negative cache entries)
        self.given_table(
            "t_edge_init",
            edge_c,
            [
                {"origin_res11": f"{oa11}::BIGINT", "target_res11": f"{ta11_ok}::BIGINT", "mode": "'auto'", "travel_time_sec": "120::SMALLINT", "network_dist_m": "850::INTEGER"},
                {"origin_res11": f"{oa11}::BIGINT", "target_res11": f"{ta11_neg}::BIGINT", "mode": "'auto'", "travel_time_sec": "-1::SMALLINT", "network_dist_m": "-1::INTEGER"},
                {"origin_res11": f"{ob11}::BIGINT", "target_res11": f"{tb11_1}::BIGINT", "mode": "'auto'", "travel_time_sec": "150::SMALLINT", "network_dist_m": "1100::INTEGER"},
            ],
        )
        assert upsert_edge_cache_atomic(self.db, edges_dir, "t_edge_init", "origin_res11", 1000, edge_c, 32000) == 3

        self.given_table(
            "t_macro_init",
            macro_c,
            [
                {"parent_res9": f"{oa9}::BIGINT", "target_res11": f"{ta11_ok}::BIGINT", "mode": "'auto'", "travel_time_sec": "240::SMALLINT", "network_dist_m": "2100::INTEGER"},
                {"parent_res9": f"{ob9}::BIGINT", "target_res11": f"{tb11_1}::BIGINT", "mode": "'auto'", "travel_time_sec": "310::SMALLINT", "network_dist_m": "2900::INTEGER"},
            ],
        )
        assert upsert_edge_cache_atomic(self.db, macro_dir, "t_macro_init", "parent_res9", 1000, macro_c, 32000) == 2

        probe_init_rows: List[Tuple[int, int, int, int, float, int]] = [
            (oa9, ta11_ok, 480, 240, 2.0, 2100),
            (oa9, ta11_neg, -1, -1, 0.0, -1),
            (ob9, tb11_1, 600, 300, 2.0, 3100),
        ]
        assert upsert_probe_cache_atomic(self.db, probes_dir, probe_init_rows, 1000, probe_c, 32000) == 3

        e_parts, m_parts, p_parts = list_h3_res6_partitions(edges_dir), list_h3_res6_partitions(macro_dir), list_h3_res6_partitions(probes_dir)
        ea_p, eb_p = e_parts[tile_a], e_parts[tile_b]
        ma_p, mb_p = m_parts[tile_a], m_parts[tile_b]
        pa_p, pb_p = p_parts[tile_a], p_parts[tile_b]
        assert all(p.is_file() for p in (ea_p, eb_p, ma_p, mb_p, pa_p, pb_p))
        assert (cache_root / ".cache_write.lock").is_file()

        mtime_ea, mtime_ma, mtime_pa = ea_p.stat().st_mtime_ns, ma_p.stat().st_mtime_ns, pa_p.stat().st_mtime_ns
        time.sleep(0.02)

        # 2) Selective delta upsert touching ONLY tile_b -> tile_a mtime strictly intact
        self.given_table(
            "t_edge_delta_b",
            edge_c,
            [{"origin_res11": f"{ob11}::BIGINT", "target_res11": f"{tb11_2}::BIGINT", "mode": "'auto'", "travel_time_sec": "190::SMALLINT", "network_dist_m": "1450::INTEGER"}],
        )
        assert upsert_edge_cache_atomic(self.db, edges_dir, "t_edge_delta_b", "origin_res11", 1000, edge_c, 32000) == 4
        assert ea_p.stat().st_mtime_ns == mtime_ea
        assert ParquetContractValidator.validate_file(self.db, eb_p, edge_c, require_misc=False, rule_tag="[REG-VAL-11]")

        self.given_table(
            "t_macro_delta_b",
            macro_c,
            [{"parent_res9": f"{ob9}::BIGINT", "target_res11": f"{tb11_2}::BIGINT", "mode": "'auto'", "travel_time_sec": "350::SMALLINT", "network_dist_m": "3400::INTEGER"}],
        )
        assert upsert_edge_cache_atomic(self.db, macro_dir, "t_macro_delta_b", "parent_res9", 1000, macro_c, 32000) == 3
        assert ma_p.stat().st_mtime_ns == mtime_ma
        assert ParquetContractValidator.validate_file(self.db, mb_p, macro_c, require_misc=False, rule_tag="[REG-VAL-11]")

        assert upsert_probe_cache_atomic(self.db, probes_dir, [(ob9, tb11_2, 720, 360, 2.0, 3800)], 1000, probe_c, 32000) == 4
        assert pa_p.stat().st_mtime_ns == mtime_pa
        assert ParquetContractValidator.validate_file(self.db, pb_p, probe_c, require_misc=False, rule_tag="[REG-VAL-11]")

        # 3) Pushdown read ignoring corrupted untouched tile_c + negative caching (-1 hit, filtered from final view)
        for d, kind, sh in ((edges_dir, "edges_res11", "deadbeef01234567"), (macro_dir, "macro_edges_res9", "deadbeef01234567"), (probes_dir, "transit_probes_res9", "cafebabe89abcdef")):
            (d / format_h3_res6_partition_filename(tile_c, kind, sh)).write_bytes(b"CORRUPTED_UNTOUCHED_PARTITION")

        src_c = {"block_res8": "BIGINT", "origin_res11": "BIGINT", "lon": "DOUBLE", "lat": "DOUBLE"}
        tgt_c = {"block_res8": "BIGINT", "target_res11": "BIGINT", "lon": "DOUBLE", "lat": "DOUBLE", "elig_walk": "BOOLEAN", "elig_bike": "BOOLEAN", "elig_auto": "BOOLEAN"}
        self.given_table("t_srcs_a", src_c, [{"block_res8": f"{oa8}::BIGINT", "origin_res11": f"{oa11}::BIGINT", "lon": "4.355", "lat": "50.812"}])
        self.given_table(
            "t_tgts_a",
            tgt_c,
            [
                {"block_res8": f"{oa8}::BIGINT", "target_res11": f"{ta11_ok}::BIGINT", "lon": "4.358", "lat": "50.814", "elig_walk": "FALSE", "elig_bike": "FALSE", "elig_auto": "TRUE"},
                {"block_res8": f"{oa8}::BIGINT", "target_res11": f"{ta11_neg}::BIGINT", "lon": "4.361", "lat": "50.816", "elig_walk": "FALSE", "elig_bike": "FALSE", "elig_auto": "TRUE"},
            ],
        )
        n_hits, n_delta, delta_items = split_edge_cache_delta(self.db, edges_dir, "origin_res11", "t_srcs_a", "t_tgts_a", True)
        assert n_hits == 2 and n_delta == 0 and delta_items == []

        bind_cached_edges_view(self.db, "v_bound_edges_a", edges_dir, "origin_res11")
        v_cols = [r[0] for r in self.db.execute("DESCRIBE v_bound_edges_a").fetchall()]
        assert v_cols == ["origin_res11", "target_res11", "mode", "travel_time_sec", "network_dist_m"]
        bound_rows = self.db.execute("SELECT origin_res11, target_res11, travel_time_sec FROM v_bound_edges_a").fetchall()
        assert bound_rows == [(oa11, ta11_ok, 120)]

        hub_map_ok: Dict[int, Tuple[int, float, float]] = {oa9: (ta11_ok, 50.814, 4.358)}
        p_hits_ok, p_miss_ok = split_probe_cache_delta(self.db, probes_dir, [(oa9, 4.355, 50.812)], hub_map_ok, 50.8456, 4.3571)
        assert len(p_hits_ok) == 1 and p_hits_ok[0][0] == oa9 and p_miss_ok == []

        hub_map_neg: Dict[int, Tuple[int, float, float]] = {oa9: (ta11_neg, 50.816, 4.361)}
        p_hits_neg, p_miss_neg = split_probe_cache_delta(self.db, probes_dir, [(oa9, 4.355, 50.812)], hub_map_neg, 50.8456, 4.3571)
        assert p_hits_neg == [] and p_miss_neg == []

        # 4) Legacy monolith fallback (pre-OM 83: partitioned dir absent, <dir>.parquet present)
        leg_g_name, leg_p_name = resolve_valhalla_cache_dir_names("benelux_fr_de__osm", "0123456789abcdef", "weekday_peak_0800", "cafebabe89abcdef")
        leg_root = self.tmp_path / "legacy_cache" / leg_g_name
        leg_edges_dir = leg_root / "edges_res11_cache"
        leg_probes_dir = leg_root / "profiles" / leg_p_name / "transit_probes_res9_cache"
        assert upsert_edge_cache_atomic(self.db, leg_edges_dir.with_suffix(".parquet"), "t_edge_init", "origin_res11", 1000, edge_c, 32000) == 3
        assert upsert_probe_cache_atomic(self.db, leg_probes_dir.with_suffix(".parquet"), probe_init_rows, 1000, probe_c, 32000) == 3
        assert not leg_edges_dir.exists() and not leg_probes_dir.exists()

        lh, ld, li = split_edge_cache_delta(self.db, leg_edges_dir, "origin_res11", "t_srcs_a", "t_tgts_a", True)
        assert lh == 2 and ld == 0 and li == []
        bind_cached_edges_view(self.db, "v_bound_legacy", leg_edges_dir, "origin_res11")
        assert self.db.execute("SELECT origin_res11, target_res11, travel_time_sec FROM v_bound_legacy").fetchall() == [(oa11, ta11_ok, 120)]
        lph, lpm = split_probe_cache_delta(self.db, leg_probes_dir, [(oa9, 4.355, 50.812)], hub_map_ok, 50.8456, 4.3571)
        assert len(lph) == 1 and lpm == []
