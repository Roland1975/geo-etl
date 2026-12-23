# tests/reg/exports/test_REG_EXP_01_canonical_packs_and_spine_qa.py

from pathlib import Path
from unittest.mock import MagicMock
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from core.logic_exp_build_canonical_packs import ExpBuildCanonicalPacksProcessor
from core.utils.config.exports_catalog_loader import FORBIDDEN_INTERNAL_COL_PATTERNS
from executors.exec_exp_build_canonical_packs import ExpBuildCanonicalPacksExecutor
from tests.base_test import BaseGeoETLTest
from tests.reg.exports.mixin_exports import ExportsSuiteMixin


class TestRegExp01CanonicalPacksAndSpineQa(ExportsSuiteMixin, BaseGeoETLTest):
    """[REG-EXP-01] [GLOBAL-ARC-36] [GLOBAL-ARC-43] [GLOBAL-ARC-50] Autonomous SPINE QA, 10 canonical packs, Z-Order chunking, KV_METADATA & E2E executor."""

    def test_REG_EXP_01_canonical_packs_and_spine_qa(self) -> None:
        # 1) Materialize isolated 8-cell parent ISO + Overture v3 fixture & run processor with forced Z-Order chunking
        v3, c12s, src_tbls, runs_base, iso_run_dir, ov_ds, cfg_p = self.build_stage10_canonical_packs_fixture()
        rel_dir, rep_out = self.tmp_path / "release_v1.0", self.tmp_path / "stage10_out"
        proc = ExpBuildCanonicalPacksProcessor(self.db, config=cfg_p)
        proc.conn = (spy_drop := MagicMock(wraps=self.db))
        try:
            res = proc.process_canonical_packs(src_tbls, rel_dir, parent_iso_run_dir=iso_run_dir, reports_out_dir=rep_out, root_dir=Path("."))
        finally:
            proc.conn = self.db
        drop_sqls = [str(c.args[0]) for c in spy_drop.execute.call_args_list if c.args]
        i0, i1 = next(i for i, s in enumerate(drop_sqls) if "tmp_exp_spine_qa" in s), next(i for i, s in enumerate(drop_sqls) if "tmp_exp_poles_src" in s)
        assert any(all(f"DROP TABLE IF EXISTS {t}" in s for t in ("tmp_exp_pop_flags", "tmp_exp_r8_countries", "tmp_exp_tgrid", "tmp_exp_spatial_orphans")) for s in drop_sqls[i0 + 1 : i1])

        # 2) Verify autonomous SPINE QA (all 6 codes + strict xborder disjointness)
        st = res["spine_stats"]
        assert st["spine_cells"] == 8 and st["is_xborder_local"] == 1 and st["is_xborder_rail_hub"] == 1
        assert (st["qa_orphan_dual"], st["qa_orphan_tc"], st["qa_orphan_ped"], st["qa_missing_admin"], st["qa_enclave_barrier"], st["qa_ok"]) == (1, 1, 1, 1, 1, 3)
        assert (rep_out / "reports/audit_exp_canonical_packs.parquet").is_file() and (rep_out / "reports/01_report_exp_canonical_packs.txt").is_file()

        # Verify chunking (8 rows / 2 = 4 chunks strictly ascending & disjoint), DE/LU normalization & FLOAT rounding
        corr_parts = sorted((rel_dir / "data/canonical/pack_spine_res12/territory=benelux_fr_de_corridor").glob("part-*.parquet"))
        assert [p.name for p in corr_parts] == [f"part-{i:05d}.parquet" for i in range(4)]
        prev_max, corr_by_h3 = -1, {}
        for cp in corr_parts:
            tbl = pq.read_table(cp)
            assert pa.types.is_float32(tbl.schema.field("data_confidence_score").type)
            vals = tbl["h3_res12"].to_pylist()
            assert vals == sorted(vals) and min(vals) > prev_max
            prev_max = max(vals)
            for r in tbl.to_pylist(): corr_by_h3[r["h3_res12"]] = r
        assert corr_by_h3[c12s[3]]["municipality_name"] == "Steinfort" and corr_by_h3[c12s[4]]["municipality_name"] == "Düren" and corr_by_h3[c12s[7]]["municipality_name"] == "Trier"
        assert abs(corr_by_h3[c12s[0]]["data_confidence_score"] - 0.9123) < 1e-6 and "Stengefort" not in {r["municipality_name"] for r in corr_by_h3.values()} and "Mitte-Gartenfeld" not in {r["municipality_name"] for r in corr_by_h3.values()}

        be_rows = pq.read_table(rel_dir / "data/canonical/pack_spine_res12/territory=be_national/part-00000.parquet").to_pylist()
        assert all(r["country_iso2"] == "BE" and r["qa_status_code"] != "QA_MISSING_ADMIN" for r in be_rows)
        assert pq.read_metadata(rel_dir / "data/canonical/pack_spine_res12/territory=sample_brussels_uccle/part-00000.parquet").num_rows >= 2 and pq.read_metadata(rel_dir / "data/canonical/pack_spine_res12/territory=sample_arlon_lux_border/part-00000.parquet").num_rows == 2 and pq.read_metadata(rel_dir / "data/canonical/pack_spine_res12/territory=euregio_meuse_rhin/part-00000.parquet").num_rows == 1

        # Verify denormalized admin cols (0..3), exact col counts, CDLA_2_0 license & parity vs pack_spine_res12 on all 8 packs 02..05
        admin_cols = ["h3_res12", "country_iso2", "municipality_name", "street_name"]
        spine_be_admin = [(r["h3_res12"], r["country_iso2"], r["municipality_name"], r["street_name"]) for r in be_rows]
        exp_denorm = {"pack_local_res12": 43, "pack_magnets_res12_bool": 11, "pack_magnets_res12_pro": 26, "pack_magnets_res12_ent": 31, "pack_poles_hierarchy_res12": 38, "pack_gtfs_tt_res12_bool": 7, "pack_gtfs_tt_res12_mob": 36, "pack_gtfs_tt_res12_full": 61}
        for pid, exp_cnt in exp_denorm.items():
            ctr_keys = list(v3.get_contract(pid).keys())
            assert ctr_keys[:4] == admin_cols and len(ctr_keys) == exp_cnt
            pq_be = rel_dir / f"data/canonical/{pid}/territory=be_national/part-00000.parquet"
            psch = pq.read_schema(pq_be)
            pmeta = {k.decode(): v.decode() for k, v in (psch.metadata or {}).items()}
            assert psch.names[:4] == admin_cols and len(psch.names) == exp_cnt and "CDLA_2_0" in pmeta["license"]
            assert all(pa.types.is_string(psch.field(c).type) for c in admin_cols[1:])
            assert [(r["h3_res12"], r["country_iso2"], r["municipality_name"], r["street_name"]) for r in pq.read_table(pq_be, columns=admin_cols).to_pylist()] == spine_be_admin

        # Verify FLOAT rounding on pack_local_res12 + 16-col poles_hierarchy_ref (country_iso2, municipality_name, halo)
        loc_be_tbl = pq.read_table(rel_dir / "data/canonical/pack_local_res12/territory=be_national/part-00000.parquet")
        assert pa.types.is_float32(loc_be_tbl.schema.field("walk_circuity_ratio").type) and abs(loc_be_tbl["walk_circuity_ratio"].to_pylist()[0] - 1.2346) < 1e-6
        poles_be_tbl = pq.read_table(rel_dir / "data/canonical/poles_hierarchy_ref/territory=be_national/poles_hierarchy_ref.parquet")
        assert poles_be_tbl.schema.names[:3] == ["pole_id", "country_iso2", "municipality_name"] and len(poles_be_tbl.schema.names) == 16
        poles_be = {r["pole_id"]: (r["country_iso2"], r["municipality_name"], r["is_external_halo_pole"]) for r in poles_be_tbl.to_pylist()}
        assert poles_be["p_in"] == ("BE", "Uccle - Ukkel", False) and poles_be["p_halo"][2] is True and "p_far" not in poles_be

        # Verify strict dtypes, 0 WKB, 0 forbidden col, and 4 KV_METADATA keys across every exported file
        for fp in res["exported_files"]:
            sch = pq.read_schema(fp)
            meta = {k.decode(): v.decode() for k, v in (sch.metadata or {}).items()}
            assert "geo" not in meta and all(meta.get(k) for k in ("attribution", "license", "schema_version", "catalog_version"))
            assert meta["catalog_version"] == "v1.0"
            for f in sch:
                assert not (pa.types.is_unsigned_integer(f.type) or pa.types.is_int8(f.type) or pa.types.is_int16(f.type))
                assert not any(pat.search(f.name) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS)

        # 3) Negative Fail-Fast checks on cardinality & xborder disjointness
        self.given_table("tmp_exp_spine_qa", {"h3_res12": "BIGINT", "country_iso2": "VARCHAR", "is_xborder_local": "BOOLEAN", "is_xborder_rail_hub": "BOOLEAN", "qa_status_code": "VARCHAR"}, [{"h3_res12": c12s[0], "country_iso2": "'BE'", "is_xborder_local": True, "is_xborder_rail_hub": True, "qa_status_code": "'OK'"}])
        with pytest.raises(ValueError, match=r"\[REG-EXP-01\]"):
            proc.assert_spine_and_packs_invariants(f"read_parquet('{src_tbls['wide_feature_count_res12'].as_posix()}')", f"read_parquet('{src_tbls['super_magnet_index'].as_posix()}')", None, [], "v1.0")
        self.db.execute("DROP TABLE IF EXISTS tmp_exp_spine_qa")
        self.given_table("tmp_exp_spine_qa", {"h3_res12": "BIGINT", "country_iso2": "VARCHAR", "is_xborder_local": "BOOLEAN", "is_xborder_rail_hub": "BOOLEAN", "qa_status_code": "VARCHAR"}, [{"h3_res12": c, "country_iso2": "'BE'", "is_xborder_local": True, "is_xborder_rail_hub": True, "qa_status_code": "'OK'"} for c in c12s])
        with pytest.raises(ValueError, match=r"\[REG-EXP-01\].*Disjointness"):
            proc.assert_spine_and_packs_invariants(f"read_parquet('{src_tbls['wide_feature_count_res12'].as_posix()}')", f"read_parquet('{src_tbls['super_magnet_index'].as_posix()}')", None, [], "v1.0")

        # 4) E2E ExpBuildCanonicalPacksExecutor in isolated TEST_ONLY capsule
        exp_run_dir = runs_base / "exports" / "EXP_20261213T100000_2026-11-18.0_brussels_v1.0"
        exp_run_dir.mkdir(parents=True, exist_ok=True)
        cfg_e2e = dict(cfg_p, **{"exp_build_canonical_packs.max_rows_per_file": 2500000, "exp_build_canonical_packs.chunk_threshold_mb": 500})
        ExpBuildCanonicalPacksExecutor(cfg_e2e, exp_run_dir, "exp_build_canonical_packs", {}).execute()
        assert not (ov_ds / "derived").exists()
        assert (exp_run_dir / "release_v1.0/data/canonical/pack_spine_res12/territory=be_national/part-00000.parquet").is_file() and (exp_run_dir / "release_v1.0/data/canonical/poles_hierarchy_ref/territory=be_national/poles_hierarchy_ref.parquet").is_file() and (exp_run_dir / "10_exp_build_canonical_packs/reports/audit_exp_canonical_packs.parquet").is_file()

        # 5) Stratified ZSTD probe in _export_pack_zorder_chunked (skip part-00000 above 1.10x threshold, monolith below, error cleanup)
        probe_ctr, probe_h3s = {"h3_res12": "BIGINT", "country_iso2": "VARCHAR"}, sorted(c12s[0] + i * 100 for i in range(12))
        self.given_table("tmp_probe_spine", {"h3_res12": "BIGINT"}, [{"h3_res12": h} for h in probe_h3s])
        self.given_table("v_probe_pack", probe_ctr, [{"h3_res12": h, "country_iso2": "'BE'"} for h in probe_h3s])
        self.given_table("tmp_probe_small", {"h3_res12": "BIGINT"}, [{"h3_res12": h} for h in probe_h3s[:3]])
        probe_kv = {"attribution": "Test", "license": "CDLA_2_0", "schema_version": "1.0.0", "catalog_version": "v1.0"}
        spy_conn = MagicMock(wraps=self.db)
        proc.conn = spy_conn
        try:
            dir_over = self.tmp_path / "probe_over/territory=corridor"
            recs_over = proc._export_pack_zorder_chunked("pack_gtfs_tt_res12_full", "v_probe_pack", "tmp_probe_spine", dir_over, probe_ctr, probe_kv, max_rows_per_file=4, chunk_threshold_mb=0.0001)
            sqls_over = [str(c.args[0]) for c in spy_conn.execute.call_args_list if c.args]
            assert any(".pack_gtfs_tt_res12_full.probe.tmp." in s for s in sqls_over) and not any(".part-00000.tmp." in s and "SEMI JOIN" in s for s in sqls_over)
            parts_over = sorted(dir_over.glob("part-*.parquet"))
            assert list(dir_over.glob(".*.tmp.*")) == [] and [p.name for p in parts_over] == ["part-00000.parquet", "part-00001.parquet", "part-00002.parquet"]
            assert sum(r["rows"] for r in recs_over) == 12 and [h for p in parts_over for h in pq.read_table(p)["h3_res12"].to_pylist()] == probe_h3s

            spy_conn.execute.reset_mock()
            dir_under = self.tmp_path / "probe_under/territory=be_national"
            recs_under = proc._export_pack_zorder_chunked("pack_gtfs_tt_res12_full", "v_probe_pack", "tmp_probe_spine", dir_under, probe_ctr, probe_kv, max_rows_per_file=4, chunk_threshold_mb=500.0)
            sqls_under = [str(c.args[0]) for c in spy_conn.execute.call_args_list if c.args]
            assert any(".pack_gtfs_tt_res12_full.probe.tmp." in s for s in sqls_under) and not any("tmp_exp_chunk_keys" in s for s in sqls_under)
            assert list(dir_under.glob(".*.tmp.*")) == [] and [p.name for p in sorted(dir_under.glob("part-*.parquet"))] == ["part-00000.parquet"] and len(recs_under) == 1 and recs_under[0]["rows"] == 12

            dir_small = self.tmp_path / "probe_small/territory=mini"
            recs_small = proc._export_pack_zorder_chunked("pack_spine_res12", "v_probe_pack", "tmp_probe_small", dir_small, probe_ctr, probe_kv, max_rows_per_file=2, chunk_threshold_mb=500.0)
            assert list(dir_small.glob(".*.tmp.*")) == [] and len(recs_small) == 1 and recs_small[0]["rows"] == 3

            dir_err = self.tmp_path / "probe_err/territory=broken"
            with pytest.raises(RuntimeError, match=r"\[REG-EXP-01\] \[GLOBAL-ARC-43\]"):
                proc._export_pack_zorder_chunked("pack_gtfs_tt_res12_full", "v_missing_probe", "tmp_probe_spine", dir_err, probe_ctr, probe_kv, max_rows_per_file=4, chunk_threshold_mb=500.0)
            assert list(dir_err.glob("*")) == []
        finally:
            proc.conn = self.db
