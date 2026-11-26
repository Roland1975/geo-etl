# tests/reg/ingest_and_divisions/test_REG_DL_01_division_store_and_cube.py

from core.logic_build_division_store import DivisionStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_build_division_store import run as run_build_division_store
from tests.base_test import BaseGeoETLTest
from tests.reg.ingest_and_divisions.mixin_divisions import DivisionStoreSuiteMixin


class TestRegDl01DivisionStoreAndCube(DivisionStoreSuiteMixin, BaseGeoETLTest):
    """
    [REG-DL-01], [GLOBAL-ARC-33] & [GLOBAL-ARC-45] End-to-end validation of regionalized build_division_store
    (BE-BRU & BE-WAL: 5 contours, hierarchy parent synthesis, L3 county vs localadmin, L4 vs L5 locality, and audit report).
    """

    def test_REG_DL_01_bilingual_divisions_and_build_division_store(self) -> None:
        self.config["global.export_parquet"] = True
        run_dir = self.tmp_path / "data" / "runs" / "ISO_DIV_TEST"
        ingest_dir = get_stage_run_dir(self.config, run_dir, "ingest_overture_transit")
        ingest_dir.mkdir(parents=True, exist_ok=True)
        self.populate_mock_divisions_and_areas(ingest_dir)

        run_build_division_store(self.config, run_dir, "build_division_store", {"ingest_overture_transit": ingest_dir})

        div_out_dir = get_stage_run_dir(self.config, run_dir, "build_division_store")
        l1_pq, l3_pq = div_out_dir / "division_L1_country.parquet", div_out_dir / "division_L3_admin.parquet"
        l5_pq, bridge_pq = div_out_dir / "division_L5_neighborhood.parquet", div_out_dir / "division_h3_res9_bridge.parquet"
        assert l1_pq.exists() and l3_pq.exists() and l5_pq.exists() and bridge_pq.exists()

        assert ParquetContractValidator.validate_file(
            self.db, bridge_pq, ParquetContractValidator.get_division_bridge_contract(), require_misc=False
        )
        l3_row = self.db.execute(
            f"SELECT division_id, parent_division_id, name_fr, name_nl FROM read_parquet('{l3_pq.as_posix()}') WHERE division_id = 'div_uccle'"
        ).fetchone()
        assert l3_row == ("div_uccle", "div_be", "Uccle", "Ukkel")

        l5_row = self.db.execute(
            f"SELECT division_id, parent_division_id FROM read_parquet('{l5_pq.as_posix()}') WHERE division_id = 'div_churchill'"
        ).fetchone()
        assert l5_row == ("div_churchill", "div_uccle")

        bridge_levels = [
            r[0] for r in self.db.execute(
                f"SELECT DISTINCT hierarchy_level FROM read_parquet('{bridge_pq.as_posix()}') ORDER BY hierarchy_level"
            ).fetchall()
        ]
        assert bridge_levels == [1, 3, 5]

        wal_run_dir = self.tmp_path / "data" / "runs" / "ISO_DIV_WAL_TEST"
        wal_in = get_stage_run_dir(self.config, wal_run_dir, "ingest_overture_transit")
        wal_in.mkdir(parents=True, exist_ok=True)
        div_contract = ParquetContractValidator._get_contract("exec_ingest_overture_transit", theme="divisions", feature_type="division")
        area_contract = ParquetContractValidator._get_contract("exec_ingest_overture_transit", theme="divisions", feature_type="division_area")
        poly_box = "POLYGON((4.345 50.809, 4.345 50.816, 4.365 50.816, 4.365 50.809, 4.345 50.809))"
        hier_pat = (
            "[{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}, "
            "{'division_id': 'div_wal', 'subtype': 'region', 'name': 'Wallonie'}, "
            "{'division_id': 'div_hainaut', 'subtype': 'county', 'name': 'Hainaut'}, "
            "{'division_id': 'div_mons_arr', 'subtype': 'localadmin', 'name': 'Mons'}, "
            "{'division_id': 'div_colfontaine', 'subtype': 'locality', 'name': 'Colfontaine'}, "
            "{'division_id': 'div_paturages', 'subtype': 'locality', 'name': 'Pâturages'}]"
        )
        self.given_table(
            "mock_wal_divs",
            div_contract,
            [
                {"id": "'div_paturages'", "geometry": "ST_Multi(ST_GeomFromText('POINT(4.352 50.812)'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division'", "version": "1", "misc": f"{{'name': 'Pâturages', 'name_fr': 'Pâturages', 'name_nl': 'Pâturages', 'subtype': 'locality', 'admin_level': NULL, 'class': NULL, 'country': 'BE', 'region': 'BE-WAL', 'parent_division_id': 'div_colfontaine', 'hierarchy': {hier_pat}}}"},
                {"id": "'div_petit_dour'", "geometry": "ST_Multi(ST_GeomFromText('POINT(4.354 50.813)'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division'", "version": "1", "misc": "{'name': 'Petit Dour', 'name_fr': 'Petit Dour', 'name_nl': 'Petit Dour', 'subtype': 'locality', 'admin_level': NULL, 'class': NULL, 'country': 'BE', 'region': 'BE-WAL', 'parent_division_id': 'div_mons_arr', 'hierarchy': [{'division_id': 'div_mons_arr', 'subtype': 'localadmin', 'name': 'Mons'}, {'division_id': 'div_petit_dour', 'subtype': 'locality', 'name': 'Petit Dour'}]}"},
            ],
        )
        self.given_table(
            "mock_wal_areas",
            area_contract,
            [
                {"id": "'a_be'", "geometry": f"ST_Multi(ST_GeomFromText('{poly_box}'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division_area'", "version": "1", "misc": "{'division_id': 'div_be', 'name': 'Belgique', 'name_fr': 'Belgique', 'name_nl': 'België', 'subtype': 'country', 'admin_level': 1, 'class': 'land', 'country': 'BE', 'region': NULL, 'is_land': TRUE, 'is_territorial': TRUE}"},
                {"id": "'a_wal'", "geometry": f"ST_Multi(ST_GeomFromText('{poly_box}'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division_area'", "version": "1", "misc": "{'division_id': 'div_wal', 'name': 'Wallonie', 'name_fr': 'Wallonie', 'name_nl': 'Wallonië', 'subtype': 'region', 'admin_level': 1, 'class': 'land', 'country': 'BE', 'region': 'BE-WAL', 'is_land': TRUE, 'is_territorial': TRUE}"},
                {"id": "'a_hainaut'", "geometry": f"ST_Multi(ST_GeomFromText('{poly_box}'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division_area'", "version": "1", "misc": "{'division_id': 'div_hainaut', 'name': 'Hainaut', 'name_fr': 'Hainaut', 'name_nl': 'Henegouwen', 'subtype': 'county', 'admin_level': NULL, 'class': 'land', 'country': 'BE', 'region': 'BE-WAL', 'is_land': TRUE, 'is_territorial': TRUE}"},
                {"id": "'a_mons'", "geometry": f"ST_Multi(ST_GeomFromText('{poly_box}'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division_area'", "version": "1", "misc": "{'division_id': 'div_mons_arr', 'name': 'Mons', 'name_fr': 'Mons', 'name_nl': 'Bergen', 'subtype': 'localadmin', 'admin_level': NULL, 'class': 'land', 'country': 'BE', 'region': 'BE-WAL', 'is_land': TRUE, 'is_territorial': TRUE}"},
                {"id": "'a_colf'", "geometry": f"ST_Multi(ST_GeomFromText('{poly_box}'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division_area'", "version": "1", "misc": "{'division_id': 'div_colfontaine', 'name': 'Colfontaine', 'name_fr': 'Colfontaine', 'name_nl': 'Colfontaine', 'subtype': 'locality', 'admin_level': NULL, 'class': 'land', 'country': 'BE', 'region': 'BE-WAL', 'is_land': TRUE, 'is_territorial': TRUE}"},
                {"id": "'a_pat'", "geometry": f"ST_Multi(ST_GeomFromText('{poly_box}'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division_area'", "version": "1", "misc": "{'division_id': 'div_paturages', 'name': 'Pâturages', 'name_fr': 'Pâturages', 'name_nl': 'Pâturages', 'subtype': 'locality', 'admin_level': NULL, 'class': 'land', 'country': 'BE', 'region': 'BE-WAL', 'is_land': TRUE, 'is_territorial': TRUE}"},
            ],
        )
        self.db.execute(f"COPY mock_wal_divs TO '{(wal_in / 'divisions_division.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY mock_wal_areas TO '{(wal_in / 'divisions_division_area.parquet').as_posix()}' (FORMAT PARQUET)")

        run_build_division_store(self.config, wal_run_dir, "build_division_store", {"ingest_overture_transit": wal_in})
        wal_out = get_stage_run_dir(self.config, wal_run_dir, "build_division_store")

        l3_wal = self.db.execute(f"SELECT division_id, parent_division_id FROM read_parquet('{(wal_out / 'division_L3_admin.parquet').as_posix()}')").fetchall()
        l4_wal = self.db.execute(f"SELECT division_id, parent_division_id FROM read_parquet('{(wal_out / 'division_L4_locality.parquet').as_posix()}')").fetchall()
        l5_wal = self.db.execute(f"SELECT division_id, parent_division_id FROM read_parquet('{(wal_out / 'division_L5_neighborhood.parquet').as_posix()}') ORDER BY division_id").fetchall()
        assert l3_wal == [("div_hainaut", "div_wal")]
        assert l4_wal == [("div_colfontaine", "div_hainaut")]
        assert l5_wal == [("div_paturages", "div_colfontaine"), ("div_petit_dour", "div_colfontaine")]

        rep_txt = (wal_out / "reports" / "01_report_division_hierarchy_and_blindspots.txt").read_text(encoding="utf-8")
        assert (wal_out / "reports" / "audit_division_hierarchy.parquet").exists()
        assert "PROBE_WAL_VLG_L3_COLLISION" in rep_txt and "polluting_localadmin_in_L3=0" in rep_txt
        assert "PROBE_L4_SECTIONS_LEAK" in rep_txt and "invalid_sections_or_pt_in_L4=0" in rep_txt
        assert "PROBE_ORPHAN_PARENTS" in rep_txt and "dangling_parent_ref_in_L2_L5=0" in rep_txt and "orphan_l4_communes=0" in rep_txt

        # Multi-country non-BE scenario (FR / FR-HDF): default_country_iso2, default_region_scope & is_extra_provincial_fallback
        fr_csv = self.tmp_path / "fr_division_levels_cfg.csv"
        fr_csv.write_text(
            "rule_id,country_iso2,region_scope,hierarchy_level,level_slug,output_filename,overture_subtypes_pipe,parent_subtypes_pipe,require_area_polygon,point_fallback_buffer_m,fallback_to_level,is_extra_provincial_fallback,enabled,contract_ref,code_entrypoint\n"
            "L1_ALL,*,*,1,L1_country,division_L1_country.parquet,country|dependency,*,false,25.0,0,false,true,config/contracts/contract_build_division_store.yaml,core/logic_build_division_store.py\n"
            "L2_ALL,*,*,2,L2_region,division_L2_region.parquet,region|macroregion,country|dependency|*,false,25.0,1,false,true,config/contracts/contract_build_division_store.yaml,core/logic_build_division_store.py\n"
            "L3_BRU,BE,BE-BRU,3,L3_admin,division_L3_admin.parquet,localadmin|county|macrocounty,region|macroregion|country|*,false,25.0,2,true,true,config/contracts/contract_build_division_store.yaml,core/logic_build_division_store.py\n"
            "L3_FR_METRO,FR,FR-IDF,3,L3_admin,division_L3_admin.parquet,localadmin|county|macrocounty,region|macroregion|country|*,false,25.0,2,true,true,config/contracts/contract_build_division_store.yaml,core/logic_build_division_store.py\n"
            "L4_FR,FR,FR-HDF,4,L4_locality,division_L4_locality.parquet,locality,localadmin|region|country|*,true,25.0,3,false,true,config/contracts/contract_build_division_store.yaml,core/logic_build_division_store.py\n"
            "L5_FR,FR,FR-HDF,5,L5_neighborhood,division_L5_neighborhood.parquet,neighborhood|locality,locality|localadmin|*,false,120.0,4,false,true,config/contracts/contract_build_division_store.yaml,core/logic_build_division_store.py\n",
            encoding="utf-8",
        )
        fr_cfg = dict(self.config)
        fr_cfg["global.active_countries"] = ["*", "BE", "FR"]
        fr_cfg["global.default_country_iso2"] = "FR"
        fr_cfg["global.default_region_scope"] = "FR-HDF"
        fr_cfg["build_division_store.division_levels_cfg_csv"] = fr_csv.as_posix()

        fr_run_dir = self.tmp_path / "data" / "runs" / "ISO_DIV_FR_TEST"
        fr_in = get_stage_run_dir(fr_cfg, fr_run_dir, "ingest_overture_transit")
        fr_in.mkdir(parents=True, exist_ok=True)
        self.given_table(
            "mock_fr_divs",
            div_contract,
            [
                {"id": "'div_lille_metro'", "geometry": "ST_Multi(ST_GeomFromText('POINT(4.352 50.812)'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division'", "version": "1", "misc": "{'name': 'Lille Metropole', 'name_fr': 'Lille Metropole', 'name_nl': 'Rijsel', 'subtype': 'localadmin', 'admin_level': NULL, 'class': NULL, 'country': NULL, 'region': NULL, 'parent_division_id': 'div_fr', 'hierarchy': [{'division_id': 'div_fr', 'subtype': 'country', 'name': 'France'}, {'division_id': 'div_lille_metro', 'subtype': 'localadmin', 'name': 'Lille Metropole'}]}"},
            ],
        )
        self.given_table(
            "mock_fr_areas",
            area_contract,
            [
                {"id": "'a_fr'", "geometry": f"ST_Multi(ST_GeomFromText('{poly_box}'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division_area'", "version": "1", "misc": "{'division_id': 'div_fr', 'name': 'France', 'name_fr': 'France', 'name_nl': 'Frankrijk', 'subtype': 'country', 'admin_level': 1, 'class': 'land', 'country': 'FR', 'region': NULL, 'is_land': TRUE, 'is_territorial': TRUE}"},
                {"id": "'a_lille_metro'", "geometry": f"ST_Multi(ST_GeomFromText('{poly_box}'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division_area'", "version": "1", "misc": "{'division_id': 'div_lille_metro', 'name': 'Lille Metropole', 'name_fr': 'Lille Metropole', 'name_nl': 'Rijsel', 'subtype': 'localadmin', 'admin_level': NULL, 'class': 'land', 'country': NULL, 'region': NULL, 'is_land': TRUE, 'is_territorial': TRUE}"},
                {"id": "'a_lille'", "geometry": f"ST_Multi(ST_GeomFromText('{poly_box}'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division_area'", "version": "1", "misc": "{'division_id': 'div_lille', 'name': 'Lille', 'name_fr': 'Lille', 'name_nl': 'Rijsel', 'subtype': 'locality', 'admin_level': NULL, 'class': 'land', 'country': 'FR', 'region': 'FR-HDF', 'is_land': TRUE, 'is_territorial': TRUE}"},
            ],
        )
        self.db.execute(f"COPY mock_fr_divs TO '{(fr_in / 'divisions_division.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY mock_fr_areas TO '{(fr_in / 'divisions_division_area.parquet').as_posix()}' (FORMAT PARQUET)")

        run_build_division_store(fr_cfg, fr_run_dir, "build_division_store", {"ingest_overture_transit": fr_in})
        fr_out = get_stage_run_dir(fr_cfg, fr_run_dir, "build_division_store")
        l3_fr = self.db.execute(f"SELECT division_id, country, region FROM read_parquet('{(fr_out / 'division_L3_admin.parquet').as_posix()}')").fetchall()
        l4_fr = self.db.execute(f"SELECT division_id, country, region FROM read_parquet('{(fr_out / 'division_L4_locality.parquet').as_posix()}')").fetchall()
        assert l3_fr == [("div_lille_metro", "FR", "FR-HDF")]
        assert l4_fr == [("div_lille", "FR", "FR-HDF")]
        fr_proc = DivisionStoreProcessor(self.db, config=fr_cfg)
        fr_proc.process_divisions(
            div_expr=f"read_parquet('{(fr_in / 'divisions_division.parquet').as_posix()}')",
            area_expr=f"read_parquet('{(fr_in / 'divisions_division_area.parquet').as_posix()}')",
            level_tables={lvl: f"out_fr_div_L{lvl}" for lvl in range(1, 6)},
            bridge_table_name="out_fr_div_bridge",
        )
        fr_rules = dict(self.db.execute("SELECT division_id, rule_id FROM tmp_reconciled_divisions").fetchall())
        assert fr_rules["div_lille_metro"] == "L3_FR_METRO" and fr_rules["div_lille"] == "L4_FR"
        assert all(not rid.endswith("_BRU") for rid in fr_rules.values())

        # Mixed cross-border BE + LU + FR + NL + DE using real config/csv/division_levels_cfg.csv (zero 'BE'/'BE-*' leak)
        cb_cfg = dict(self.config)
        cb_cfg["global.active_countries"] = ["*", "BE", "LU", "FR", "NL", "DE"]
        cb_cfg["global.default_country_iso2"] = "BE"
        cb_cfg["global.default_region_scope"] = "BE-WAL"
        cb_run_dir = self.tmp_path / "data" / "runs" / "ISO_DIV_CB_TEST"
        cb_in = get_stage_run_dir(cb_cfg, cb_run_dir, "ingest_overture_transit")
        cb_in.mkdir(parents=True, exist_ok=True)
        pt = "ST_Multi(ST_GeomFromText('POINT(4.352 50.812)'))::GEOMETRY('OGC:CRS84')"
        pg = f"ST_Multi(ST_GeomFromText('{poly_box}'))::GEOMETRY('OGC:CRS84')"
        h_lu = "[{'division_id': 'div_lu', 'subtype': 'country', 'name': 'Luxembourg'}, {'division_id': 'div_capellen', 'subtype': 'county', 'name': 'Capellen'}, {'division_id': 'div_steinfort', 'subtype': 'locality', 'name': 'Steinfort'}, {'division_id': 'div_kleinbettingen', 'subtype': 'locality', 'name': 'Kleinbettingen'}]"
        h_fr = "[{'division_id': 'div_fr', 'subtype': 'country', 'name': 'France'}, {'division_id': 'div_nord', 'subtype': 'county', 'name': 'Nord'}, {'division_id': 'div_lille_cb', 'subtype': 'locality', 'name': 'Lille'}]"
        h_nl = "[{'division_id': 'div_nl', 'subtype': 'country', 'name': 'Nederland'}, {'division_id': 'div_limburg', 'subtype': 'region', 'name': 'Limburg'}, {'division_id': 'div_maastricht_la', 'subtype': 'localadmin', 'name': 'Maastricht'}, {'division_id': 'div_maastricht', 'subtype': 'locality', 'name': 'Maastricht'}]"
        h_de = "[{'division_id': 'div_de', 'subtype': 'country', 'name': 'Deutschland'}, {'division_id': 'div_nrw', 'subtype': 'region', 'name': 'NRW'}, {'division_id': 'div_aachen_k', 'subtype': 'county', 'name': 'Städteregion Aachen'}, {'division_id': 'div_aachen', 'subtype': 'locality', 'name': 'Aachen'}]"
        h_be = "[{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}, {'division_id': 'div_wal', 'subtype': 'region', 'name': 'Wallonie'}, {'division_id': 'div_arlon', 'subtype': 'locality', 'name': 'Arlon'}]"
        self.given_table("mock_cb_divs", div_contract, [
            {"id": "'div_kleinbettingen'", "geometry": pt, "theme": "'divisions'", "type": "'division'", "version": "1", "misc": f"{{'name': 'Kleinbettingen', 'name_fr': 'Kleinbettingen', 'name_nl': 'Kleinbettingen', 'subtype': 'locality', 'admin_level': NULL, 'class': NULL, 'country': NULL, 'region': NULL, 'parent_division_id': 'div_steinfort', 'hierarchy': {h_lu}}}"},
            {"id": "'div_lille_cb'", "geometry": pt, "theme": "'divisions'", "type": "'division'", "version": "1", "misc": f"{{'name': 'Lille', 'name_fr': 'Lille', 'name_nl': 'Rijsel', 'subtype': 'locality', 'admin_level': NULL, 'class': NULL, 'country': NULL, 'region': NULL, 'parent_division_id': 'div_nord', 'hierarchy': {h_fr}}}"},
            {"id": "'div_maastricht'", "geometry": pt, "theme": "'divisions'", "type": "'division'", "version": "1", "misc": f"{{'name': 'Maastricht', 'name_fr': 'Maastricht', 'name_nl': 'Maastricht', 'subtype': 'locality', 'admin_level': NULL, 'class': NULL, 'country': NULL, 'region': NULL, 'parent_division_id': 'div_maastricht_la', 'hierarchy': {h_nl}}}"},
            {"id": "'div_aachen'", "geometry": pt, "theme": "'divisions'", "type": "'division'", "version": "1", "misc": f"{{'name': 'Aachen', 'name_fr': 'Aix-la-Chapelle', 'name_nl': 'Aken', 'subtype': 'locality', 'admin_level': NULL, 'class': NULL, 'country': NULL, 'region': NULL, 'parent_division_id': 'div_aachen_k', 'hierarchy': {h_de}}}"},
            {"id": "'div_arlon'", "geometry": pt, "theme": "'divisions'", "type": "'division'", "version": "1", "misc": f"{{'name': 'Arlon', 'name_fr': 'Arlon', 'name_nl': 'Aarlen', 'subtype': 'locality', 'admin_level': NULL, 'class': NULL, 'country': 'BE', 'region': NULL, 'parent_division_id': 'div_wal', 'hierarchy': {h_be}}}"},
        ])
        self.given_table("mock_cb_areas", area_contract, [
            {"id": f"'a_{did}'", "geometry": pg, "theme": "'divisions'", "type": "'division_area'", "version": "1", "misc": f"{{'division_id': '{did}', 'name': '{did}', 'name_fr': '{did}', 'name_nl': '{did}', 'subtype': '{sub}', 'admin_level': NULL, 'class': 'land', 'country': {ctry}, 'region': {reg}, 'is_land': TRUE, 'is_territorial': TRUE}}"}
            for did, sub, ctry, reg in [
                ("div_be", "country", "'BE'", "NULL"), ("div_wal", "region", "'BE'", "'BE-WAL'"), ("div_arlon", "locality", "'BE'", "NULL"),
                ("div_lu", "country", "'LU'", "NULL"), ("div_capellen", "county", "NULL", "NULL"), ("div_steinfort", "locality", "NULL", "NULL"),
                ("div_fr", "country", "'FR'", "NULL"), ("div_nord", "county", "NULL", "NULL"), ("div_lille_cb", "locality", "NULL", "NULL"),
                ("div_nl", "country", "'NL'", "NULL"), ("div_limburg", "region", "NULL", "NULL"), ("div_maastricht_la", "localadmin", "NULL", "NULL"), ("div_maastricht", "locality", "NULL", "NULL"),
                ("div_de", "country", "'DE'", "NULL"), ("div_nrw", "region", "NULL", "NULL"), ("div_aachen_k", "county", "NULL", "NULL"), ("div_aachen", "locality", "NULL", "NULL"),
            ]
        ])
        self.db.execute(f"COPY mock_cb_divs TO '{(cb_in / 'divisions_division.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY mock_cb_areas TO '{(cb_in / 'divisions_division_area.parquet').as_posix()}' (FORMAT PARQUET)")
        DivisionStoreProcessor(self.db, config=cb_cfg).process_divisions(
            div_expr=f"read_parquet('{(cb_in / 'divisions_division.parquet').as_posix()}')",
            area_expr=f"read_parquet('{(cb_in / 'divisions_division_area.parquet').as_posix()}')",
            level_tables={lvl: f"out_cb_div_L{lvl}" for lvl in range(1, 6)}, bridge_table_name="out_cb_div_bridge",
        )
        cb_map = {r[0]: r[1:] for r in self.db.execute("SELECT division_id, country, region, hierarchy_level, rule_id FROM tmp_reconciled_divisions").fetchall()}
        assert cb_map["div_capellen"] == ("LU", None, 3, "L3_LU") and cb_map["div_steinfort"] == ("LU", None, 4, "L4_LU") and cb_map["div_kleinbettingen"] == ("LU", None, 5, "L5_LU")
        assert cb_map["div_nord"] == ("FR", None, 3, "L3_FR") and cb_map["div_lille_cb"] == ("FR", None, 4, "L4_FR")
        assert cb_map["div_limburg"] == ("NL", None, 2, "L2_NL") and cb_map["div_maastricht_la"] == ("NL", None, 3, "L3_NL") and cb_map["div_maastricht"] == ("NL", None, 4, "L4_NL")
        assert cb_map["div_nrw"] == ("DE", None, 2, "L2_DE") and cb_map["div_aachen_k"] == ("DE", None, 3, "L3_DE") and cb_map["div_aachen"] == ("DE", None, 4, "L4_DE")
        assert cb_map["div_arlon"] == ("BE", "BE-WAL", 4, "L4_WAL")
        for did, (ctry, reg, _, _) in cb_map.items():
            if did not in ("div_be", "div_wal", "div_arlon"):
                assert ctry != "BE" and (reg is None or not reg.startswith("BE-"))
        self.verify_halo_bbox_tightness_and_fail_fast()
