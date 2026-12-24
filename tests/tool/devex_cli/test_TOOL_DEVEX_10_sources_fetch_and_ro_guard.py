# tests/tool/devex_cli/test_TOOL_DEVEX_10_sources_fetch_and_ro_guard.py

import contextlib
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import Mock, patch

import pytest, yaml

from tests.base_test import BaseGeoETLTest
from tools.discover_sources import DiscoverSourcesTool
import tools.mixins.discover_sources.mixin_sources_fetch as fetch_mod
from tools.mixins.prepare_infra_sources.mixin_infra_sources_osm import InfraSourcesOsmMixin
from tools.mixins.prepare_infra_sources.mixin_infra_sources_status import InfraSourcesStatusMixin


class TestToolDevex10SourcesFetchAndRoGuard(BaseGeoETLTest):
    """[TOOL-DEVEX-10] [GLOBAL-ARC-32] [GLOBAL-ARC-31] [GLOBAL-ARC-27] Hermetic test for sources-fetch, :ro guard & latest drop."""

    def test_TOOL_DEVEX_10_sources_fetch_and_ro_guard(self) -> None:
        """[TOOL-DEVEX-10] [GLOBAL-ARC-32] [GLOBAL-ARC-31] [GLOBAL-ARC-27] Verify latest drop, :ro guard, atomic fetch, retries & CLI."""
        repo_root = Path(".").resolve()
        drops_root = self.tmp_path / "drops"

        # 1. InfraSourcesStatusMixin.resolve_latest_raw_drop_id
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-32\]"):
            InfraSourcesStatusMixin.resolve_latest_raw_drop_id(drops_root)
        drops_root.mkdir(parents=True, exist_ok=True)
        (drops_root / "notes").mkdir()
        (drops_root / "2026-02-30").mkdir()
        (drops_root / "2026-13-45").mkdir()
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-10\]"):
            InfraSourcesStatusMixin.resolve_latest_raw_drop_id(drops_root, rule_tag="[TOOL-DEVEX-10]")
        (drops_root / "2026-11-26").mkdir()
        (drops_root / "2026-12-02").mkdir()
        assert InfraSourcesStatusMixin.resolve_latest_raw_drop_id(drops_root) == "2026-12-02"
        assert InfraSourcesStatusMixin.resolve_latest_raw_drop_id(drops_root, drop_override="2026-11-26") == "2026-11-26"

        # 2. Prepare reference drop 2026-11-26 & online discovery_manifest.json in 2026-12-02
        ref_dir, tgt_dir = drops_root / "2026-11-26", drops_root / "2026-12-02"
        (ref_dir / "osm").mkdir(parents=True, exist_ok=True)
        (ref_dir / "gtfs" / "be").mkdir(parents=True, exist_ok=True)
        be_osm_bytes = b"OSM_BE_UNCHANGED_PAYLOAD" * 8
        fr_osm_bytes = b"OSM_FR_UPDATED_PAYLOAD" * 10
        be_gtfs_bytes = b"GTFS_BE_NEW_PAYLOAD" * 6
        be_osm_md5 = hashlib.md5(be_osm_bytes).hexdigest()
        fr_osm_md5 = hashlib.md5(fr_osm_bytes).hexdigest()
        be_gtfs_md5 = hashlib.md5(be_gtfs_bytes).hexdigest()
        be_gtfs_sha256 = hashlib.sha256(be_gtfs_bytes).hexdigest()
        (ref_dir / "osm" / "be_national__belgium-261124.osm.pbf").write_bytes(be_osm_bytes)
        (ref_dir / "osm" / "checksums.md5").write_text(f"{be_osm_md5}  be_national__belgium-261124.osm.pbf\n", encoding="utf-8")

        manifest_payload: Dict[str, Any] = {
            "schema_version": "sources_discovery_v1", "generated_at_utc": "2026-12-02T08:00:00Z", "mode": "online",
            "toi_slug": "benelux_fr_de", "active_countries": ["BE", "FR"], "target_bbox": [2.5, 49.5, 6.4, 51.5],
            "reference_drop_id": "2026-11-26", "target_drop_id": "2026-12-02", "catalog_path": "config/sources_catalog.yaml",
            "summary": {"osm_total": 2, "gtfs_total": 1, "unchanged": 1, "update_available": 1, "new": 1, "missing_in_catalog": 0, "unreachable_source": 0, "offline_skipped": 0, "overture_verdict": "SKIPPED"},
            "osm_sources": [
                {"source_key": "be_national", "country_iso2": "BE", "diff_status": "UNCHANGED", "target_rel_path": "osm/be_national__belgium-261124.osm.pbf", "upstream_url": "https://example.org/be.osm.pbf", "remote_size_bytes": len(be_osm_bytes), "remote_md5": be_osm_md5, "remote_sha256": None, "local_ref_file": "osm/be_national__belgium-261124.osm.pbf", "local_ref_size_bytes": len(be_osm_bytes), "local_ref_md5": be_osm_md5},
                {"source_key": "fr_npdc", "country_iso2": "FR", "diff_status": "UPDATE_AVAILABLE", "target_rel_path": "osm/fr_npdc__npdc-261202.osm.pbf", "upstream_url": "https://example.org/fr.osm.pbf", "remote_size_bytes": len(fr_osm_bytes), "remote_md5": fr_osm_md5, "remote_sha256": None, "local_ref_file": None, "local_ref_size_bytes": None, "local_ref_md5": None},
            ],
            "osm_excluded_out_of_bbox": [],
            "gtfs_sources": [
                {"source_key": "be_gtfs", "country_iso2": "BE", "diff_status": "NEW", "target_rel_path": "gtfs/be/be_gtfs__be-gtfs.zip", "upstream_url": "https://example.org/be-gtfs.zip", "remote_size_bytes": len(be_gtfs_bytes), "remote_md5": be_gtfs_md5, "remote_sha256": be_gtfs_sha256, "local_ref_file": None, "local_ref_size_bytes": None, "local_ref_md5": None},
            ],
            "missing_in_catalog_local_files": [],
            "overture_preflight": {"baseline_release": None, "target_release": "latest", "dataset": "brussels", "verdict": "SKIPPED", "note": "skipped"},
        }
        DiscoverSourcesTool.write_discovery_manifest_atomic(tgt_dir, manifest_payload)
        cfg = dict(self.config)
        cfg["global.infra_raw_drops_dir"], cfg["global.active_infra_drop"] = drops_root.as_posix(), "2026-11-26"
        tool = DiscoverSourcesTool(root_dir=repo_root, config=cfg)

        # 3. :ro write guard on discover_sources (0 HTTP calls) and fetch_sources_from_manifest (dry_run=False vs True)
        ro_calls: List[str] = []
        erofs = OSError(errno.EROFS, "Read-only file system")
        with patch.object(Path, "write_bytes", side_effect=erofs):
            with pytest.raises(PermissionError, match=r"\[TOOL-DEVEX-10\]"):
                tool.discover_sources(toi_override="benelux_fr_de", ref_drop="2026-11-26", target_drop="2026-12-02", offline=False, skip_overture=True, http_get=lambda u, _t: ro_calls.append(u), http_head=lambda u, _t: ro_calls.append(u))
            assert len(ro_calls) == 0
            with pytest.raises(PermissionError, match=r"\[TOOL-DEVEX-10\]"):
                tool.fetch_sources_from_manifest(cfg, repo_root, target_drop="2026-12-02", dry_run=False)
            dry_res = tool.fetch_sources_from_manifest(cfg, repo_root, target_drop="2026-12-02", dry_run=True)
            assert dry_res["dry_run"] is True and dry_res["counts"]["PLANNED_COPY_LOCAL"] == 1 and dry_res["counts"]["PLANNED_DOWNLOAD"] == 2

        # 4. Fail-Fast manifest preconditions (offline, unreachable_source, invalid --only, unknown --keys)
        bad_dir = drops_root / "2026-11-20"
        DiscoverSourcesTool.write_discovery_manifest_atomic(bad_dir, {**manifest_payload, "target_drop_id": "2026-11-20", "mode": "offline"})
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-10\]"):
            tool.fetch_sources_from_manifest(cfg, repo_root, target_drop="2026-11-20")
        DiscoverSourcesTool.write_discovery_manifest_atomic(bad_dir, {**manifest_payload, "target_drop_id": "2026-11-20", "summary": {**manifest_payload["summary"], "unreachable_source": 1}})
        with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-10\]"):
            tool.fetch_sources_from_manifest(cfg, repo_root, target_drop="2026-11-20")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-10\]"):
            tool.fetch_sources_from_manifest(cfg, repo_root, target_drop="2026-12-02", only="invalid")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-10\]"):
            tool.fetch_sources_from_manifest(cfg, repo_root, target_drop="2026-12-02", keys="unknown_key")

        # 5. Immediate Fail-Fast on HTTP 404 (0 retries, 0 .tmp.*), MD5/SHA-256 mismatch rejection
        err_calls: List[str] = []
        fail_404 = lambda u, _t: SimpleNamespace(status_code=404, iter_content=lambda chunk_size=1: [b""], close=lambda: None) if (err_calls.__iadd__([u]) or True) else None
        with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-10\].*Non-retryable HTTP 404"):
            tool.fetch_sources_from_manifest(cfg, repo_root, target_drop="2026-12-02", keys="fr_npdc", http_get=fail_404)
        assert len(err_calls) == 1 and not list((tgt_dir / "osm").glob("*.tmp.*"))
        bad_md5_get = lambda _u, _t: SimpleNamespace(status_code=200, iter_content=lambda chunk_size=1: [b"X" * len(fr_osm_bytes)], close=lambda: None)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-10\].*MD5 mismatch"):
            tool.fetch_sources_from_manifest(cfg, repo_root, target_drop="2026-12-02", keys="fr_npdc", http_get=bad_md5_get)
        assert not (tgt_dir / "osm" / "fr_npdc__npdc-261202.osm.pbf").exists() and not list((tgt_dir / "osm").glob("*.tmp.*"))
        bad_sha_src = {**manifest_payload["gtfs_sources"][0], "remote_md5": None, "remote_sha256": "0" * 64}
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-10\].*SHA-256 mismatch"):
            tool._transfer_source_atomic(bad_sha_src, tgt_dir / "gtfs" / "be" / "be_gtfs__be-gtfs.zip", None, "DOWNLOADED", timeout_sec=30.0, user_agent="geo-etl-test-ua", http_get=lambda _u, _t: SimpleNamespace(status_code=200, iter_content=lambda chunk_size=1: [be_gtfs_bytes], close=lambda: None))
        assert not (tgt_dir / "gtfs" / "be" / "be_gtfs__be-gtfs.zip").exists()

        # 6. Full atomic fetch: UNCHANGED local copy, 2x503->200 retry, requests.get User-Agent check, checksums.md5 & checklist
        fr_attempts = {"n": 0}
        captured_ua: List[str] = []
        catalog_ua = str(tool.load_sources_catalog(cfg, root_dir=repo_root)["http"]["user_agent"])
        assert "1.62" not in catalog_ua and catalog_ua.startswith("geo-etl-sources-discovery/ssot")

        def _fake_requests_get(url: str, **kwargs: Any) -> Any:
            captured_ua.append(str(kwargs["headers"]["User-Agent"]))
            if url.endswith("fr.osm.pbf"):
                fr_attempts["n"] += 1
                if fr_attempts["n"] < 3:
                    return SimpleNamespace(status_code=503, iter_content=lambda chunk_size=1: [], close=lambda: None)
                return SimpleNamespace(status_code=200, iter_content=lambda chunk_size=1: [fr_osm_bytes[:50], fr_osm_bytes[50:]], close=lambda: None)
            return SimpleNamespace(status_code=200, iter_content=lambda chunk_size=1: [be_gtfs_bytes], close=lambda: None)

        orig_monotonic, orig_sleep, mock_sleep = time.monotonic, time.sleep, Mock()
        with patch("requests.get", side_effect=_fake_requests_get), patch.object(fetch_mod, "time", SimpleNamespace(monotonic=orig_monotonic, sleep=mock_sleep)):
            assert time.sleep is orig_sleep and fetch_mod.time is not time
            res1 = tool.fetch_sources_from_manifest(cfg, repo_root, target_drop=None)
        assert res1["target_drop_id"] == "2026-12-02" and fr_attempts["n"] == 3 and mock_sleep.call_count == 2
        assert captured_ua and all(ua == catalog_ua for ua in captured_ua)
        assert res1["counts"]["COPIED_LOCAL"] == 1 and res1["counts"]["DOWNLOADED"] == 2
        assert (tgt_dir / "osm" / "be_national__belgium-261124.osm.pbf").read_bytes() == be_osm_bytes
        assert (tgt_dir / "osm" / "fr_npdc__npdc-261202.osm.pbf").read_bytes() == fr_osm_bytes
        assert (tgt_dir / "gtfs" / "be" / "be_gtfs__be-gtfs.zip").read_bytes() == be_gtfs_bytes
        validated = InfraSourcesOsmMixin.validate_drop_naming(tgt_dir)
        assert [k for k, _ in validated["osm"]] == ["be_national", "fr_npdc"] and [k for k, _ in validated["gtfs"]] == ["be_gtfs"]
        md5_lines = (tgt_dir / "osm" / "checksums.md5").read_text(encoding="utf-8").splitlines()
        assert md5_lines == [f"{be_osm_md5}  be_national__belgium-261124.osm.pbf", f"{fr_osm_md5}  fr_npdc__npdc-261202.osm.pbf"]
        m_after = json.loads((tgt_dir / "manifests" / "discovery_manifest.json").read_text(encoding="utf-8"))
        assert m_after["summary"]["fetched"] == 3 and m_after["osm_sources"][0]["origin_diff_status"] == "UNCHANGED" and m_after["osm_sources"][0]["diff_status"] == "FETCHED"
        chk_txt = (tgt_dir / "manifests" / "discovery_checklist.md").read_text(encoding="utf-8")
        assert "| [x] | `be_national`" in chk_txt and "| [x] | `fr_npdc`" in chk_txt and "| [x] | `be_gtfs`" in chk_txt
        assert "make sources-fetch target_drop=2026-12-02" in chk_txt and "prune" not in chk_txt.lower()

        # 7. Idempotence (ALREADY_FETCHED, 0 HTTP) + --only/--keys/--force + execute() console + CLI/Makefile dry-runs
        idemp_calls: List[str] = []
        res2 = tool.fetch_sources_from_manifest(cfg, repo_root, target_drop="2026-12-02", http_get=lambda u, _t: idemp_calls.append(u))
        assert len(idemp_calls) == 0 and res2["counts"]["ALREADY_FETCHED"] == 3
        assert "| [x] | `be_gtfs` | `BE` | `ALREADY_FETCHED`" in (tgt_dir / "manifests" / "discovery_checklist.md").read_text(encoding="utf-8")
        force_calls: List[str] = []
        force_get = lambda u, _t: SimpleNamespace(status_code=200, iter_content=lambda chunk_size=1: [be_gtfs_bytes], close=lambda: None) if (force_calls.__iadd__([u]) or True) else None
        res3 = tool.fetch_sources_from_manifest(cfg, repo_root, target_drop="2026-12-02", only="gtfs", keys="be_gtfs", force=True, http_get=force_get)
        assert len(force_calls) == 1 and res3["counts"]["DOWNLOADED"] == 1
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert tool.execute(fetch=True, drop="2026-12-02", dry_run=True) == 0
        assert "=== SOURCES FETCH (2026-12-02, dry_run=True) ===" in buf.getvalue()
        no_pypath = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        cli_help = subprocess.run([sys.executable, "tools/discover_sources.py", "--help"], cwd=str(repo_root), env=no_pypath, capture_output=True, text=True)
        assert cli_help.returncode == 0 and all(f in cli_help.stdout for f in ("--fetch", "--only", "--keys", "--force", "--dry-run"))
        mk = lambda *a: subprocess.run(["make", "-n", "sources-fetch", *a], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "--fetch" in mk() and "--target-drop" not in mk()
        assert r'--target-drop \"2026-12-02\"' in mk("drop=2026-12-02")
        assert r'--target-drop \"2026-12-03\"' in mk("target_drop=2026-12-03", "drop=2026-11-26")
        out_f0 = mk("force=0", "dry_run=0")
        assert "--force" not in out_f0 and "--dry-run" not in out_f0
        out_f1 = mk("force=1", "dry_run=1", "only=osm", "keys=be_national")
        assert all(tok in out_f1 for tok in ("--force", "--dry-run", r'--only \"osm\"', r'--keys \"be_national\"'))

        # 8. Fail-Fast http.timeout_sec (>0 non-bool) & http.user_agent (non-empty str) in load_sources_catalog & fetch
        base_cat: Dict[str, Any] = {"gtfs_sources": [], "osm_geofabrik": {}, "overture": {}}
        for idx_bad, bad_http in enumerate((
            {"timeout_sec": 0, "user_agent": "ua"}, {"timeout_sec": -5.0, "user_agent": "ua"},
            {"timeout_sec": True, "user_agent": "ua"}, {"timeout_sec": None, "user_agent": "ua"},
            {"timeout_sec": 10.0, "user_agent": "   "}, {"timeout_sec": 10.0, "user_agent": None},
        )):
            bad_cat_p = self.tmp_path / f"bad_cat_{idx_bad}.yaml"
            bad_cat_p.write_text(yaml.safe_dump({**base_cat, "http": bad_http}), encoding="utf-8")
            bad_cfg = {**cfg, "global.sources_catalog_yaml": bad_cat_p.as_posix()}
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-10\].*\[GLOBAL-ARC-25\]"):
                DiscoverSourcesTool.load_sources_catalog(bad_cfg, root_dir=repo_root)
            if idx_bad == 0:
                with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-10\].*\[GLOBAL-ARC-25\]"):
                    tool.fetch_sources_from_manifest(bad_cfg, repo_root, target_drop="2026-12-02", dry_run=True)
