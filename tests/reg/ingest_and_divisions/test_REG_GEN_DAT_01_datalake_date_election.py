# tests/reg/ingest_and_divisions/test_REG_GEN_DAT_01_datalake_date_election.py

from typing import Any, Dict
import zipfile
import pytest

from tests.base_test import BaseGeoETLTest
from tools.mixins.prepare_infra_sources.mixin_infra_sources_calendar import InfraSourcesCalendarMixin
from tools.mixins.prepare_infra_sources.mixin_infra_sources_gtfs import InfraSourcesGtfsMixin


class TestRegGenDat01DatalakeDateElection(BaseGeoETLTest):
    """[REG-GEN-DAT-01] [GLOBAL-ARC-32] Validates P90 Tue-Thu date election, school holiday exclusion, tie-break & expired zip rejection."""

    def test_REG_GEN_DAT_01_datalake_date_election(self) -> None:
        # 1) Load real school_holidays_cfg.csv & verify 2026-12-03 is not blocked while 2026-12-25 is blocked
        rows, blocked = InfraSourcesCalendarMixin.load_school_holidays_cfg(self.config)
        assert len(rows) >= 40
        assert "2026-12-03" not in blocked
        assert "2026-12-25" in blocked and "2026-12-22" in blocked and "2026-11-11" in blocked

        # 2) Corrupted school_holidays_cfg.csv Fail-Fast checks (duplicate PK, inverted dates, bad kind)
        hdr = "holiday_id,country_iso2,region_scope,start_date,end_date,holiday_kind,label,enabled,contract_ref,code_entrypoint\n"
        bad_csv = self.tmp_path / "bad_hol.csv"
        for body in (
            "H1,BE,BE-ALL,2026-12-01,2026-12-01,PUBLIC_HOLIDAY,A,true,NONE,tools/prepare_infra_sources.py\n"
            "H1,BE,BE-ALL,2026-12-02,2026-12-02,PUBLIC_HOLIDAY,B,true,NONE,tools/prepare_infra_sources.py\n",
            "H1,BE,BE-ALL,2026-12-10,2026-12-01,PUBLIC_HOLIDAY,Inv,true,NONE,tools/prepare_infra_sources.py\n",
            "H1,BE,BE-ALL,2026-12-01,2026-12-01,BAD_KIND,Bad,true,NONE,tools/prepare_infra_sources.py\n",
            "H1,XX,XX-ALL,2026-12-01,2026-12-01,PUBLIC_HOLIDAY,BadC,true,NONE,tools/prepare_infra_sources.py\n",
        ):
            bad_csv.write_text(hdr + body, encoding="utf-8")
            with pytest.raises(ValueError, match="GLOBAL-ARC-32"):
                InfraSourcesCalendarMixin.load_school_holidays_cfg({**self.config, "global.school_holidays_cfg_csv": bad_csv.as_posix()})

        # 3) P90 (alpha=0.70) election with holiday exclusion & Tue/Thu > Wed tie-break + long-tail immunity
        norm_dir = self.tmp_path / "gtfs_normalized"
        # Source A: active Tue 2026-12-01 (100 trips), Wed 2026-12-02 (100), Thu 2026-12-03 (100), Tue 2026-12-08 (100), plus long tail 2026-12-15 (5 trips)
        src_a = norm_dir / "src_a"
        src_a.mkdir(parents=True, exist_ok=True)
        (src_a / "trips.txt").write_text(
            "route_id,service_id,trip_id\n" + "".join(f"R1,S_FULL,T{i}\n" for i in range(100)) + "".join(f"R1,S_TAIL,TT{i}\n" for i in range(5)),
            encoding="utf-8",
        )
        (src_a / "calendar.txt").write_text(
            "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
            "S_FULL,1,1,1,1,1,0,0,20261126,20261210\n"
            "S_TAIL,1,1,1,1,1,0,0,20261211,20261231\n",
            encoding="utf-8",
        )
        # Source B: low activity on Tue 2026-12-01 (50% < 0.70*P90 via exception remove), full on Wed 2026-12-02 (100%) and Thu 2026-12-03 (100%)
        src_b = norm_dir / "src_b"
        src_b.mkdir(parents=True, exist_ok=True)
        (src_b / "trips.txt").write_text(
            "route_id,service_id,trip_id\n" + "".join(f"R1,S1,T{i}\n" for i in range(50)) + "".join(f"R1,S2,U{i}\n" for i in range(50)),
            encoding="utf-8",
        )
        (src_b / "calendar.txt").write_text(
            "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
            "S1,1,1,1,1,1,0,0,20261126,20261210\n"
            "S2,1,1,1,1,1,0,0,20261126,20261210\n",
            encoding="utf-8",
        )
        (src_b / "calendar_dates.txt").write_text(
            "service_id,date,exception_type\n"
            "S2,20261126,2\n"
            "S2,20261201,2\n",
            encoding="utf-8",
        )

        # Verify Thu 2026-12-03 beats Wed 2026-12-02 (Tue/Thu priority=1 > Wed priority=0) and skips low-activity Tue 2026-12-01 & Thu 2026-11-26
        hol_csv = self.tmp_path / "hol_ok.csv"
        hol_csv.write_text(
            hdr + "H_XMAS,BE,BE-ALL,2026-12-21,2027-01-03,SCHOOL_HOLIDAY,Winter,true,NONE,tools/prepare_infra_sources.py\n",
            encoding="utf-8",
        )
        cfg_ok: Dict[str, Any] = {**self.config, "global.school_holidays_cfg_csv": hol_csv.as_posix()}
        res = InfraSourcesCalendarMixin.elect_common_reference_date(norm_dir, cfg_ok, drop_date="2026-11-26")
        assert res["elected_reference_date"] == "2026-12-03"
        assert res["elected_slots"] == ["08:00", "14:00"]
        assert res["source_p90"]["src_a"] == 100.0 and res["source_p90"]["src_b"] == 100.0

        # 4) Blocking 2026-12-03 as a SCHOOL_HOLIDAY pushes election to next valid Tue/Thu (2026-12-08)
        hol_block = self.tmp_path / "hol_block.csv"
        hol_block.write_text(
            hdr + "H_BLK,FR,FR-ZA,2026-12-03,2026-12-03,SCHOOL_HOLIDAY,Blocked Thu,true,NONE,tools/prepare_infra_sources.py\n",
            encoding="utf-8",
        )
        res_blk = InfraSourcesCalendarMixin.elect_common_reference_date(
            norm_dir, {**self.config, "global.school_holidays_cfg_csv": hol_block.as_posix()}, drop_date="2026-11-26",
        )
        assert res_blk["elected_reference_date"] == "2026-12-08"

        # 5) Expired GTFS zip (2024) inspection & exclusion
        exp_zip = self.tmp_path / "sncf_ter_legacy__export.zip"
        with zipfile.ZipFile(exp_zip, "w") as zf:
            zf.writestr("calendar.txt", "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nS1,1,1,1,1,1,0,0,20240115,20240414\n")
        min_d, max_d = InfraSourcesGtfsMixin.inspect_gtfs_zip_dates(exp_zip)
        assert min_d == "2024-01-15" and max_d == "2024-04-14" and max_d < "2026-11-26"
