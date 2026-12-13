# tests/reg/exports/test_REG_EXP_01_commercial_exports_invariants.py

from pathlib import Path
import shutil
import pytest
import yaml

from core.utils.config.exports_catalog_loader import (
    CARTO_TITLE_RE,
    COMMERCIAL_COLUMNS_CSV,
    COMMERCIAL_PORTAL_ROUTING_CSV,
    COMMERCIAL_TERRITORIES_CSV,
    DATABRICKS_FORBIDDEN_RAW_SKUS,
    DATABRICKS_TITLE_PREFIXES,
    VALID_COMMERCIAL_BLOCKS,
    VALID_COMMERCIAL_DTYPES,
    VALID_COMMERCIAL_LICENSES,
    VALID_COMMERCIAL_TIERS,
    VALID_COMMERCIAL_VERTICALS,
    VALID_TERRITORY_ISO2,
)
from core.utils.utils_config import (
    load_commercial_columns_cfg,
    load_commercial_portal_routing_cfg,
    load_commercial_territories_cfg,
    validate_commercial_exports_catalog,
)
from tests.base_test import BaseGeoETLTest


class TestRegExp01CommercialExportsInvariants(BaseGeoETLTest):
    """[REG-EXP-01] Static & Fail-Fast invariants for commercial exports charter, AGENTS.md, 3 SSOT CSVs & loader."""

    def test_REG_EXP_01_commercial_exports_invariants(self) -> None:
        root = Path(".")
        charter_p = root / "docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md"
        agents_p = root / "AGENTS.md"
        spec_p = root / "docs/ssot/yaml/specs/reg/REG_EXP_01.yaml"
        meta_p = root / "meta_prompt.yaml"
        assert charter_p.is_file() and agents_p.is_file() and spec_p.is_file() and meta_p.is_file()

        charter_txt = charter_p.read_text(encoding="utf-8")
        assert charter_txt.splitlines()[0] == "# docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md"
        assert "ightarrow" not in charter_txt.replace(r"\rightarrow", "")
        for sec_hdr in ("## 1. ", "## 2. ", "## 3. ", "## 4. ", "## 5. ", "## 6. ", "## 7. "):
            assert sec_hdr in charter_txt, f"Missing charter section '{sec_hdr}'"

        agents_txt = agents_p.read_text(encoding="utf-8")
        assert agents_txt.splitlines()[0] == "# AGENTS.md"
        for tok in (
            "[DAG: exports — Règles Métier & Portails]", "benelux_fr_de", "TEST_ONLY", "AWS S3",
            "INT32", "INT64", "OGC:CRS84", "PUBLISH_PLAYBOOK_", "commercial_portal_routing_cfg.csv",
            "commercial_territories_cfg.csv", "commercial_columns_cfg.csv", "COMMERCIAL_EXPORTS_CHARTER.md",
        ):
            assert tok in agents_txt, f"Missing AGENTS.md token: {tok}"

        spec_lines = spec_p.read_text(encoding="utf-8").splitlines()
        assert len(spec_lines) <= 45 and yaml.safe_load("\n".join(spec_lines))["specifications"][0]["id"] == "REG-EXP-01"
        meta_raw = meta_p.read_bytes()
        meta_txt = meta_raw.decode("utf-8")
        assert len(meta_raw) <= 32000 and len(meta_txt.splitlines()) <= 220 and "REG-EXP-01" in meta_txt

        # Positive validation via facade core.utils.utils_config
        summary = validate_commercial_exports_catalog(root)
        territories = load_commercial_territories_cfg(root)
        routes = load_commercial_portal_routing_cfg(root)
        columns = load_commercial_columns_cfg(root)
        assert summary["territories_count"] == len(territories) == 9
        assert summary["datarade_public_count"] == 3 and summary["routes_count"] >= 20 and summary["columns_count"] >= 100
        assert all(t["country_iso2"] in VALID_TERRITORY_ISO2 for t in territories.values())
        assert not any(k.startswith(("nl_national", "de_national")) for k in territories)
        assert all(not r["allow_mcd_eu"] for r in routes.values() if r["target_portal"] == "snowflake")
        assert not any(r["sku_id"] in DATABRICKS_FORBIDDEN_RAW_SKUS for r in routes.values() if r["target_portal"] == "databricks")
        assert all(any(r["portal_title_template"].startswith(p) for p in DATABRICKS_TITLE_PREFIXES) for r in routes.values() if r["target_portal"] == "databricks")
        assert all(CARTO_TITLE_RE.match(r["portal_title_template"]) for r in routes.values() if r["target_portal"] == "carto")
        assert {c["block_id"] for c in columns.values()} == VALID_COMMERCIAL_BLOCKS
        assert {c["tier_min"] for c in columns.values()} == VALID_COMMERCIAL_TIERS
        assert {v for c in columns.values() for v in c["verticals"]} == VALID_COMMERCIAL_VERTICALS
        assert {c["public_dtype"] for c in columns.values()}.issubset(VALID_COMMERCIAL_DTYPES)
        assert {c["license_tag"] for c in columns.values()}.issubset(VALID_COMMERCIAL_LICENSES)

        banned_crs_a, banned_crs_b = "EPSG" + ":4326", "EPSG" + ":3812"
        for rel_csv in (COMMERCIAL_TERRITORIES_CSV, COMMERCIAL_PORTAL_ROUTING_CSV, COMMERCIAL_COLUMNS_CSV):
            raw_csv = (root / rel_csv).read_text(encoding="utf-8")
            assert banned_crs_a not in raw_csv and banned_crs_b not in raw_csv

        # Negative Fail-Fast tests on isolated copies under self.tmp_path
        base_sim = self.tmp_path / "sim_base"
        (base_sim / "config/csv").mkdir(parents=True)
        for rel_csv in (COMMERCIAL_TERRITORIES_CSV, COMMERCIAL_PORTAL_ROUTING_CSV, COMMERCIAL_COLUMNS_CSV):
            shutil.copy2(root / rel_csv, base_sim / rel_csv)
        assert validate_commercial_exports_catalog(base_sim)["territories_count"] == 9

        # 1) Broken territory FK & non-sample sample_territory_slug
        s1 = self.tmp_path / "sim_fk_terr"
        shutil.copytree(base_sim, s1)
        p_rt = s1 / COMMERCIAL_PORTAL_ROUTING_CSV
        p_rt.write_text(p_rt.read_text(encoding="utf-8").replace(",be_national,", ",ghost_territory,", 1), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[REG-EXP-01\]"):
            validate_commercial_exports_catalog(s1)

        s1b = self.tmp_path / "sim_fk_sample"
        shutil.copytree(base_sim, s1b)
        p_rt = s1b / COMMERCIAL_PORTAL_ROUTING_CSV
        p_rt.write_text(p_rt.read_text(encoding="utf-8").replace(",sample_brussels_uccle,true,", ",be_national,true,", 1), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[REG-EXP-01\]"):
            validate_commercial_exports_catalog(s1b)

        # 2) Forbidden NL/DE national pack & invalid country_iso2
        for name, old, new in (
            ("sim_nl_nat", "lu_national,Luxembourg National (All 12 Cantons),NATIONAL,FULL_NATIONAL,LU,", "nl_national,Netherlands National,NATIONAL,FULL_NATIONAL,NL,"),
            ("sim_bad_iso2", "be_national,Belgium National (All 3 Regions),NATIONAL,FULL_NATIONAL,BE,", "be_national,Belgium National (All 3 Regions),NATIONAL,FULL_NATIONAL,BE|LU,"),
        ):
            sn = self.tmp_path / name
            shutil.copytree(base_sim, sn)
            pt = sn / COMMERCIAL_TERRITORIES_CSV
            pt.write_text(pt.read_text(encoding="utf-8").replace(old, new, 1), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[REG-EXP-01\]"):
                validate_commercial_exports_catalog(sn)

        # 3) Banned CRS literal injected into commercial CSV
        s3 = self.tmp_path / "sim_crs"
        shutil.copytree(base_sim, s3)
        pt = s3 / COMMERCIAL_TERRITORIES_CSV
        pt.write_text(pt.read_text(encoding="utf-8") + f"# bad {banned_crs_a}\n", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[REG-EXP-01\]"):
            validate_commercial_exports_catalog(s3)

        # 4) Banned dtypes (UINT16, INT8, INT16, SMALLINT) & forbidden internal columns (div_hash_id, x_3812, sncb_rail)
        for idx, (old, new) in enumerate((
            (",INTEGER,MEDIAN,CDLA_2_0,", ",UINT16,MEDIAN,CDLA_2_0,"),
            (",INTEGER,MEDIAN,CDLA_2_0,", ",INT8,MEDIAN,CDLA_2_0,"),
            (",INTEGER,MEDIAN,CDLA_2_0,", ",INT16,MEDIAN,CDLA_2_0,"),
            (",INTEGER,MEDIAN,CDLA_2_0,", ",SMALLINT,MEDIAN,CDLA_2_0,"),
            ("postcode,B1_SPINE,", "div_hash_id,B1_SPINE,"),
            ("postcode,B1_SPINE,", "x_3812,B1_SPINE,"),
            ("tt1_rail_station_walk_s,B5_GTFS_PEAK_TT,", "tt1_sncb_rail_walk_s,B5_GTFS_PEAK_TT,"),
        )):
            sc = self.tmp_path / f"sim_col_{idx}"
            shutil.copytree(base_sim, sc)
            pc = sc / COMMERCIAL_COLUMNS_CSV
            pc.write_text(pc.read_text(encoding="utf-8").replace(old, new, 1), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[REG-EXP-01\]"):
                validate_commercial_exports_catalog(sc)

        # 5) Portal rule violations: Snowflake MCD=true, Datarade 4 PUBLIC_LISTING, Databricks raw B1_SPINE / no country prefix, CARTO bad title
        for idx, (old, new) in enumerate((
            (",false,parquet_res12,CUSTOM_EULA_SNOWFLAKE.md,", ",true,parquet_res12,CUSTOM_EULA_SNOWFLAKE.md,"),
            ("dr_be_v1_proptech,be_national,V1_PROPTECH_RESIDENTIAL,datarade,PRIVATE_OFFER,", "dr_be_v1_proptech,be_national,V1_PROPTECH_RESIDENTIAL,datarade,PUBLIC_LISTING,"),
            ("dbx_be_b4_poles,be_national,B4_N1_N2_N3,databricks,", "dbx_be_b4_poles,be_national,B1_SPINE,databricks,"),
            (",Belgium Urban Hierarchy N1-N2-N3 Gravity & Pole Accessibility (H3 Res 12 Delta),", ",European Urban Hierarchy N1-N2-N3 Gravity & Pole Accessibility (H3 Res 12 Delta),"),
            (",Housing - Belgium (H3 Resolution 9),", ",Belgium Housing Data H3 Res 9,"),
        )):
            sp = self.tmp_path / f"sim_portal_{idx}"
            shutil.copytree(base_sim, sp)
            pr = sp / COMMERCIAL_PORTAL_ROUTING_CSV
            pr.write_text(pr.read_text(encoding="utf-8").replace(old, new, 1), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[REG-EXP-01\]"):
                validate_commercial_exports_catalog(sp)
