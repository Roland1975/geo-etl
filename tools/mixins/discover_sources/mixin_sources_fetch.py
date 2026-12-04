# tools/mixins/discover_sources/mixin_sources_fetch.py

import contextlib, hashlib, http.client, json, logging, os, re, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple, Union

import requests
from urllib3.exceptions import HTTPError as Urllib3HTTPError

from tools.mixins.prepare_infra_sources.mixin_infra_sources_status import InfraSourcesStatusMixin

logger = logging.getLogger(__name__)
_MD5_LINE_RE = re.compile(r"^\s*([a-fA-F0-9]{32})\s+\*?(\S+)")
_COPY_CHUNK_BYTES, _HTTP_CHUNK_BYTES = 4 * 1024 * 1024, 1024 * 1024
_MAX_CONNECT_TIMEOUT_SEC, _MAX_READ_TIMEOUT_SEC = 15.0, 45.0
_PROGRESS_LOG_BYTES, _PROGRESS_LOG_SEC = 50 * 1024 * 1024, 20.0
_RETRY_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_RETRYABLE_NET_ERRORS = (requests.RequestException, TimeoutError, ConnectionError, http.client.HTTPException, Urllib3HTTPError)


class SourcesFetchMixin:
    """[TOOL-DEVEX-10] [GLOBAL-ARC-32] Atomic source fetching, :ro write guard, checksum validation & manifest sync."""

    @staticmethod
    def assert_drops_dir_writable(drops_dir: Path) -> None:
        probe: Optional[Path] = None
        try:
            drops_dir.mkdir(parents=True, exist_ok=True)
            probe = drops_dir / f".write_probe.{os.getpid()}"
            probe.write_bytes(b""); probe.unlink(missing_ok=True)
        except (PermissionError, OSError) as exc:
            if probe is not None:
                with contextlib.suppress(OSError): probe.unlink(missing_ok=True)
            raise PermissionError(f"[TOOL-DEVEX-10] Drops directory '{drops_dir.as_posix()}' is not writable (mounted :ro or permission denied: {exc}). Run this command from the host with rw access to data/in/drops/.") from exc

    @staticmethod
    def _transfer_source_atomic(
        source: Mapping[str, Any], target_path: Path, ref_path: Optional[Path], action_kind: str,
        timeout_sec: Union[float, Tuple[float, float]], user_agent: str,
        http_get: Optional[Any] = None, max_retries: int = 3,
    ) -> Dict[str, Any]:
        src_key = str(source["source_key"])
        target_path.parent.mkdir(parents=True, exist_ok=True)
        for orphan in target_path.parent.glob(f".{target_path.name}.tmp.*"):
            with contextlib.suppress(OSError): orphan.unlink(missing_ok=True)
        tmp_path, promoted = target_path.parent / f".{target_path.name}.tmp.{os.getpid()}", False
        try:
            h_md5, h_sha256, total_bytes = hashlib.md5(), hashlib.sha256(), 0
            if action_kind == "COPIED_LOCAL":
                if ref_path is None or not ref_path.is_file():
                    raise FileNotFoundError(f"[TOOL-DEVEX-10] Reference file missing for '{src_key}': '{ref_path}'.")
                with ref_path.open("rb") as src_fh, tmp_path.open("wb") as dst_fh:
                    for chunk in iter(lambda: src_fh.read(_COPY_CHUNK_BYTES), b""):
                        dst_fh.write(chunk); h_md5.update(chunk); h_sha256.update(chunk); total_bytes += len(chunk)
            else:
                url = str(source["upstream_url"] or "").strip()
                if not url: raise ValueError(f"[TOOL-DEVEX-10] Missing upstream_url for source '{src_key}'.")
                c_to, r_to = (min(float(timeout_sec[0]), _MAX_CONNECT_TIMEOUT_SEC), min(float(timeout_sec[1]), _MAX_READ_TIMEOUT_SEC)) if isinstance(timeout_sec, tuple) else (min(float(timeout_sec), _MAX_CONNECT_TIMEOUT_SEC), min(float(timeout_sec), _MAX_READ_TIMEOUT_SEC))
                req_timeout = (c_to, r_to)
                downloaded = False
                for attempt in range(1, max(1, int(max_retries)) + 1):
                    resp: Any = None
                    try:
                        resp = http_get(url, req_timeout) if http_get is not None else requests.get(url, stream=True, timeout=req_timeout, allow_redirects=True, headers={"User-Agent": user_agent})
                        status_code = int(getattr(resp, "status_code", 200))
                        if 400 <= status_code < 500 and status_code != 429: raise RuntimeError(f"[TOOL-DEVEX-10] Non-retryable HTTP {status_code} downloading '{src_key}' from '{url}'.")
                        if status_code in _RETRY_STATUS_CODES or status_code >= 400:
                            if attempt < max_retries:
                                tmp_path.unlink(missing_ok=True); time.sleep(min(0.5 * (2 ** (attempt - 1)), 8.0)); continue
                            raise RuntimeError(f"[TOOL-DEVEX-10] HTTP {status_code} downloading '{src_key}' from '{url}' after {attempt} attempts.")
                        raw_sock = getattr(getattr(getattr(resp, "raw", None), "_connection", None), "sock", None)
                        if raw_sock is not None and hasattr(raw_sock, "settimeout"):
                            with contextlib.suppress(OSError): raw_sock.settimeout(r_to)
                        h_md5, h_sha256, total_bytes = hashlib.md5(), hashlib.sha256(), 0
                        chunks = resp.iter_content(chunk_size=_HTTP_CHUNK_BYTES) if hasattr(resp, "iter_content") else [getattr(resp, "content", b"")]
                        t_start = last_chunk_ts = last_log_ts = time.monotonic()
                        last_log_bytes = 0
                        with tmp_path.open("wb") as dst_fh:
                            for chunk in chunks:
                                now_ts = time.monotonic()
                                if now_ts - last_chunk_ts > r_to: raise TimeoutError(f"[TOOL-DEVEX-10] Read stall > {r_to:.1f}s while streaming '{src_key}' from '{url}'.")
                                last_chunk_ts = now_ts
                                if chunk:
                                    dst_fh.write(chunk); h_md5.update(chunk); h_sha256.update(chunk); total_bytes += len(chunk)
                                    if (total_bytes - last_log_bytes) >= _PROGRESS_LOG_BYTES or (now_ts - last_log_ts) >= _PROGRESS_LOG_SEC:
                                        prog_msg = f"[TOOL-DEVEX-10] Downloading '{src_key}': {total_bytes / (1024 * 1024):.1f} MB ({total_bytes / (1024 * 1024 * max(now_ts - t_start, 1e-6)):.1f} MB/s, attempt {attempt}/{max_retries})"
                                        logger.info(prog_msg); print(prog_msg, flush=True)
                                        last_log_bytes, last_log_ts = total_bytes, now_ts
                        downloaded = True; break
                    except _RETRYABLE_NET_ERRORS as exc:
                        tmp_path.unlink(missing_ok=True)
                        if attempt < max_retries:
                            backoff = min(0.5 * (2 ** (attempt - 1)), 8.0)
                            logger.warning(f"[TOOL-DEVEX-10] Stream timeout/error on '{src_key}' (attempt {attempt}/{max_retries}): {exc}; retrying in {backoff:.1f}s")
                            time.sleep(backoff); continue
                        raise RuntimeError(f"[TOOL-DEVEX-10] Network/timeout error downloading '{src_key}' from '{url}' after {attempt} attempts: {exc}") from exc
                    finally:
                        if resp is not None and hasattr(resp, "close"): resp.close()
                if not downloaded: raise RuntimeError(f"[TOOL-DEVEX-10] Download did not complete for '{src_key}' from '{url}'.")
            got_md5, got_sha256 = h_md5.hexdigest().lower(), h_sha256.hexdigest().lower()
            if total_bytes <= 0: raise ValueError(f"[TOOL-DEVEX-10] Empty artifact (0 bytes) transferred for '{src_key}'.")
            exp_size = source["remote_size_bytes"] if ("remote_size_bytes" in source and source["remote_size_bytes"] is not None) else (source["local_ref_size_bytes"] if (action_kind == "COPIED_LOCAL" and "local_ref_size_bytes" in source) else None)
            if exp_size is not None and int(exp_size) > 0 and total_bytes != int(exp_size): raise ValueError(f"[TOOL-DEVEX-10] Size mismatch for '{src_key}': got {total_bytes} B, expected {int(exp_size)} B.")
            exp_md5 = str(source["remote_md5"]).strip().lower() if ("remote_md5" in source and source["remote_md5"]) else None
            if exp_md5 and re.fullmatch(r"[0-9a-f]{32}", exp_md5) and got_md5 != exp_md5: raise ValueError(f"[TOOL-DEVEX-10] MD5 mismatch for '{src_key}': got {got_md5}, expected {exp_md5}.")
            exp_sha = str(source["remote_sha256"]).strip().lower() if ("remote_sha256" in source and source["remote_sha256"]) else None
            if exp_sha and re.fullmatch(r"[0-9a-f]{64}", exp_sha) and got_sha256 != exp_sha: raise ValueError(f"[TOOL-DEVEX-10] SHA-256 mismatch for '{src_key}': got {got_sha256}, expected {exp_sha}.")
            os.replace(tmp_path, target_path); promoted = True
            return {"size_bytes": total_bytes, "md5": got_md5, "sha256": got_sha256, "action": action_kind}
        finally:
            if not promoted: tmp_path.unlink(missing_ok=True)

    @staticmethod
    def _write_osm_checksums_md5_atomic(target_drop_dir: Path, osm_sources: Sequence[Mapping[str, Any]]) -> Optional[Path]:
        osm_dir, checksums_path = target_drop_dir / "osm", target_drop_dir / "osm" / "checksums.md5"
        entries: Dict[str, str] = {}
        if checksums_path.is_file():
            for ln in checksums_path.read_text(encoding="utf-8", errors="replace").splitlines():
                m = _MD5_LINE_RE.match(ln)
                if m and (osm_dir / Path(m.group(2).strip()).name).is_file():
                    entries[Path(m.group(2).strip()).name] = m.group(1).lower()
        for rec in osm_sources:
            fpath = target_drop_dir / str(rec["target_rel_path"])
            if not fpath.is_file(): continue
            md5_val = next((rec[k] for k in ("fetched_md5", "remote_md5", "local_ref_md5") if k in rec and rec[k]), None)
            if not md5_val:
                h = hashlib.md5()
                with fpath.open("rb") as fh:
                    for chunk in iter(lambda: fh.read(_COPY_CHUNK_BYTES), b""): h.update(chunk)
                md5_val = h.hexdigest().lower()
            entries[fpath.name] = str(md5_val).strip().lower()
        if not entries: return None
        osm_dir.mkdir(parents=True, exist_ok=True)
        for orphan in osm_dir.glob(".checksums.md5.tmp.*"):
            with contextlib.suppress(OSError): orphan.unlink(missing_ok=True)
        tmp_path, promoted = osm_dir / f".checksums.md5.tmp.{os.getpid()}", False
        try:
            tmp_path.write_text("\n".join(f"{entries[f]}  {f}" for f in sorted(entries)) + "\n", encoding="utf-8")
            os.replace(tmp_path, checksums_path); promoted = True
        finally:
            if not promoted: tmp_path.unlink(missing_ok=True)
        return checksums_path

    @classmethod
    def fetch_sources_from_manifest(
        cls: Any, config: Mapping[str, Any], root_dir: Path, target_drop: Optional[str] = None,
        only: Optional[str] = None, keys: Optional[str] = None, force: bool = False,
        dry_run: bool = False, http_get: Optional[Any] = None,
    ) -> Dict[str, Any]:
        drops_raw = str(config["global.infra_raw_drops_dir"]).strip().strip('"').strip("'")
        drops_dir = Path(drops_raw) if Path(drops_raw).is_absolute() else (root_dir / drops_raw)
        if not dry_run: cls.assert_drops_dir_writable(drops_dir)
        target_drop_id = InfraSourcesStatusMixin.resolve_latest_raw_drop_id(drops_dir, drop_override=target_drop, rule_tag="[TOOL-DEVEX-10]")
        target_drop_dir = drops_dir / target_drop_id
        manifest_path = target_drop_dir / "manifests" / "discovery_manifest.json"
        if not manifest_path.is_file(): raise FileNotFoundError(f"[TOOL-DEVEX-10] Discovery manifest not found: '{manifest_path.as_posix()}'.")
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or "schema_version" not in payload or payload["schema_version"] != "sources_discovery_v1": raise ValueError(f"[TOOL-DEVEX-10] Invalid discovery manifest schema in '{manifest_path.as_posix()}'.")
        if str(payload["mode"]).strip().lower() == "offline": raise ValueError(f"[TOOL-DEVEX-10] Cannot fetch from an offline discovery manifest ('{manifest_path.as_posix()}').")
        osm_sources, gtfs_sources = payload["osm_sources"], payload["gtfs_sources"]
        if int(payload["summary"]["unreachable_source"]) > 0 or any(str(r["diff_status"]) == "UNREACHABLE_SOURCE" or ("origin_diff_status" in r and str(r["origin_diff_status"]) == "UNREACHABLE_SOURCE") for r in (*osm_sources, *gtfs_sources)): raise RuntimeError(f"[TOOL-DEVEX-10] Refusing fetch: manifest '{manifest_path.as_posix()}' contains UNREACHABLE_SOURCE entries.")
        only_norm = only.strip().lower() if (only is not None and only.strip()) else None
        if only_norm not in (None, "osm", "gtfs"): raise ValueError(f"[TOOL-DEVEX-10] Invalid --only filter '{only}' (expected 'osm' or 'gtfs').")
        keys_filter: Optional[Set[str]] = {k.strip() for k in keys.split(",") if k.strip()} if (keys is not None and keys.strip()) else None
        if keys_filter is not None and (keys_filter - {str(r["source_key"]) for r in (*osm_sources, *gtfs_sources)}): raise ValueError(f"[TOOL-DEVEX-10] Unknown --keys not in discovery manifest: {', '.join(sorted(keys_filter - {str(r['source_key']) for r in (*osm_sources, *gtfs_sources)}))}.")
        http_block = cls.load_sources_catalog(config, root_dir=root_dir)["http"]
        raw_t, user_agent, ref_drop_id = float(http_block["timeout_sec"]), str(http_block["user_agent"]).strip(), str(payload["reference_drop_id"] or "").strip()
        timeout_sec: Tuple[float, float] = (min(raw_t, _MAX_CONNECT_TIMEOUT_SEC), min(max(raw_t * 3.0, 30.0), _MAX_READ_TIMEOUT_SEC))
        selected: List[Tuple[str, Dict[str, Any]]] = [(k, r) for k, items in (("osm", osm_sources), ("gtfs", gtfs_sources)) if only_norm in (None, k) for r in items if keys_filter is None or str(r["source_key"]) in keys_filter]
        results: List[Dict[str, Any]] = []
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        counts: Dict[str, int] = {"COPIED_LOCAL": 0, "DOWNLOADED": 0, "ALREADY_FETCHED": 0, "PLANNED_COPY_LOCAL": 0, "PLANNED_DOWNLOAD": 0}
        for kind, rec in selected:
            src_key, target_rel = str(rec["source_key"]), str(rec["target_rel_path"])
            origin_status = str(rec["origin_diff_status"] if "origin_diff_status" in rec else rec["diff_status"])
            target_path = target_drop_dir / target_rel
            ref_rel = rec["local_ref_file"] if ("local_ref_file" in rec and rec["local_ref_file"]) else None
            ref_path = (drops_dir / ref_drop_id / str(ref_rel)) if (ref_drop_id and ref_rel) else None
            already_ok, f_size, f_md5, f_sha256 = False, 0, "", ""
            if not force and target_path.is_file() and target_path.stat().st_size > 0:
                f_size = int(target_path.stat().st_size)
                exp_sz = rec["remote_size_bytes"] if ("remote_size_bytes" in rec and rec["remote_size_bytes"] is not None) else (rec["local_ref_size_bytes"] if (origin_status == "UNCHANGED" and "local_ref_size_bytes" in rec) else None)
                if exp_sz is None or int(exp_sz) <= 0 or f_size == int(exp_sz):
                    hm, hs = hashlib.md5(), hashlib.sha256()
                    with target_path.open("rb") as fh:
                        for chunk in iter(lambda: fh.read(_COPY_CHUNK_BYTES), b""): hm.update(chunk); hs.update(chunk)
                    f_md5, f_sha256 = hm.hexdigest().lower(), hs.hexdigest().lower()
                    r_md5, r_sha = (str(rec["remote_md5"]).strip().lower() if ("remote_md5" in rec and rec["remote_md5"]) else None), (str(rec["remote_sha256"]).strip().lower() if ("remote_sha256" in rec and rec["remote_sha256"]) else None)
                    already_ok = (not (r_md5 and re.fullmatch(r"[0-9a-f]{32}", r_md5)) or f_md5 == r_md5) and (not (r_sha and re.fullmatch(r"[0-9a-f]{64}", r_sha)) or f_sha256 == r_sha)
            if already_ok:
                action, new_status = "ALREADY_FETCHED", "ALREADY_FETCHED"
            else:
                action_kind = "COPIED_LOCAL" if (origin_status == "UNCHANGED" and ref_path is not None and ref_path.is_file()) else "DOWNLOADED"
                if dry_run:
                    action, new_status, f_size = ("PLANNED_COPY_LOCAL" if action_kind == "COPIED_LOCAL" else "PLANNED_DOWNLOAD"), origin_status, int(rec["remote_size_bytes"] or rec["local_ref_size_bytes"] or 0)
                else:
                    tx = cls._transfer_source_atomic(rec, target_path, ref_path, action_kind, timeout_sec=timeout_sec, user_agent=user_agent, http_get=http_get)
                    action, new_status, f_size, f_md5, f_sha256 = str(tx["action"]), "FETCHED", int(tx["size_bytes"]), str(tx["md5"]), str(tx["sha256"])
            counts[action] += 1
            if not dry_run:
                rec["origin_diff_status"], rec["diff_status"], rec["fetch_action"] = origin_status, new_status, action
                rec["fetched_size_bytes"], rec["fetched_md5"], rec["fetched_sha256"], rec["fetched_at_utc"] = f_size, f_md5, f_sha256, now_iso
            results.append({"kind": kind, "source_key": src_key, "origin_diff_status": origin_status, "diff_status": new_status, "action": action, "size_bytes": f_size, "target_rel_path": target_rel})
        checksums_path, checklist_path = None, target_drop_dir / "manifests" / "discovery_checklist.md"
        if not dry_run:
            payload["summary"]["fetched"], payload["summary"]["already_fetched"] = sum(1 for r in (*osm_sources, *gtfs_sources) if r["diff_status"] == "FETCHED"), sum(1 for r in (*osm_sources, *gtfs_sources) if r["diff_status"] == "ALREADY_FETCHED")
            checksums_path = cls._write_osm_checksums_md5_atomic(target_drop_dir, osm_sources)
            manifest_path, checklist_path = cls.write_discovery_manifest_atomic(target_drop_dir, payload), cls.render_discovery_checklist_md(target_drop_dir, payload)
        return {"target_drop_id": target_drop_id, "dry_run": dry_run, "results": results, "counts": counts, "checksums_md5_path": checksums_path.as_posix() if checksums_path else None, "manifest_path": manifest_path.as_posix(), "checklist_path": checklist_path.as_posix()}
