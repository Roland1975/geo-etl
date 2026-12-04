# tools/mixins/discover_sources/mixin_gtfs_discovery.py

import logging
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence
from urllib.parse import unquote, urljoin, urlparse

import requests
import yaml

logger = logging.getLogger(__name__)

_HREF_RE = re.compile(r'href\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE)
_CD_FILENAME_RE = re.compile(r'filename\*?=(?:UTF-8\'\')?"?([^";\r\n]+)"?', re.IGNORECASE)
_CHECKSUM_LINE_RE = re.compile(r"^\s*([a-fA-F0-9]{32}|[a-fA-F0-9]{64})\s+\*?(\S+)")
_SAFE_UPSTREAM_RE = re.compile(r"[^A-Za-z0-9._-]+")
_DROP_NAME_RE = re.compile(r"^[a-z0-9_]+__[A-Za-z0-9._-]+$")


class GtfsDiscoveryMixin:
    """[TOOL-DEVEX-10] [GLOBAL-ARC-32] Declarative YAML catalog loader and deterministic GTFS portal resolvers."""

    @staticmethod
    def load_sources_catalog(config: Mapping[str, Any], root_dir: Path = Path(".")) -> Dict[str, Any]:
        raw_path = str(config["global.sources_catalog_yaml"]).strip().strip('"').strip("'")
        cat_path = Path(raw_path) if Path(raw_path).is_absolute() else (root_dir / raw_path)
        if not cat_path.is_file():
            raise FileNotFoundError(f"[TOOL-DEVEX-10] Sources catalog YAML not found: '{cat_path.as_posix()}'.")
        data = yaml.safe_load(cat_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"[TOOL-DEVEX-10] Invalid sources catalog YAML root in '{cat_path.as_posix()}'.")
        for req_section in ("http", "gtfs_sources", "osm_geofabrik", "overture"):
            if req_section not in data:
                raise ValueError(f"[TOOL-DEVEX-10] Missing required section '{req_section}' in '{cat_path.as_posix()}'.")
        if not isinstance((http_blk := data["http"]), dict) or "timeout_sec" not in http_blk or "user_agent" not in http_blk:
            raise ValueError(f"[TOOL-DEVEX-10] [GLOBAL-ARC-25] Invalid or incomplete 'http' section in '{cat_path.as_posix()}'.")
        if isinstance(http_blk["timeout_sec"], bool) or not isinstance(http_blk["timeout_sec"], (int, float)) or not (float(http_blk["timeout_sec"]) > 0.0) or not isinstance(http_blk["user_agent"], str) or not http_blk["user_agent"].strip():
            raise ValueError(f"[TOOL-DEVEX-10] [GLOBAL-ARC-25] Invalid 'http' timeout_sec (>0) or user_agent (non-empty) in '{cat_path.as_posix()}'.")
        return data

    @staticmethod
    def _probe_http_head(
        url: str, timeout_sec: float, user_agent: str, http_head: Optional[Any] = None,
    ) -> Dict[str, Any]:
        try:
            resp = http_head(url, timeout_sec) if http_head is not None else requests.head(url, timeout=(min(timeout_sec, 15.0), min(timeout_sec, 45.0)), allow_redirects=True, headers={"User-Agent": user_agent})
            status_code, final_url = int(getattr(resp, "status_code", 200)), str(getattr(resp, "url", url) or url)
            headers = {str(k).lower(): str(v) for k, v in (getattr(resp, "headers", {}) or {}).items()}
            if status_code >= 400:
                return {"ok": False, "status_code": status_code, "final_url": final_url, "size_bytes": None, "etag": None, "last_modified": None, "filename": None, "error": f"HTTP {status_code}"}
            size_val = headers["content-length"] if "content-length" in headers else None
            cd_m = _CD_FILENAME_RE.search(headers["content-disposition"]) if "content-disposition" in headers else None
            fname = Path(unquote(cd_m.group(1).strip())).name if cd_m else Path(unquote(urlparse(final_url).path)).name
            return {
                "ok": True, "status_code": status_code, "final_url": final_url,
                "size_bytes": int(size_val) if (size_val and size_val.isdigit() and int(size_val) > 0) else None,
                "etag": headers["etag"].strip('"') if "etag" in headers else None,
                "last_modified": headers["last-modified"] if "last-modified" in headers else None, "filename": fname or None, "error": None,
            }
        except (requests.RequestException, OSError, ValueError, RuntimeError, KeyError) as exc:
            logger.warning(f"[TOOL-DEVEX-10] HTTP HEAD probe failed for '{url}': {exc}")
            return {"ok": False, "status_code": None, "final_url": url, "size_bytes": None, "etag": None, "last_modified": None, "filename": None, "error": str(exc)}

    @classmethod
    def resolve_gtfs_portal_entry(
        cls: Any, entry: Mapping[str, Any], timeout_sec: float, user_agent: str,
        http_get: Optional[Any] = None, http_head: Optional[Any] = None, api_cache: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        source_key, country = str(entry["source_key"]).strip(), str(entry["country_iso2"]).strip().upper()
        adapter, portal_url = str(entry["adapter"]).strip(), str(entry["portal_url"]).strip()
        default_fname = str(entry["default_filename"]).strip() if "default_filename" in entry else f"{source_key}.zip"
        base_rec: Dict[str, Any] = {
            "source_key": source_key, "country_iso2": country, "operators": list(entry["operators"]) if "operators" in entry else [],
            "adapter": adapter, "portal_url": portal_url, "upstream_url": None, "remote_md5": None, "remote_sha256": None,
            "remote_size_bytes": None, "remote_etag": None, "remote_last_modified": None, "remote_datagouv_id": None,
            "upstream_filename": default_fname, "target_rel_path": f"gtfs/{country.lower()}/{source_key}__{default_fname}",
            "discovery_status": "OK", "reason": None,
        }
        try:
            upstream_url, alt_url, r_size, r_md5, r_sha256, r_lmod, r_dgid, r_fname = "", "", None, None, None, None, None, ""
            if adapter == "transport_data_gouv_api":
                parsed = urlparse(portal_url)
                slug_fb = next((seg for seg in reversed(parsed.path.split("/")) if seg), "")
                dataset_slug = str(entry["dataset_slug"]).strip() if "dataset_slug" in entry else slug_fb
                fetch_url = str(entry["api_url"]).strip() if "api_url" in entry else (f"{parsed.scheme}://{parsed.netloc}/api/datasets" if ("/datasets/" in parsed.path and "/api/" not in parsed.path) else portal_url)
                if api_cache is not None and fetch_url in api_cache:
                    raw_payload = api_cache[fetch_url]
                else:
                    resp = http_get(fetch_url, timeout_sec) if http_get is not None else requests.get(fetch_url, timeout=(min(timeout_sec, 15.0), min(timeout_sec, 45.0)), allow_redirects=True, headers={"User-Agent": user_agent})
                    if int(getattr(resp, "status_code", 200)) >= 400:
                        raise RuntimeError(f"[TOOL-DEVEX-10] HTTP {getattr(resp, 'status_code', '?')} fetching GTFS portal '{fetch_url}'.")
                    raw_payload = resp.json()
                    if api_cache is not None:
                        api_cache[fetch_url] = raw_payload
                if isinstance(raw_payload, list):
                    payload = next((d for d in raw_payload if isinstance(d, dict) and "slug" in d and str(d["slug"]).strip() == dataset_slug), None)
                    if payload is None:
                        raise ValueError(f"[TOOL-DEVEX-10] Dataset slug '{dataset_slug}' not found in '{fetch_url}' for '{source_key}'.")
                elif isinstance(raw_payload, dict):
                    payload = raw_payload
                else:
                    raise ValueError(f"[TOOL-DEVEX-10] Unexpected JSON payload in '{fetch_url}' for '{source_key}'.")
                req_fmt = str(entry["resource_format"] if "resource_format" in entry else "GTFS").upper()
                fpat = re.compile(str(entry["filename_regex"])) if "filename_regex" in entry else None
                cands = [r for r in (payload["resources"] if "resources" in payload and isinstance(payload["resources"], list) else []) if isinstance(r, dict) and str(r["format"] if "format" in r else "").upper() == req_fmt and (r["is_available"] if "is_available" in r else True) is not False and (fpat is None or fpat.search(str(r["original_url"] if ("original_url" in r and r["original_url"]) else (r["url"] if "url" in r else ""))))]
                if not cands:
                    raise ValueError(f"[TOOL-DEVEX-10] No available '{req_fmt}' resource in transport.data.gouv.fr for '{source_key}'.")
                cands.sort(key=lambda r: (str(r["updated"] if "updated" in r else ""), str(r["id"] if "id" in r else "")), reverse=True)
                best = cands[0]
                orig_u = str(best["original_url"]).strip() if ("original_url" in best and best["original_url"]) else ""
                api_u = str(best["url"]).strip() if ("url" in best and best["url"]) else ""
                upstream_url, alt_url = (orig_u or api_u), (api_u if (orig_u and api_u and api_u != orig_u) else "")
                r_size = int(best["filesize"]) if ("filesize" in best and best["filesize"] is not None and int(best["filesize"]) > 0) else None
                r_lmod = str(best["updated"]) if ("updated" in best and best["updated"]) else None
                r_dgid = str(best["datagouv_id"]) if ("datagouv_id" in best and best["datagouv_id"]) else None
                raw_hash = str(best["content_hash"] if ("content_hash" in best and best["content_hash"]) else (best["sha256"] if "sha256" in best and best["sha256"] else "")).lower()
                r_sha256, r_md5 = (raw_hash if len(raw_hash) == 64 else None), (raw_hash if len(raw_hash) == 32 else None)
                r_fname = Path(unquote(urlparse(upstream_url).path)).name
            else:
                resp = http_get(portal_url, timeout_sec) if http_get is not None else requests.get(portal_url, timeout=(min(timeout_sec, 15.0), min(timeout_sec, 45.0)), allow_redirects=True, headers={"User-Agent": user_agent})
                if int(getattr(resp, "status_code", 200)) >= 400:
                    raise RuntimeError(f"[TOOL-DEVEX-10] HTTP {getattr(resp, 'status_code', '?')} fetching GTFS portal '{portal_url}'.")
                if adapter == "html_index":
                    hrefs = _HREF_RE.findall(str(getattr(resp, "text", "")))
                    pat = re.compile(str(entry["filename_regex"]))
                    matches = [h for h in hrefs if pat.search(Path(urlparse(h).path).name)]
                    if not matches:
                        raise ValueError(f"[TOOL-DEVEX-10] No link matching '{pat.pattern}' in '{portal_url}'.")
                    upstream_url, r_fname = urljoin(portal_url, matches[0]), Path(unquote(urlparse(urljoin(portal_url, matches[0])).path)).name
                    sidecars = list(entry["checksum_sidecars"]) if "checksum_sidecars" in entry else []
                    sidecar_href = next((h for h in hrefs if Path(urlparse(h).path).name in sidecars), None)
                    if sidecar_href:
                        sc_url = urljoin(portal_url, sidecar_href)
                        sc_resp = http_get(sc_url, timeout_sec) if http_get is not None else requests.get(sc_url, timeout=(min(timeout_sec, 15.0), min(timeout_sec, 45.0)), headers={"User-Agent": user_agent})
                        if int(getattr(sc_resp, "status_code", 200)) < 400:
                            sc_lines = str(getattr(sc_resp, "text", "")).splitlines()
                            for ln in sc_lines:
                                cm = _CHECKSUM_LINE_RE.match(ln)
                                if cm and (cm.group(2) == r_fname or len(sc_lines) == 1):
                                    r_md5, r_sha256 = (cm.group(1).lower(), None) if len(cm.group(1)) == 32 else (None, cm.group(1).lower())
                                    break
                elif adapter == "udata_api":
                    payload = resp.json()
                    pat = re.compile(str(entry["filename_regex"])) if "filename_regex" in entry else re.compile(r"\.zip$", re.IGNORECASE)
                    cands = [r for r in (payload["resources"] if isinstance(payload, dict) and "resources" in payload else []) if isinstance(r, dict) and (str(r["format"] if "format" in r else "").lower() in ("gtfs", "zip") or pat.search(str(r["url"] if "url" in r else "")))]
                    if not cands:
                        raise ValueError(f"[TOOL-DEVEX-10] No GTFS/ZIP resource in uData payload for '{source_key}'.")
                    cands.sort(key=lambda r: (str(r["last_modified"] if "last_modified" in r else ""), str(r["created_at"] if "created_at" in r else ""), str(r["id"] if "id" in r else "")), reverse=True)
                    best = cands[0]
                    upstream_url, r_fname = str(best["url"]).strip(), Path(unquote(urlparse(str(best["url"]).strip()).path)).name
                    r_size = int(best["filesize"]) if ("filesize" in best and best["filesize"] is not None) else None
                    r_lmod = str(best["last_modified"]) if ("last_modified" in best and best["last_modified"]) else None
                    chk = best["checksum"] if ("checksum" in best and isinstance(best["checksum"], dict)) else {}
                    ctype, cval = (str(chk["type"]).lower() if "type" in chk else ""), (str(chk["value"]).lower() if "value" in chk else "")
                    r_md5, r_sha256 = (cval if ctype == "md5" and re.fullmatch(r"[0-9a-f]{32}", cval) else None), (cval if ctype == "sha256" and re.fullmatch(r"[0-9a-f]{64}", cval) else None)
                elif adapter == "html_link_regex":
                    pat = re.compile(str(entry["link_regex"]), re.IGNORECASE)
                    matches = [h for h in _HREF_RE.findall(str(getattr(resp, "text", ""))) if pat.search(h)]
                    if not matches:
                        raise ValueError(f"[TOOL-DEVEX-10] No link matching '{pat.pattern}' in '{portal_url}'.")
                    upstream_url, r_fname = urljoin(portal_url, matches[0]), Path(unquote(urlparse(urljoin(portal_url, matches[0])).path)).name
                else:
                    raise ValueError(f"[TOOL-DEVEX-10] Unsupported GTFS adapter '{adapter}' for '{source_key}'.")
            head = cls._probe_http_head(upstream_url, timeout_sec=timeout_sec, user_agent=user_agent, http_head=http_head)
            if not head["ok"] and alt_url:
                alt_head = cls._probe_http_head(alt_url, timeout_sec=timeout_sec, user_agent=user_agent, http_head=http_head)
                if alt_head["ok"]:
                    upstream_url, head, r_fname = alt_url, alt_head, Path(unquote(urlparse(alt_url).path)).name
            if not head["ok"] and r_size is None:
                raise RuntimeError(f"[TOOL-DEVEX-10] HEAD probe failed for '{upstream_url}': {head['error']}")
            sanitized = _SAFE_UPSTREAM_RE.sub("_", head["filename"] or r_fname or default_fname).strip("_") or default_fname
            sanitized = sanitized if sanitized.lower().endswith(".zip") else f"{sanitized}.zip"
            full_name = f"{source_key}__{sanitized}"
            if not _DROP_NAME_RE.fullmatch(full_name):
                raise ValueError(f"[TOOL-DEVEX-10] Sanitized GTFS filename violates drop grammar: '{full_name}'.")
            base_rec.update({
                "upstream_url": head["final_url"] if head["ok"] else upstream_url, "remote_md5": r_md5, "remote_sha256": r_sha256,
                "remote_size_bytes": head["size_bytes"] if head["size_bytes"] is not None else r_size, "remote_etag": head["etag"],
                "remote_last_modified": head["last_modified"] or r_lmod, "remote_datagouv_id": r_dgid, "upstream_filename": sanitized,
                "target_rel_path": f"gtfs/{country.lower()}/{full_name}", "discovery_status": "OK", "reason": None,
            })
            return base_rec
        except (requests.RequestException, OSError, ValueError, RuntimeError, KeyError) as exc:
            logger.warning(f"[TOOL-DEVEX-10] GTFS source '{source_key}' unreachable: {exc}")
            base_rec["discovery_status"], base_rec["reason"] = "UNREACHABLE_SOURCE", str(exc)
            return base_rec

    @classmethod
    def discover_gtfs_sources(
        cls: Any, catalog: Mapping[str, Any], active_countries: Sequence[str],
        offline: bool = False, http_get: Optional[Any] = None, http_head: Optional[Any] = None,
    ) -> List[Dict[str, Any]]:
        country_set = {str(c).strip().upper() for c in active_countries if str(c).strip() and str(c).strip() != "*"}
        timeout_sec, user_agent = float(catalog["http"]["timeout_sec"]), str(catalog["http"]["user_agent"]).strip()
        if timeout_sec <= 0 or not user_agent:
            raise ValueError("[TOOL-DEVEX-10] [GLOBAL-ARC-25] Invalid catalog['http'] timeout_sec or user_agent.")
        api_cache: Dict[str, Any] = {}
        results: List[Dict[str, Any]] = []
        for entry in catalog["gtfs_sources"]:
            if not bool(entry["enabled"] if "enabled" in entry else True):
                continue
            country = str(entry["country_iso2"]).strip().upper()
            if country_set and country not in country_set:
                continue
            source_key = str(entry["source_key"]).strip()
            default_fname = str(entry["default_filename"]).strip() if "default_filename" in entry else f"{source_key}.zip"
            if offline:
                results.append({"source_key": source_key, "country_iso2": country, "operators": list(entry["operators"]) if "operators" in entry else [], "adapter": str(entry["adapter"]).strip(), "portal_url": str(entry["portal_url"]).strip(), "upstream_url": None, "remote_md5": None, "remote_sha256": None, "remote_size_bytes": None, "remote_etag": None, "remote_last_modified": None, "remote_datagouv_id": None, "upstream_filename": default_fname, "target_rel_path": f"gtfs/{country.lower()}/{source_key}__{default_fname}", "discovery_status": "OFFLINE_SKIPPED", "reason": "offline_mode"})
                continue
            results.append(cls.resolve_gtfs_portal_entry(entry, timeout_sec=timeout_sec, user_agent=user_agent, http_get=http_get, http_head=http_head, api_cache=api_cache))
        return results
