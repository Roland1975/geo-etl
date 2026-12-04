# tests/reg/ingest_and_divisions/test_REG_GTFS_01_id_prefixing.py

from tests.base_test import BaseGeoETLTest
from tools.build_transit_baseline import _extract_gtfs_parquets


class TestRegGtfs01IdPrefixing(BaseGeoETLTest):
    """[REG-GTFS-01] Strict Multi-GTFS Operator ID Prefixing & Sovereign CSV Labels (Anti-Collision)."""

    def test_REG_GTFS_01_strict_id_prefixing_and_collision_prevention(self) -> None:
        base_dir = self.tmp_path / "gtfs_base"
        op_a_dir = base_dir / "op_alpha"
        op_b_dir = base_dir / "op_beta"
        op_g_dir = base_dir / "op_gamma"
        op_a_dir.mkdir(parents=True)
        op_b_dir.mkdir(parents=True)
        op_g_dir.mkdir(parents=True)

        (op_a_dir / "stops.txt").write_text(
            "stop_id,stop_name,stop_lat,stop_lon\n123,Arret Alpha,50.80,4.30\n", encoding="utf-8"
        )
        (op_b_dir / "stops.txt").write_text(
            "stop_id,stop_name,stop_lat,stop_lon\n123,Gare Beta,50.81,4.31\n", encoding="utf-8"
        )
        (op_g_dir / "stops.txt").write_text(
            "stop_id,stop_name,stop_lat,stop_lon\n123,Arret Gamma LU,49.61,6.13\n", encoding="utf-8"
        )

        custom_csv = self.tmp_path / "custom_gtfs_sources_cfg.csv"
        custom_csv.write_text(
            "# custom\n"
            "operator_name,country_iso2,folder_name,id_prefix,enabled,default_stop_label,default_route_label,rail_fallback_mode,rail_fallback_exclude_subclasses_pipe,operator_release_tag,fallback_release_tag,valid_from,valid_to,prune_polygon_scope,raw_source_key,source_agency_id_filter,exclude_agency_ids_pipe,contract_ref,code_entrypoint\n"
            "ALPHA,*,op_alpha,ALP_,true,stop_bus,route_bus,NONE,NONE,20261002,NONE,2026-09-01,2026-12-31,INHERIT,op_alpha,NONE,NONE,config/contracts/ingest_overture_transit/07_transit_stop.yaml,tools/build_transit_baseline.py\n"
            "BETA,BE,op_beta,BET_,true,stop_rail,route_rail,NONE,NONE,20261002,NONE,2026-09-01,2026-12-31,INHERIT,op_beta,NONE,NONE,config/contracts/ingest_overture_transit/08_transit_route.yaml,tools/build_transit_baseline.py\n"
            "GAMMA_LU,LU,op_gamma,GAM_,true,stop_bus,route_bus,NONE,NONE,20261002,NONE,2026-09-01,2026-12-31,INHERIT,op_gamma,NONE,NONE,config/contracts/ingest_overture_transit/07_transit_stop.yaml,tools/build_transit_baseline.py\n"
            "DELTA_OFF,FR,op_delta,DEL_,false,stop_bus,route_bus,NONE,NONE,20261002,NONE,2026-09-01,2026-12-31,INHERIT,op_delta,NONE,NONE,config/contracts/ingest_overture_transit/07_transit_stop.yaml,tools/build_transit_baseline.py\n",
            encoding="utf-8",
        )

        self.config["engine.temp_dir"] = (self.tmp_path / "spill").as_posix()
        self.config["global.gtfs_sources_cfg_csv"] = custom_csv.as_posix()

        out_dir = self.tmp_path / "out"
        out_dir.mkdir()
        _extract_gtfs_parquets(self.config, out_dir, gtfs_source_dir=base_dir)

        stops_file = out_dir / "transit_stop_baseline.parquet"
        assert stops_file.exists()

        res = self.db.execute(
            f"SELECT id, misc['operator'], misc['route_type'] FROM read_parquet('{stops_file.as_posix()}') ORDER BY id"
        ).fetchall()
        assert res == [("ALP_123", "ALPHA", "stop_bus"), ("BET_123", "BETA", "stop_rail"), ("GAM_123", "GAMMA_LU", "stop_bus")]
