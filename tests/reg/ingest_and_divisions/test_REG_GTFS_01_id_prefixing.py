# tests/reg/ingest_and_divisions/test_REG_GTFS_01_id_prefixing.py
# VERSION ID: 01

from tests.base_test import BaseGeoETLTest
from tools.build_transit_baseline import _extract_gtfs_parquets


class TestRegGtfs01IdPrefixing(BaseGeoETLTest):
    """[REG-GTFS-01] Strict Multi-GTFS Operator ID Prefixing (Anti-Collision)."""

    def test_REG_GTFS_01_strict_id_prefixing_and_collision_prevention(self) -> None:
        base_dir = self.tmp_path / "gtfs_base"
        tec_dir = base_dir / "tec"
        sncb_dir = base_dir / "sncb"
        tec_dir.mkdir(parents=True)
        sncb_dir.mkdir(parents=True)

        (tec_dir / "stops.txt").write_text(
            "stop_id,stop_name,stop_lat,stop_lon\n123,Arrêt TEC,50.80,4.30\n", encoding="utf-8"
        )
        (sncb_dir / "stops.txt").write_text(
            "stop_id,stop_name,stop_lat,stop_lon\n123,Gare SNCB,50.81,4.31\n", encoding="utf-8"
        )

        self.config["engine.temp_dir"] = (self.tmp_path / "spill").as_posix()
        self.config["global.gtfs_base_dir"] = base_dir.as_posix()
        self.config["global.gtfs_folders"] = {"TEC": "tec", "SNCB": "sncb"}

        out_dir = self.tmp_path / "out"
        out_dir.mkdir()
        _extract_gtfs_parquets(self.config, out_dir)

        stops_file = out_dir / "transit_stop_baseline.parquet"
        assert stops_file.exists()

        res = self.db.execute(
            f"SELECT id, misc['operator'] FROM read_parquet('{stops_file.as_posix()}') ORDER BY id"
        ).fetchall()
        ids = [r[0] for r in res]
        assert len(res) == 2
        assert "TEC_123" in ids and "SNCB_123" in ids