# tests/tool/devex_cli/test_TOOL_DEVEX_03_datalake_build_and_status.py

import contextlib
import io
import os
from pathlib import Path
import shutil
import struct
import subprocess
from typing import Any, Dict
from unittest.mock import patch
import zipfile
import zlib
import pytest

from core.logic_infra_audit_drop import InfraAuditDropProcessor
from core.utils.config.infra_prepared_resolver import (
    load_infra_prepared_manifest,
    resolve_active_infra_prepared_dir,
    resolve_infra_prepared_gtfs_source_path,
    resolve_infra_prepared_osm_pbf,
)
from tests.base_test import BaseGeoETLTest
from tools.mixins.prepare_infra_sources.mixin_infra_sources_osm import InfraSourcesOsmMixin
from tools.mixins.prepare_infra_sources.mixin_infra_sources_status import InfraSourcesStatusMixin
from tools.prepare_infra_sources import PrepareInfraSourcesTool


class TestToolDevex03DatalakeBuildAndStatus(BaseGeoETLTest):
    """[TOOL-DEVEX-03] [GLOBAL-ARC-32] Validates Bronze->Silver Data Lake compiler, OSMHeader BBOX, GTFS dedup, resolver & status CLI."""

    def test_TOOL_DEVEX_03_datalake_build_and_status(self) -> None:
        sb = self.tmp_path / "dl_sb"
        drop_id = "2026-11-26"
        drop_dir = sb / "in/drops" / drop_id
        (drop_dir / "osm").mkdir(parents=True, exist_ok=True)
        (drop_dir / "gtfs/be").mkdir(parents=True, exist_ok=True)
        (drop_dir / "gtfs/fr").mkdir(parents=True, exist_ok=True)
        (drop_dir / "gtfs/nl").mkdir(parents=True, exist_ok=True)

        # Build minimal valid OSMHeader PBFs (1 inside DL_BBOX, 1 outside DL_BBOX like Alsace)
        for fname, (left, right, top, bottom) in (
            ("be_national__belgium.osm.pbf", (2.5, 6.4, 51.5, 49.5)),
            ("fr_alsace__alsace.osm.pbf", (7.1, 8.2, 49.0, 47.4)),
        ):
            bbox_pb = bytearray()
            for fn, deg in ((1, left), (2, right), (3, top), (4, bottom)):
                n = int(round(deg * 1e9))
                zz = (n << 1) ^ (n >> 63)
                bbox_pb.append((fn << 3) | 0)
                while zz > 0x7F:
                    bbox_pb.append((zz & 0x7F) | 0x80)
                    zz >>= 7
                bbox_pb.append(zz)
            hdr_blk = bytes([0x0A, len(bbox_pb)]) + bytes(bbox_pb)
            z_blk = zlib.compress(hdr_blk)
            blob = bytes([0x1A, len(z_blk)]) + z_blk
            b_hdr = b"\x0a\x09OSMHeader\x18" + bytes([len(blob)])
            (drop_dir / "osm" / fname).write_bytes(struct.pack(">I", len(b_hdr)) + b_hdr + blob)

        assert InfraSourcesOsmMixin.compute_bbox_overlap_ratio(InfraSourcesOsmMixin.read_osm_pbf_bbox(drop_dir / "osm/be_national__belgium.osm.pbf"), [1.8, 49.3, 6.95, 51.8]) == 1.0
        assert InfraSourcesOsmMixin.compute_bbox_overlap_ratio(InfraSourcesOsmMixin.read_osm_pbf_bbox(drop_dir / "osm/fr_alsace__alsace.osm.pbf"), [1.8, 49.3, 6.95, 51.8]) == 0.0

        # Create synthetic GTFS zips: be_gtfs (6,451,12,5 + shapes), grand_est (SNCF + STAN), ovapi_nl (DELIJN + IFF:NMBS + GVB), sncf_ter_legacy (expired 2024)
        with zipfile.ZipFile(drop_dir / "gtfs/be/be_gtfs__be.zip", "w") as zf:
            zf.writestr("agency.txt", "agency_id,agency_name\n6,STIB\n451,TEC\n12,DeLijn\n5,SNCB\n3,Eurostar\n")
            zf.writestr("routes.txt", "route_id,agency_id,route_type\nR6,6,3\nR451,451,3\nR12,12,3\nR5,5,2\nR3,3,2\n")
            zf.writestr("trips.txt", "route_id,service_id,trip_id,shape_id\nR6,S1,T6,SH6\nR451,S1,T451,SH451\nR12,S1,T12,SH12\nR5,S1,T5,SH5\nR3,S1,T3,SH3\n")
            zf.writestr("stop_times.txt", "trip_id,stop_id,stop_sequence\nT6,P6,1\nT451,P451,1\nT12,P12,1\nT5,P5,1\nT3,P3,1\n")
            zf.writestr("stops.txt", "stop_id,stop_name,stop_lat,stop_lon,parent_station\nP6,S6,50.8,4.3,PAR6\nPAR6,Parent6,50.8,4.3,\nP451,S451,50.5,4.4,\nP12,S12,51.0,4.4,\nP5,S5,50.8,4.35,\nP3,S3,50.8,4.35,\n")
            zf.writestr("calendar.txt", "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nS1,1,1,1,1,1,0,0,20261126,20261215\n")
            zf.writestr("shapes.txt", "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\nSH6,50.8,4.3,1\nSH5,50.8,4.35,1\nSH3,50.8,4.35,1\n")
        with zipfile.ZipFile(drop_dir / "gtfs/fr/grand_est__ge.zip", "w") as zf:
            zf.writestr("agency.txt", "\ufeffagency_id,agency_name\nSNCF,SNCF\nSTAN,STAN\n")
            zf.writestr("routes.txt", "route_id,agency_id,route_type\nRS,SNCF,2\nRT,STAN,3\n")
            zf.writestr("trips.txt", "route_id,service_id,trip_id\nRS,S1,TS\nRT,S1,TT\n")
            zf.writestr("stop_times.txt", "trip_id,stop_id,stop_sequence\nTS,PS,1\nTT,PT,1\n")
            zf.writestr("stops.txt", "stop_id,stop_name,stop_lat,stop_lon\nPS,SncfStop,49.5,6.0\nPT,StanStop,49.5,6.1\n")
            zf.writestr("calendar.txt", "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nS1,1,1,1,1,1,0,0,20261126,20261215\n")
        with zipfile.ZipFile(drop_dir / "gtfs/nl/ovapi_nl__nl.zip", "w") as zf:
            zf.writestr("agency.txt", "agency_id,agency_name\nDELIJN,DeLijn\nIFF:NMBS,NMBS\nGVB,GVB\n")
            zf.writestr("routes.txt", "route_id,agency_id,route_type\nRD,DELIJN,3\nRN,IFF:NMBS,2\nRG,GVB,3\n")
            zf.writestr("trips.txt", "route_id,service_id,trip_id\nRD,S1,TD\nRN,S1,TN\nRG,S1,TG\n")
            zf.writestr("stop_times.txt", "trip_id,stop_id,stop_sequence\nTD,PD,1\nTN,PN,1\nTG,PG,1\n")
            zf.writestr("stops.txt", "stop_id,stop_name,stop_lat,stop_lon\nPD,D,51.0,4.5\nPN,N,51.0,4.5\nPG,G,51.2,5.6\n")
            zf.writestr("calendar.txt", "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nS1,1,1,1,1,1,0,0,20261126,20261215\n")
        with zipfile.ZipFile(drop_dir / "gtfs/fr/sncf_ter_legacy__old.zip", "w") as zf:
            zf.writestr("calendar.txt", "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nS1,1,1,1,1,1,0,0,20240115,20240414\n")

        # 1) Reject non-ASCII / missing-prefix filenames
        bad_drop = sb / "in/drops/bad"
        (bad_drop / "osm").mkdir(parents=True)
        (bad_drop / "gtfs").mkdir(parents=True)
        (bad_drop / "osm/noprefix.osm.pbf").write_bytes(b"x")
        with pytest.raises(ValueError, match="GLOBAL-ARC-32"):
            InfraSourcesOsmMixin.validate_drop_naming(bad_drop)

        # 2) Build prepared infra sources (mocking osmium binary via shutil.which + subprocess.run)
        cfg: Dict[str, Any] = dict(self.config)
        cfg["global.infra_raw_drops_dir"] = (sb / "in/drops").as_posix()
        cfg["global.infra_prepared_dir"] = (sb / "infra/prepared").as_posix()
        cfg["global.active_infra_drop"] = drop_id
        cfg["engine.temp_dir"] = (sb / "tmp").as_posix()

        fake_osmium = lambda cmd, **kw: (  # noqa: E731
            Path(cmd[cmd.index("-o") + 1]).write_bytes(b"MERGED_PREPARED_PBF_PAYLOAD"),
            subprocess.CompletedProcess(cmd, 0, stdout="", stderr=""),
        )[1]

        tool = PrepareInfraSourcesTool(root_dir=sb, config=cfg)
        with patch("tools.mixins.prepare_infra_sources.mixin_infra_sources_osm.shutil.which", return_value="/usr/bin/osmium"), \
             patch("tools.mixins.prepare_infra_sources.mixin_infra_sources_osm.subprocess.run", side_effect=fake_osmium):
            m1 = tool.prepare_sources(drop_id=drop_id, force=False)
            m2 = tool.prepare_sources(drop_id=drop_id, force=False)

        assert m1["schema_version"] == "infra_prepared_v1" and m1["stats"]["osm_status"] == "rebuilt" and m1["stats"]["gtfs_status"] == "rebuilt"
        assert m2["stats"]["osm_status"] == "skipped_idempotent" and m2["stats"]["gtfs_status"] == "skipped_idempotent"
        assert os.readlink(sb / "infra/prepared/active") == drop_id
        assert (sb / "infra/prepared" / drop_id / "benelux_fr_de__osm.osm.pbf.sha256").is_file()
        excl_map = {e["source_key"]: e["reason"] for e in m1["excluded_sources"]}
        assert excl_map == {"fr_alsace": "EXCLUDED_OUT_OF_BBOX", "sncf_ter_legacy": "EXCLUDED_EXPIRED"}

        # Verify be_gtfs split (including parent_station & SNCB shapes.txt) and grand_est/ovapi_nl deduplication
        norm_root = sb / "infra/prepared" / drop_id / "gtfs_normalized"
        assert {"stib", "tec", "delijn", "sncb", "grand_est", "ovapi_nl"} == {p.name for p in norm_root.iterdir() if p.is_dir()}
        assert "PAR6" in (norm_root / "stib/stops.txt").read_text(encoding="utf-8")
        assert "SH5" in (norm_root / "sncb/shapes.txt").read_text(encoding="utf-8")
        assert "SNCF" not in (norm_root / "grand_est/agency.txt").read_text(encoding="utf-8")
        assert "DELIJN" not in (norm_root / "ovapi_nl/agency.txt").read_text(encoding="utf-8")
        assert "IFF:NMBS" not in (norm_root / "ovapi_nl/agency.txt").read_text(encoding="utf-8")

        # 3) Dual resolver (legacy vs prepared) & status ASCII output + Makefile dry-run
        assert resolve_active_infra_prepared_dir(cfg) == (sb / "infra/prepared" / drop_id)
        assert load_infra_prepared_manifest(cfg) is not None
        legacy_pbf = sb / "in/osm/belgium.osm.pbf"
        assert resolve_infra_prepared_osm_pbf(cfg, "be_national", [{"pbf_filename": "belgium.osm.pbf"}], legacy_pbf) == [legacy_pbf]
        assert resolve_infra_prepared_osm_pbf(cfg, "benelux_fr_de__osm", [{"pbf_filename": "benelux_fr_de__osm.osm.pbf"}], legacy_pbf) == [sb / "infra/prepared" / drop_id / "benelux_fr_de__osm.osm.pbf"]
        leg_gtfs = sb / "in/gtfs_legacy"
        (leg_gtfs / "20261002/stib").mkdir(parents=True)
        assert resolve_infra_prepared_gtfs_source_path(cfg, leg_gtfs, "20261002", "stib") == (leg_gtfs / "20261002/stib")
        assert resolve_infra_prepared_gtfs_source_path(cfg, leg_gtfs, drop_id, "grand_est") == (norm_root / "grand_est")
        status_txt = tool.status_sources(drop_id=drop_id)
        assert "INFRA PREPARED SOURCES STATUS" in status_txt and drop_id in status_txt and "infra_prepared_v1" in status_txt

        repo_root = Path(__file__).resolve().parents[3]
        mk_out = subprocess.run(["make", "-n", "infra-prepare", "force=0"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "tools/prepare_infra_sources.py --build" in mk_out and "--force" not in mk_out and "--drop" not in mk_out
        mk_audit = subprocess.run(["make", "-n", "infra-audit"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "tools/prepare_infra_sources.py --audit" in mk_audit and "--drop" not in mk_audit

        # 4) Auto-resolution of latest YYYY-MM-DD raw drop (prepare_sources, execute, audit_sources) & Stage 00 pinning invariance
        drops_root = sb / "in/drops"
        latest_drop = "2026-12-03"
        shutil.copytree(drop_dir, drops_root / latest_drop)
        (drops_root / "2026-02-30").mkdir()
        (drops_root / "2026-12-31").write_text("not_a_dir", encoding="utf-8")

        assert InfraSourcesStatusMixin.resolve_latest_raw_drop_id(drops_root) == latest_drop
        assert InfraSourcesStatusMixin.resolve_latest_raw_drop_id(drops_root, drop_override=f" {drop_id} ") == drop_id
        empty_drops = sb / "in/drops_empty"
        (empty_drops / "bad").mkdir(parents=True)
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-32\]"):
            InfraSourcesStatusMixin.resolve_latest_raw_drop_id(empty_drops)
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-32\]"):
            InfraSourcesStatusMixin.resolve_latest_raw_drop_id(sb / "in/drops_missing")

        with patch("tools.mixins.prepare_infra_sources.mixin_infra_sources_osm.shutil.which", return_value="/usr/bin/osmium"), \
             patch("tools.mixins.prepare_infra_sources.mixin_infra_sources_osm.subprocess.run", side_effect=fake_osmium):
            m_auto = tool.prepare_sources(drop_id=None, force=False)
            assert m_auto["drop_id"] == latest_drop and os.readlink(sb / "infra/prepared/active") == latest_drop
            buf = io.StringIO()
            with patch.object(tool, "status_sources", wraps=tool.status_sources) as spy_status, contextlib.redirect_stdout(buf):
                rc = tool.execute(build=True, drop=None)
            assert rc == 0
            spy_status.assert_called_once_with(drop_id=latest_drop)
            assert f"INFRA PREPARED SOURCES STATUS ({latest_drop})" in buf.getvalue()

        audit_cfg: Dict[str, Any] = dict(cfg)
        audit_cfg["global.gtfs_patched_base_dir"] = (sb / "infra/gtfs_patched").as_posix()
        audit_cfg["global.transit_baseline_dir"] = (sb / "infra/transit_baseline").as_posix()
        audit_cfg["global.valhalla_tiles_base_dir"] = (sb / "infra/valhalla_tiles").as_posix()
        audit_cfg["global.valhalla_cache_dir"] = (sb / "infra/valhalla_cache").as_posix()
        audit_cfg["global.infra_manifest_path"] = (sb / "infra/infra_manifest.json").as_posix()
        audit_tool = PrepareInfraSourcesTool(root_dir=sb, config=audit_cfg)
        assert audit_tool.audit_sources(drop_id=None, profile_id="benelux_fr_de__gtfs_peak")["drop_id"] == latest_drop
        assert audit_tool.audit_sources(drop_id=drop_id, profile_id="benelux_fr_de__gtfs_peak")["drop_id"] == drop_id
        assert InfraAuditDropProcessor(self.db, config=audit_cfg).run_audit_drop(profile_override="benelux_fr_de__gtfs_peak")["drop_id"] == drop_id
