# tests/tool/devex_cli/test_TOOL_DEVEX_10_sources_discovery_gtfs_osm.py

import contextlib
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import patch

import pytest

from tests.base_test import BaseGeoETLTest
from tools.base_tool import BaseCLITool
from tools.discover_sources import DiscoverSourcesTool
from tools.mixins.prepare_infra_sources.mixin_infra_sources_osm import InfraSourcesOsmMixin


class TestToolDevex10SourcesDiscoveryGtfsOsm(BaseGeoETLTest):
    """[TOOL-DEVEX-10] [GLOBAL-ARC-32] Hermetic test for sources catalog, GTFS/OSM resolvers, 6-status diff & CLI."""

    def test_TOOL_DEVEX_10_sources_discovery_gtfs_osm(self) -> None:
        """[TOOL-DEVEX-10] [GLOBAL-ARC-32] Validate catalog parity, 4 GTFS adapters, Geofabrik BBOX, OSM=0 guard & CLI."""
        repo_root = Path(".").resolve()
        assert issubclass(DiscoverSourcesTool, BaseCLITool)

        # 1. Real catalog loading, 1:1 parity with gtfs_sources_cfg.csv & flat Geofabrik / FR API schema
        catalog = DiscoverSourcesTool.load_sources_catalog(self.config, root_dir=repo_root)
        assert catalog["document"]["schema_version"] == "sources_catalog_v1"
        cat_gtfs_keys = [str(e["source_key"]) for e in catalog["gtfs_sources"]]
        assert len(cat_gtfs_keys) == 10 and len(set(cat_gtfs_keys)) == 10
        csv_lines = [ln for ln in (repo_root / "config/csv/gtfs_sources_cfg.csv").read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        csv_raw_keys = {r["raw_source_key"].strip() for r in csv.DictReader(csv_lines) if r["enabled"].strip().lower() == "true"}
        assert set(cat_gtfs_keys) == csv_raw_keys
        assert {"belgium", "luxembourg"} <= set(catalog["osm_geofabrik"]["unitary_regions"].keys())
        assert {"france", "germany", "netherlands"} <= set(catalog["osm_geofabrik"]["split_parent_regions"].keys())

        # 2. Build hermetic fake HTTP GET/HEAD fixtures faithful to live index-v1.json & transport.data.gouv.fr
        http_calls: List[str] = []
        be_md5, nl_md5, lu_md5 = "11111111111111111111111111111111", "22222222222222222222222222222222", "33333333333333333333333333333333"
        osm_be_md5, osm_npdc_md5 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
        osm_nrw_md5, osm_lim_md5 = "cccccccccccccccccccccccccccccccc", "dddddddddddddddddddddddddddddddd"

        geofabrik_index = {
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "properties": {"id": "belgium", "parent": "europe", "urls": {"pbf": "https://download.geofabrik.de/europe/belgium-latest.osm.pbf"}}, "geometry": {"type": "Polygon", "coordinates": [[[2.5, 49.5], [6.4, 49.5], [6.4, 51.5], [2.5, 51.5], [2.5, 49.5]]]}},
                {"type": "Feature", "properties": {"id": "france", "parent": "europe", "urls": {"pbf": "https://download.geofabrik.de/europe/france-latest.osm.pbf"}}, "geometry": {"type": "Polygon", "coordinates": [[[-5.0, 42.0], [8.5, 42.0], [8.5, 51.2], [-5.0, 51.2], [-5.0, 42.0]]]}},
                {"type": "Feature", "properties": {"id": "nord-pas-de-calais", "parent": "france", "urls": {"pbf": "https://download.geofabrik.de/europe/france/nord-pas-de-calais-latest.osm.pbf"}}, "geometry": {"type": "Polygon", "coordinates": [[[1.6, 50.0], [4.2, 50.0], [4.2, 51.1], [1.6, 51.1], [1.6, 50.0]]]}},
                {"type": "Feature", "properties": {"id": "nordrhein-westfalen", "parent": "germany", "urls": {"pbf": "https://download.geofabrik.de/europe/germany/nordrhein-westfalen-latest.osm.pbf"}}, "geometry": {"type": "Polygon", "coordinates": [[[5.9, 50.3], [9.4, 50.3], [9.4, 52.5], [5.9, 52.5], [5.9, 50.3]]]}},
                {"type": "Feature", "properties": {"id": "limburg", "parent": "netherlands", "urls": {"pbf": "https://download.geofabrik.de/europe/netherlands/limburg-latest.osm.pbf"}}, "geometry": {"type": "Polygon", "coordinates": [[[5.5, 50.7], [6.2, 50.7], [6.2, 51.8], [5.5, 51.8], [5.5, 50.7]]]}},
                {"type": "Feature", "properties": {"id": "alsace", "parent": "france", "urls": {"pbf": "https://download.geofabrik.de/europe/france/alsace-latest.osm.pbf"}}, "geometry": {"type": "Polygon", "coordinates": [[[7.1, 47.4], [8.2, 47.4], [8.2, 49.0], [7.1, 49.0], [7.1, 47.4]]]}},
            ],
        }
        fr_datasets = [
            {"slug": "horaires-sncf", "resources": [{"id": "s1", "format": "GTFS", "is_available": True, "url": "https://transport.data.gouv.fr/resources/1/download", "original_url": "https://sncf.fr/Export_OpenData_SNCF_GTFS_NewTripId.zip", "filesize": 2048, "updated": "2026-12-01T10:00:00Z", "datagouv_id": "dg-sncf"}]},
            {"slug": "simouv-horaires-theoriques-format-gtfs-et-temps-reel-format-siri-transvilles-valenciennes", "resources": [
                {"id": "t_siri", "format": "SIRI", "is_available": True, "url": "https://tv.fr/siri.xml", "updated": "2026-12-02T12:00:00Z"},
                {"id": "t_rt", "format": "gtfs-rt", "is_available": True, "url": "https://tv.fr/rt.pb", "updated": "2026-12-02T12:05:00Z"},
                {"id": "t_gtfs", "format": "GTFS", "is_available": True, "url": "https://transport.data.gouv.fr/resources/2/download", "original_url": "https://tv.fr/google-transit.zip", "filesize": 1024, "updated": "2026-12-01T08:00:00Z"},
            ]},
            {"slug": "lot-gtfs-stibus", "resources": [{"id": "84240", "format": "GTFS", "is_available": True, "url": "https://transport.data.gouv.fr/resources/84240/download", "original_url": "https://stibus.fr/google-transit.zip", "filesize": 512, "updated": "2026-12-01T09:00:00Z"}]},
            {"slug": "offre-de-transports-reseau-dk-bus-de-la-communaute-urbaine-de-dunkerque-gtfs", "resources": [{"id": "dk1", "format": "GTFS", "is_available": True, "original_url": "https://dkbus.fr/gtfs-dkbus.zip", "filesize": 512, "updated": "2026-12-01T09:00:00Z"}]},
            {"slug": "agregat-des-reseaux-urbains-et-interurbains-en-region-grand-est", "resources": [{"id": "ge1", "format": "GTFS", "is_available": True, "url": "https://transport.data.gouv.fr/resources/83634/download", "original_url": "https://ge.fr/REGION_GRANDEST.gtfs.zip", "filesize": 512, "updated": "2026-12-01T09:00:00Z"}]},
        ]
        get_map: Dict[str, Any] = {
            "https://download.geofabrik.de/index-v1.json": SimpleNamespace(status_code=200, json=lambda: geofabrik_index, text=""),
            "https://download.geofabrik.de/europe/belgium-latest.osm.pbf.md5": SimpleNamespace(status_code=200, text=f"{osm_be_md5}  belgium-latest.osm.pbf\n"),
            "https://download.geofabrik.de/europe/france/nord-pas-de-calais-latest.osm.pbf.md5": SimpleNamespace(status_code=200, text=f"{osm_npdc_md5}  nord-pas-de-calais-261202.osm.pbf\n"),
            "https://download.geofabrik.de/europe/germany/nordrhein-westfalen-latest.osm.pbf.md5": SimpleNamespace(status_code=200, text=f"{osm_nrw_md5}  nordrhein-westfalen-261202.osm.pbf\n"),
            "https://download.geofabrik.de/europe/netherlands/limburg-latest.osm.pbf.md5": SimpleNamespace(status_code=200, text=f"{osm_lim_md5}  limburg-261202.osm.pbf\n"),
            "https://data.gtfs.be/belgium/gtfs/": SimpleNamespace(status_code=200, text='<a href="be-gtfs.zip">be-gtfs.zip</a><a href="be-gtfs.zip.md5">md5</a>'),
            "https://data.gtfs.be/belgium/gtfs/be-gtfs.zip.md5": SimpleNamespace(status_code=200, text=f"{be_md5}  be-gtfs.zip\n"),
            "https://data.public.lu/api/1/datasets/horaires-et-arrets-des-transport-publics-gtfs/": SimpleNamespace(status_code=200, json=lambda: {"resources": [{"id": "r1", "format": "gtfs", "url": "https://cdn.lu/gtfs-20261202.zip", "filesize": 4096, "last_modified": "2026-12-02T05:00:00Z", "checksum": {"type": "md5", "value": lu_md5}}]}),
            "http://gtfs.ovapi.nl/nl/": SimpleNamespace(status_code=200, text='<a href="gtfs-nl.zip">gtfs-nl.zip</a><a href="gtfs-nl.zip.md5">md5</a>'),
            "http://gtfs.ovapi.nl/nl/gtfs-nl.zip.md5": SimpleNamespace(status_code=200, text=f"{nl_md5}  gtfs-nl.zip\n"),
            "https://gtfs.de/en/feeds/de_full/": SimpleNamespace(status_code=200, text='<a href="https://download.gtfs.de/germany/free/latest.zip">Download</a>'),
            "https://transport.data.gouv.fr/api/datasets": SimpleNamespace(status_code=200, json=lambda: fr_datasets, text=""),
        }
        head_sizes = {
            "https://download.geofabrik.de/europe/belgium-latest.osm.pbf": "1000",
            "https://download.geofabrik.de/europe/france/nord-pas-de-calais-latest.osm.pbf": "2000",
            "https://download.geofabrik.de/europe/germany/nordrhein-westfalen-latest.osm.pbf": "3000",
            "https://download.geofabrik.de/europe/netherlands/limburg-latest.osm.pbf": "1500",
            "https://data.gtfs.be/belgium/gtfs/be-gtfs.zip": "100",
            "https://cdn.lu/gtfs-20261202.zip": "4096",
            "http://gtfs.ovapi.nl/nl/gtfs-nl.zip": "200",
            "https://download.gtfs.de/germany/free/latest.zip": "300",
            "https://transport.data.gouv.fr/resources/84240/download": "0",
        }
        head_redirects = {"https://download.geofabrik.de/europe/belgium-latest.osm.pbf": "https://download.geofabrik.de/europe/belgium/belgium-261124.osm.pbf"}
        fake_get = lambda url, _t: get_map[url] if (http_calls.__iadd__([f"GET:{url}"]) or True) else None
        fake_head = lambda url, _t: SimpleNamespace(
            status_code=200, url=head_redirects[url] if url in head_redirects else url,
            headers={"Content-Length": head_sizes[url] if url in head_sizes else "512", "ETag": '"e1"', "Last-Modified": "Wed, 02 Dec 2026 08:00:00 GMT"},
        ) if (http_calls.__iadd__([f"HEAD:{url}"]) or True) else None

        # 3. Create reference drop 2026-11-26 covering UNCHANGED, UPDATE_AVAILABLE, NEW & MISSING_IN_CATALOG
        drops_root = self.tmp_path / "drops"
        ref_drop = drops_root / "2026-11-26"
        (ref_drop / "osm").mkdir(parents=True, exist_ok=True)
        (ref_drop / "gtfs" / "be").mkdir(parents=True, exist_ok=True)
        (ref_drop / "gtfs" / "fr").mkdir(parents=True, exist_ok=True)
        (ref_drop / "osm" / "be_national__belgium-261124.osm.pbf").write_bytes(b"0" * 1000)
        (ref_drop / "osm" / "fr_nord_pas_de_calais__nord-pas-de-calais-261124.osm.pbf").write_bytes(b"1" * 1900)
        (ref_drop / "osm" / "fr_alsace__alsace-261124.osm.pbf").write_bytes(b"2" * 500)
        (ref_drop / "osm" / "checksums.md5").write_text(f"{osm_be_md5}  be_national__belgium-261124.osm.pbf\n99999999999999999999999999999999  fr_nord_pas_de_calais__nord-pas-de-calais-261124.osm.pbf\n", encoding="utf-8")
        (ref_drop / "gtfs" / "be" / "be_gtfs__be-gtfs.zip").write_bytes(b"x" * 100)
        (ref_drop / "gtfs" / "fr" / "sncf_ter_legacy__export-ter-gtfs-last.zip").write_bytes(b"y" * 50)

        cfg = dict(self.config)
        cfg["global.infra_raw_drops_dir"], cfg["global.active_infra_drop"] = drops_root.as_posix(), "2026-11-26"
        tool = DiscoverSourcesTool(root_dir=repo_root, config=cfg)

        # 4. Run online discovery & assert flat Geofabrik, dated HEAD priority, FR cache (1x GET) & direct original_url
        res = tool.discover_sources(toi_override="benelux_fr_de", ref_drop="2026-11-26", target_drop="2026-12-02", offline=False, skip_overture=True, http_get=fake_get, http_head=fake_head)
        assert res["schema_version"] == "sources_discovery_v1" and res["mode"] == "online"
        assert http_calls.count("GET:https://transport.data.gouv.fr/api/datasets") == 1
        osm_by_key = {r["source_key"]: r for r in res["osm_sources"]}
        assert set(osm_by_key.keys()) == {"be_national", "fr_nord_pas_de_calais", "de_nrw", "nl_limburg"}
        assert osm_by_key["be_national"]["target_rel_path"] == "osm/be_national__belgium-261124.osm.pbf"
        assert osm_by_key["be_national"]["diff_status"] == "UNCHANGED"
        assert osm_by_key["fr_nord_pas_de_calais"]["diff_status"] == "UPDATE_AVAILABLE"
        assert osm_by_key["de_nrw"]["diff_status"] == "NEW"
        assert any(e["source_key"] == "fr_alsace" and e["reason"] == "EXCLUDED_OUT_OF_BBOX" and e["overlap_ratio"] == 0.0 for e in res["osm_excluded_out_of_bbox"])

        gtfs_by_key = {r["source_key"]: r for r in res["gtfs_sources"]}
        assert gtfs_by_key["be_gtfs"]["remote_md5"] == be_md5 and gtfs_by_key["be_gtfs"]["diff_status"] == "UNCHANGED"
        assert gtfs_by_key["mobiliteit_lu"]["remote_md5"] == lu_md5 and gtfs_by_key["mobiliteit_lu"]["diff_status"] == "NEW"
        assert gtfs_by_key["delfi_de"]["upstream_url"].endswith("latest.zip")
        assert gtfs_by_key["transvilles"]["upstream_url"].endswith("google-transit.zip")
        assert gtfs_by_key["stibus"]["upstream_url"] == "https://stibus.fr/google-transit.zip" and gtfs_by_key["stibus"]["remote_size_bytes"] == 512
        assert gtfs_by_key["stibus"]["target_rel_path"] == "gtfs/fr/stibus__google-transit.zip"
        assert gtfs_by_key["ilevia"]["diff_status"] == "UNREACHABLE_SOURCE"

        missing_keys = {(m["kind"], m["source_key"]) for m in res["missing_in_catalog_local_files"]}
        assert ("gtfs", "sncf_ter_legacy") in missing_keys and ("osm", "fr_alsace") in missing_keys
        target_drop_dir = drops_root / "2026-12-02"
        manifest_path, checklist_path = target_drop_dir / "manifests" / "discovery_manifest.json", target_drop_dir / "manifests" / "discovery_checklist.md"
        assert manifest_path.is_file() and checklist_path.is_file()
        assert json.loads(manifest_path.read_text(encoding="utf-8"))["schema_version"] == "sources_discovery_v1"
        assert "MISSING_IN_CATALOG" in checklist_path.read_text(encoding="utf-8")

        # 5. Fail-Fast OSM=0 guard & dual console tables (OSM PBF + GTFS + Upstream URL)
        empty_get = lambda url, _t: SimpleNamespace(status_code=200, json=lambda: {"type": "FeatureCollection", "features": []}, text="") if url.endswith("index-v1.json") else get_map[url]
        with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-10\]"):
            tool.discover_sources(toi_override="benelux_fr_de", ref_drop="2026-11-26", target_drop="2026-12-02", offline=False, skip_overture=True, http_get=empty_get, http_head=fake_head)
        buf = io.StringIO()
        with patch.object(tool, "discover_sources", return_value=res), contextlib.redirect_stdout(buf):
            assert tool.execute(discover=True, toi="benelux_fr_de") == 0
        out = buf.getvalue()
        assert "=== OSM PBF (4) ===" in out and "=== GTFS (10) ===" in out and "Upstream URL" in out and "https://stibus.fr/google-transit.zip" in out

        # 6. Non-regression proof with InfraSourcesOsmMixin.validate_drop_naming()
        (target_drop_dir / "osm").mkdir(parents=True, exist_ok=True)
        (target_drop_dir / "gtfs" / "be").mkdir(parents=True, exist_ok=True)
        (target_drop_dir / "osm" / "be_national__belgium-261202.osm.pbf").write_bytes(b"pbf")
        (target_drop_dir / "osm" / "checksums.md5").write_text(f"{osm_be_md5}  be_national__belgium-261202.osm.pbf\n", encoding="utf-8")
        (target_drop_dir / "gtfs" / "be" / "be_gtfs__be-gtfs.zip").write_bytes(b"zip")
        validated = InfraSourcesOsmMixin.validate_drop_naming(target_drop_dir)
        assert [k for k, _ in validated["osm"]] == ["be_national"] and [k for k, _ in validated["gtfs"]] == ["be_gtfs"]

        # 7. Offline mode (0 HTTP calls) + CLI portability without PYTHONPATH + Makefile dry-runs
        http_calls.clear()
        off_res = tool.discover_sources(toi_override="benelux_fr_de", ref_drop="2026-11-26", target_drop="2026-12-03", offline=True, http_get=fake_get, http_head=fake_head)
        assert len(http_calls) == 0 and off_res["mode"] == "offline" and off_res["summary"]["osm_total"] == 14 and off_res["summary"]["gtfs_total"] == 10
        assert all(r["diff_status"] == "OFFLINE_SKIPPED" for r in (*off_res["osm_sources"], *off_res["gtfs_sources"]))
        no_pypath = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        cli_help = subprocess.run([sys.executable, "tools/discover_sources.py", "--help"], cwd=str(repo_root), env=no_pypath, capture_output=True, text=True)
        assert cli_help.returncode == 0 and "--discover" in cli_help.stdout and "--offline" in cli_help.stdout
        dry_off0 = subprocess.run(["make", "-n", "sources-discover", "offline=0"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        dry_off1 = subprocess.run(["make", "-n", "sources-discover", "offline=1"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "--offline" not in dry_off0 and "--offline" in dry_off1
