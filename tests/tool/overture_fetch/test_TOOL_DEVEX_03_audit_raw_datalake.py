# tests/tool/overture_fetch/test_TOOL_DEVEX_03_audit_raw_datalake.py

import pytest

from config.settings import StrictConfig
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tools.audit_overture import audit_dataset_dir, audit_overture


class TestToolDevex03AuditRawDatalake(BaseGeoETLTest):
    """[TOOL-DEVEX-03] & [TOOL-AUDIT-00] Validates dual-file ASCII schema/samples audit on raw Overture Data Lake."""

    def test_TOOL_DEVEX_03_audit_overture_raw_datalake(self) -> None:
        overture_base = self.tmp_path / "data" / "in" / "overture"
        release_ver = "2026-10-21.0"
        dataset_name = "uccle_churchill"
        ds_dir = overture_base / release_ver / dataset_name
        ds_dir.mkdir(parents=True, exist_ok=True)

        contract = ParquetContractValidator._get_contract(
            "exec_ingest_overture_transit", theme="places", feature_type="place"
        )
        rows = [
            {
                "id": "'ov_place_1'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(4.35 50.81)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": (
                    "{'name': 'Cafe Churchill', 'category': 'cafe', 'basic_category': 'cafe', "
                    "'operating_status': 'open', 'street': 'Avenue Winston Churchill', "
                    "'locality': 'Uccle', 'postcode': '1180', 'region': 'BRU', "
                    "'websites': ['https://example.be']::VARCHAR[], "
                    "'emails': []::VARCHAR[], 'socials': []::VARCHAR[], 'phones': ['+3220000000']::VARCHAR[], "
                    "'confidence': 0.95}"
                ),
            },
            {
                "id": "'ov_place_2'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(4.36 50.815)'))",
                "theme": "'places'", "type": "'place'", "version": "2",
                "misc": (
                    "{'name': 'Bistro Uccle', 'category': 'restaurant', 'basic_category': 'restaurant', "
                    "'operating_status': 'open', 'street': 'Rue Vanderkindere', "
                    "'locality': 'Uccle', 'postcode': '1180', 'region': 'BRU', "
                    "'websites': []::VARCHAR[], "
                    "'emails': []::VARCHAR[], 'socials': []::VARCHAR[], 'phones': []::VARCHAR[], "
                    "'confidence': 0.88}"
                ),
            },
        ]
        self.given_table("mock_raw_places", contract, rows)
        raw_pq = ds_dir / f"raw_places_place_{dataset_name}.parquet"
        self.db.execute(f"COPY mock_raw_places TO '{raw_pq.as_posix()}' (FORMAT PARQUET)")

        config = StrictConfig({
            "engine.mode": "memory",
            "global.overture_base_dir": overture_base.as_posix(),
            "ingest_overture_transit.overture_release": release_ver,
            "global.audit_samples_limit": 2,
            "global.audit_fast_summarize_max_rows": 50000,
            "global.audit_struct_array_max_items": 5,
        })

        results = audit_overture(config_override=config)
        assert len(results) == 1
        schema_path, samples_path = results[0]
        assert schema_path.exists() and samples_path.exists()

        schema_txt = schema_path.read_text(encoding="utf-8")
        assert f"=== GEO ETL OVERTURE DATA LAKE SCHEMA AUDIT ({dataset_name}) ===" in schema_txt
        assert "TOTAL ROWS: 2" in schema_txt

        samples_txt = samples_path.read_text(encoding="utf-8")
        assert "ov_place_1" in samples_txt and "Cafe Churchill" in samples_txt and "<geom>" in samples_txt

        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-27\]"):
            audit_overture(dataset_override="missing_dataset", config_override=config)

        config["global.audit_fast_summarize_max_rows"] = 1
        config["global.audit_struct_array_max_items"] = 2
        fast_res = audit_overture(config_override=config)
        assert "TOTAL ROWS: 2" in fast_res[0][0].read_text(encoding="utf-8")

        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-27\]"):
            audit_overture(release_override="1999-01-01.0", config_override=config)

        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\]"):
            audit_overture(config_override=StrictConfig({"engine.mode": "memory"}))

        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-03\]"):
            audit_overture(samples_override=0, config_override=config)

        cfg_bad_samples = StrictConfig(dict(config))
        cfg_bad_samples["global.audit_samples_limit"] = 0
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-03\] \[TOOL-AUDIT-00\] \[GLOBAL-ARC-25\]"):
            audit_overture(config_override=cfg_bad_samples)

        cfg_bad_rows = StrictConfig(dict(config))
        cfg_bad_rows["global.audit_fast_summarize_max_rows"] = -1
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-03\] \[TOOL-AUDIT-00\] \[GLOBAL-ARC-25\]"):
            audit_overture(config_override=cfg_bad_rows)

        cfg_bad_items = StrictConfig(dict(config))
        cfg_bad_items["global.audit_struct_array_max_items"] = 0
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-03\] \[TOOL-AUDIT-00\] \[GLOBAL-ARC-25\]"):
            audit_overture(config_override=cfg_bad_items)

        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-03\] \[TOOL-AUDIT-00\] \[GLOBAL-ARC-25\]"):
            audit_dataset_dir(self.db, ds_dir, release_ver, samples_limit=0)

        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-03\] \[TOOL-AUDIT-00\] \[GLOBAL-ARC-25\]"):
            audit_dataset_dir(self.db, ds_dir, release_ver, samples_limit=1, max_summarize_rows=-1)

        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-03\] \[TOOL-AUDIT-00\] \[GLOBAL-ARC-25\]"):
            audit_dataset_dir(self.db, ds_dir, release_ver, samples_limit=1, max_struct_items=0)