# tests/tool/devex_cli/test_TOOL_DEVEX_10_sources_fetch_stall_timeout.py

import contextlib
import hashlib
import io
import logging
import os
from pathlib import Path
import socket
import time
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List, Tuple
from unittest.mock import Mock, call, patch

import pytest

from tests.base_test import BaseGeoETLTest
from tools.discover_sources import DiscoverSourcesTool
import tools.mixins.discover_sources.mixin_sources_fetch as fetch_mod


class TestToolDevex10SourcesFetchStallTimeout(BaseGeoETLTest):
    """[TOOL-DEVEX-10] [GLOBAL-ARC-32] Hermetic test for chunk stall timeouts, orphan .tmp purge & progress logs."""

    def test_TOOL_DEVEX_10_sources_fetch_stall_timeout(self, caplog: pytest.LogCaptureFixture) -> None:
        """[TOOL-DEVEX-10] [GLOBAL-ARC-32] Verify strict tuple timeouts, stall retries, orphan purge & progress logs."""
        repo_root = Path(".").resolve()
        drops_root = self.tmp_path / "drops"
        tgt_dir = drops_root / "2026-12-04"
        osm_dir, gtfs_dir = tgt_dir / "osm", tgt_dir / "gtfs" / "be"
        osm_dir.mkdir(parents=True, exist_ok=True)
        gtfs_dir.mkdir(parents=True, exist_ok=True)

        pbf_bytes = b"NL_NOORD_BRABANT_PAYLOAD_" * 16
        gtfs_bytes = b"BE_GTFS_PAYLOAD_" * 12
        pbf_md5, gtfs_md5 = hashlib.md5(pbf_bytes).hexdigest(), hashlib.md5(gtfs_bytes).hexdigest()
        pbf_fname = "nl_noord_brabant__noord-brabant-261203.osm.pbf"
        manifest_payload: Dict[str, Any] = {
            "schema_version": "sources_discovery_v1", "generated_at_utc": "2026-12-04T08:00:00Z", "mode": "online",
            "toi_slug": "benelux_fr_de", "active_countries": ["NL", "BE"], "target_bbox": [2.5, 49.5, 6.4, 51.5],
            "reference_drop_id": "2026-11-26", "target_drop_id": "2026-12-04", "catalog_path": "config/sources_catalog.yaml",
            "summary": {"osm_total": 1, "gtfs_total": 1, "unchanged": 0, "update_available": 1, "new": 1, "missing_in_catalog": 0, "unreachable_source": 0, "offline_skipped": 0, "overture_verdict": "SKIPPED"},
            "osm_sources": [
                {"source_key": "nl_noord_brabant", "country_iso2": "NL", "diff_status": "UPDATE_AVAILABLE", "target_rel_path": f"osm/{pbf_fname}", "upstream_url": "https://example.org/nl.osm.pbf", "remote_size_bytes": len(pbf_bytes), "remote_md5": pbf_md5, "remote_sha256": None, "local_ref_file": None, "local_ref_size_bytes": None, "local_ref_md5": None},
            ],
            "osm_excluded_out_of_bbox": [],
            "gtfs_sources": [
                {"source_key": "be_gtfs", "country_iso2": "BE", "diff_status": "NEW", "target_rel_path": "gtfs/be/be_gtfs__be-gtfs.zip", "upstream_url": "https://example.org/be.zip", "remote_size_bytes": len(gtfs_bytes), "remote_md5": gtfs_md5, "remote_sha256": None, "local_ref_file": None, "local_ref_size_bytes": None, "local_ref_md5": None},
            ],
            "missing_in_catalog_local_files": [],
            "overture_preflight": {"baseline_release": None, "target_release": "latest", "dataset": "brussels", "verdict": "SKIPPED", "note": "skipped"},
        }
        DiscoverSourcesTool.write_discovery_manifest_atomic(tgt_dir, manifest_payload)
        cfg = dict(self.config)
        cfg["global.infra_raw_drops_dir"], cfg["global.active_infra_drop"] = drops_root.as_posix(), "2026-11-26"
        tool = DiscoverSourcesTool(root_dir=repo_root, config=cfg)

        # 1 & 2. Strict tuple timeout (connect <= 15s, read <= 45s) + orphan .tmp.* purge before write + sidecars
        orphan_pbf = osm_dir / f".{pbf_fname}.tmp.99999"
        orphan_md5 = osm_dir / ".checksums.md5.tmp.88888"
        orphan_pbf.write_bytes(b"STALE_PARTIAL_PBF")
        orphan_md5.write_text("stale\n", encoding="utf-8")
        fetch_timeouts: List[Any] = []
        sock_timeouts: List[float] = []

        def _make_sock_resp(payload: bytes) -> Any:
            sock = SimpleNamespace(settimeout=lambda v: sock_timeouts.append(float(v)))
            return SimpleNamespace(status_code=200, raw=SimpleNamespace(_connection=SimpleNamespace(sock=sock)), iter_content=lambda chunk_size=1: [payload], close=lambda: None)

        def _capture_get(url: str, **kwargs: Any) -> Any:
            fetch_timeouts.append(kwargs["timeout"])
            return _make_sock_resp(pbf_bytes if url.endswith("nl.osm.pbf") else gtfs_bytes)

        with patch("requests.get", side_effect=_capture_get):
            res = tool.fetch_sources_from_manifest(cfg, repo_root, target_drop="2026-12-04")
        assert res["counts"]["DOWNLOADED"] == 2 and not orphan_pbf.exists() and not orphan_md5.exists()
        assert fetch_timeouts == [(15.0, 45.0), (15.0, 45.0)] and sock_timeouts == [45.0, 45.0]
        assert not list(osm_dir.glob("*.tmp.*"))

        direct_timeouts: List[Any] = []
        direct_target = self.tmp_path / "direct_clamped.pbf"

        def _direct_get(_u: str, **kw: Any) -> Any:
            direct_timeouts.append(kw["timeout"])
            return _make_sock_resp(pbf_bytes)

        with patch("requests.get", side_effect=_direct_get):
            tool._transfer_source_atomic(manifest_payload["osm_sources"][0], direct_target, None, "DOWNLOADED", timeout_sec=120.0, user_agent="ua")
        assert direct_timeouts == [(15.0, 45.0)]

        sidecar_timeouts: List[Any] = []

        def _sidecar_get(url: str, **kwargs: Any) -> Any:
            sidecar_timeouts.append(kwargs["timeout"])
            if url.endswith("checksums.md5"):
                return SimpleNamespace(status_code=200, text=f"{gtfs_md5}  be.zip\n")
            if url.endswith(".md5"):
                return SimpleNamespace(status_code=200, text=f"{pbf_md5}  noord-brabant-261203.osm.pbf\n")
            return SimpleNamespace(status_code=200, text='<a href="be.zip">be</a><a href="checksums.md5">md5</a>')

        def _sidecar_head(u: str, **kw: Any) -> Any:
            sidecar_timeouts.append(kw["timeout"])
            return SimpleNamespace(status_code=200, url=u, headers={"Content-Length": "123"})

        with patch("requests.get", side_effect=_sidecar_get), patch("requests.head", side_effect=_sidecar_head):
            md5_hex, _, _ = tool.fetch_geofabrik_md5_sidecar("https://example.org/nl.osm.pbf.md5", timeout_sec=60.0, user_agent="ua")
            gtfs_rec = tool.resolve_gtfs_portal_entry({"source_key": "be_gtfs", "country_iso2": "BE", "adapter": "html_index", "portal_url": "https://example.org/idx/", "filename_regex": r"\.zip$", "checksum_sidecars": ["checksums.md5"]}, timeout_sec=60.0, user_agent="ua")
        assert md5_hex == pbf_md5 and gtfs_rec["remote_md5"] == gtfs_md5
        assert sidecar_timeouts == [(15.0, 45.0), (15.0, 45.0), (15.0, 45.0), (15.0, 45.0)]

        # 3. Mid-stream stall (socket.timeout + TimeoutError) -> purge .tmp.<pid> -> exponential backoff -> success
        orig_monotonic, orig_sleep = time.monotonic, time.sleep
        stall_target = self.tmp_path / "stall_retry.osm.pbf"
        stall_tmp = stall_target.parent / f".{stall_target.name}.tmp.{os.getpid()}"
        attempt_idx = {"n": 0}
        tmp_seen_on_1, tmp_clean_before_2, tmp_clean_before_3 = {"v": False}, {"v": False}, {"v": False}

        def _stall_chunks(n_att: int) -> Iterator[bytes]:
            if n_att == 1:
                yield pbf_bytes[:32]
                tmp_seen_on_1["v"] = stall_tmp.is_file()
                raise socket.timeout("stalled")
            if n_att == 2:
                yield pbf_bytes[:16]
                raise TimeoutError("read stall")
            yield pbf_bytes[:64]
            yield pbf_bytes[64:]

        def _stall_http_get(_u: str, _t: Tuple[float, float]) -> Any:
            attempt_idx["n"] += 1
            if attempt_idx["n"] == 2:
                tmp_clean_before_2["v"] = not list(stall_target.parent.glob(f".{stall_target.name}.tmp.*"))
            elif attempt_idx["n"] == 3:
                tmp_clean_before_3["v"] = not list(stall_target.parent.glob(f".{stall_target.name}.tmp.*"))
            cur = attempt_idx["n"]
            return SimpleNamespace(status_code=200, iter_content=lambda chunk_size=1: _stall_chunks(cur), close=lambda: None)

        mock_sleep = Mock()
        with patch.object(fetch_mod, "time", SimpleNamespace(monotonic=orig_monotonic, sleep=mock_sleep)):
            tx_retry = tool._transfer_source_atomic(manifest_payload["osm_sources"][0], stall_target, None, "DOWNLOADED", timeout_sec=(10.0, 30.0), user_agent="ua", http_get=_stall_http_get)
        assert attempt_idx["n"] == 3 and tmp_seen_on_1["v"] and tmp_clean_before_2["v"] and tmp_clean_before_3["v"]
        assert stall_target.read_bytes() == pbf_bytes and tx_retry["md5"] == pbf_md5
        assert not list(stall_target.parent.glob(f".{stall_target.name}.tmp.*"))
        assert mock_sleep.call_args_list == [call(0.5), call(1.0)]

        # 4. Inter-chunk wall-clock stall guard (now_ts - last_chunk_ts > r_to) -> TimeoutError -> retry -> success
        clock_target = self.tmp_path / "clock_stall.osm.pbf"
        clock_att = {"n": 0}
        mono_vals = iter([0.0, 1.0, 50.0, 100.0, 101.0, 102.0])

        def _clock_get(_u: str, _t: Tuple[float, float]) -> Any:
            clock_att["n"] += 1
            return SimpleNamespace(status_code=200, iter_content=lambda chunk_size=1: [pbf_bytes[:40], pbf_bytes[40:]], close=lambda: None)

        clock_sleep = Mock()
        with patch.object(fetch_mod, "time", SimpleNamespace(monotonic=lambda: next(mono_vals), sleep=clock_sleep)):
            assert time.monotonic is orig_monotonic and time.sleep is orig_sleep and fetch_mod.time is not time and isinstance(time.monotonic(), float)
            tx_clock = tool._transfer_source_atomic(manifest_payload["osm_sources"][0], clock_target, None, "DOWNLOADED", timeout_sec=(10.0, 30.0), user_agent="ua", http_get=_clock_get)
        assert clock_att["n"] == 2 and clock_sleep.call_args_list == [call(0.5)] and tx_clock["md5"] == pbf_md5
        assert not list(clock_target.parent.glob(f".{clock_target.name}.tmp.*"))

        # 5. Exhausted retries (3x socket.timeout) -> Fail-Fast RuntimeError [TOOL-DEVEX-10] + purge .tmp.<pid>
        fail_target = self.tmp_path / "exhausted_stall.osm.pbf"
        fail_att = {"n": 0}

        def _always_stall(_u: str, _t: Tuple[float, float]) -> Any:
            fail_att["n"] += 1
            def _gen() -> Iterator[bytes]:
                yield pbf_bytes[:20]
                raise socket.timeout("permanent stall")
            return SimpleNamespace(status_code=200, iter_content=lambda chunk_size=1: _gen(), close=lambda: None)

        fail_sleep = Mock()
        with patch.object(fetch_mod, "time", SimpleNamespace(monotonic=orig_monotonic, sleep=fail_sleep)), pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-10\]"):
            tool._transfer_source_atomic(manifest_payload["osm_sources"][0], fail_target, None, "DOWNLOADED", timeout_sec=(10.0, 30.0), user_agent="ua", http_get=_always_stall)
        assert fail_att["n"] == 3 and fail_sleep.call_args_list == [call(0.5), call(1.0)]
        assert not fail_target.exists() and not list(fail_target.parent.glob(f".{fail_target.name}.tmp.*"))

        # 6. Periodic progress logging (time >= 20s and volume threshold) via logger.info & stdout
        prog_target_t = self.tmp_path / "prog_time.osm.pbf"
        prog_target_v = self.tmp_path / "prog_vol.osm.pbf"
        mono_prog = iter([0.0, 21.0, 22.0, 0.0, 1.0, 2.0])
        buf = io.StringIO()
        with caplog.at_level(logging.INFO, logger=fetch_mod.__name__), contextlib.redirect_stdout(buf), patch.object(fetch_mod, "time", SimpleNamespace(monotonic=lambda: next(mono_prog), sleep=orig_sleep)):
            tool._transfer_source_atomic(manifest_payload["osm_sources"][0], prog_target_t, None, "DOWNLOADED", timeout_sec=(10.0, 30.0), user_agent="ua", http_get=lambda _u, _t: SimpleNamespace(status_code=200, iter_content=lambda chunk_size=1: [pbf_bytes[:80], pbf_bytes[80:]], close=lambda: None))
            with patch.object(fetch_mod, "_PROGRESS_LOG_BYTES", 50):
                tool._transfer_source_atomic(manifest_payload["osm_sources"][0], prog_target_v, None, "DOWNLOADED", timeout_sec=(10.0, 30.0), user_agent="ua", http_get=lambda _u, _t: SimpleNamespace(status_code=200, iter_content=lambda chunk_size=1: [pbf_bytes[:80], pbf_bytes[80:]], close=lambda: None))
        out_txt = buf.getvalue()
        info_msgs = [r.message for r in caplog.records if "[TOOL-DEVEX-10] Downloading 'nl_noord_brabant':" in r.message]
        assert len(info_msgs) >= 2 and all("MB (" in m and "MB/s" in m for m in info_msgs)
        assert out_txt.count("[TOOL-DEVEX-10] Downloading 'nl_noord_brabant':") >= 2
