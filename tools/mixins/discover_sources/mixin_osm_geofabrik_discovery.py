# tools/mixins/discover_sources/mixin_osm_geofabrik_discovery.py

import logging
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import unquote, urlparse

import requests
from shapely.geometry import box, shape

from core.utils.config.ssot_footprint_resolver import resolve_toi_context
from core.utils.geometry.halo_envelope import compute_halo_bbox
from tools.mixins.prepare_infra_sources.mixin_infra_sources_osm import InfraSourcesOsmMixin

logger = logging.getLogger(__name__)

_MD5_SIDECAR_RE = re.compile(r"^\s*([a-fA-F0-9]{32})\s+\*?(\S+)")
_SAFE_UPSTREAM_RE = re.compile(r"[^A-Za-z0-9._-]+")
_DROP_NAME_RE = re.compile(r"^[a-z0-9_]+__[A-Za-z0-9._-]+$")


class OsmGeofabrikDiscoveryMixin:
    """[TOOL-DEVEX-10] [GLOBAL-ARC-32] Spatial Geofabrik index-v1.json resolver, BBOX filter & .md5 sidecar probe."""

    @staticmethod
    def resolve_target_bbox_and_countries(
        config: Mapping[str, Any],
        toi_slug: Optional[str] = None,
    ) -> Tuple[str, List[float], List[str]]:
        resolved_toi = toi_slug.strip() if (toi_slug is not None and toi_slug.strip()) else "benelux_fr_de"
        toi_ctx = resolve_toi_context(config, toi_slug=resolved_toi, require_enabled=True)
        if toi_ctx is None:
            raise ValueError(f"[TOOL-DEVEX-10] [GLOBAL-DEF-TOI] Unable to resolve TOI context for '{resolved_toi}'.")
        raw_countries = toi_ctx["active_countries"]
        countries = [str(c).strip().upper() for c in raw_countries if str(c).strip() and str(c).strip() != "*"]
        if resolved_toi == "benelux_fr_de":
            target_bbox = [float(x) for x in config["global.overture_datalake_bbox"]]
        else:
            target_bbox = list(compute_halo_bbox(toi_ctx["bbox"], float(toi_ctx["halo_buffer_km"])))
        return resolved_toi, target_bbox, countries

    @staticmethod
    def filter_geofabrik_features_by_bbox(
        index_geojson: Mapping[str, Any],
        osm_section: Mapping[str, Any],
        target_bbox: Sequence[float],
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        target_box = box(*(float(v) for v in target_bbox))
        unitary = osm_section["unitary_regions"]
        split_parents = osm_section["split_parent_regions"]
        key_map = osm_section["source_key_map"]
        included: List[Dict[str, Any]] = []
        excluded: List[Dict[str, Any]] = []
        for feat in (index_geojson["features"] if "features" in index_geojson else []):
            if not isinstance(feat, Mapping) or "properties" not in feat or "geometry" not in feat or feat["geometry"] is None:
                continue
            props = feat["properties"]
            geo_id = str(props["id"]).strip() if "id" in props else ""
            parent_id = str(props["parent"]).strip() if ("parent" in props and props["parent"] is not None) else ""
            if geo_id in unitary:
                source_key = str(unitary[geo_id]["source_key"]).strip()
                country = str(unitary[geo_id]["country_iso2"]).strip().upper()
            elif parent_id in split_parents:
                country = str(split_parents[parent_id]).strip().upper()
                leaf = geo_id.rsplit("/", 1)[-1]
                source_key = (
                    str(key_map[geo_id]).strip()
                    if geo_id in key_map
                    else f"{country.lower()}_{re.sub(r'[^a-z0-9]+', '_', leaf.lower()).strip('_')}"
                )
            else:
                continue
            urls = props["urls"] if ("urls" in props and isinstance(props["urls"], Mapping)) else {}
            pbf_url = str(urls["pbf"]).strip() if "pbf" in urls else ""
            if not pbf_url:
                continue
            geom = shape(feat["geometry"])
            overlap_ratio = InfraSourcesOsmMixin.compute_bbox_overlap_ratio(geom.bounds, target_bbox)
            if not geom.intersects(target_box) or overlap_ratio <= 0.0:
                excluded.append({
                    "source_key": source_key,
                    "country_iso2": country,
                    "geofabrik_id": geo_id,
                    "upstream_url": pbf_url,
                    "overlap_ratio": 0.0,
                    "reason": "EXCLUDED_OUT_OF_BBOX",
                })
                continue
            included.append({
                "source_key": source_key,
                "country_iso2": country,
                "geofabrik_id": geo_id,
                "upstream_url": pbf_url,
                "md5_url": f"{pbf_url}.md5",
                "overlap_ratio": overlap_ratio,
            })
        included.sort(key=lambda item: str(item["source_key"]))
        excluded.sort(key=lambda item: str(item["source_key"]))
        return included, excluded

    @staticmethod
    def fetch_geofabrik_md5_sidecar(
        md5_url: str,
        timeout_sec: float = 15.0,
        user_agent: str = "geo-etl-sources-discovery/1.62",
        http_get: Optional[Any] = None,
    ) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        try:
            resp = (
                http_get(md5_url, timeout_sec)
                if http_get is not None
                else requests.get(md5_url, timeout=timeout_sec, allow_redirects=True, headers={"User-Agent": user_agent})
            )
            status_code = int(getattr(resp, "status_code", 200))
            if status_code >= 400:
                return None, None, f"HTTP {status_code}"
            for ln in str(getattr(resp, "text", "")).splitlines():
                m = _MD5_SIDECAR_RE.match(ln)
                if m:
                    return m.group(1).lower(), Path(m.group(2).strip()).name, None
            return None, None, "invalid_md5_sidecar_format"
        except (requests.RequestException, OSError, ValueError, RuntimeError, KeyError) as exc:
            logger.warning(f"[TOOL-DEVEX-10] Failed to fetch Geofabrik MD5 sidecar '{md5_url}': {exc}")
            return None, None, str(exc)

    @classmethod
    def discover_osm_geofabrik_sources(
        cls: Any,
        catalog: Mapping[str, Any],
        target_bbox: Sequence[float],
        offline: bool = False,
        http_get: Optional[Any] = None,
        http_head: Optional[Any] = None,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        osm_section = catalog["osm_geofabrik"]
        http_block = catalog["http"] if "http" in catalog else {}
        timeout_sec = float(http_block["timeout_sec"]) if "timeout_sec" in http_block else 15.0
        user_agent = str(http_block["user_agent"]) if "user_agent" in http_block else "geo-etl-sources-discovery/1.62"
        nominal_entries: List[Tuple[str, str, str]] = []
        for geo_id, meta in sorted(osm_section["unitary_regions"].items()):
            nominal_entries.append((str(meta["source_key"]), str(meta["country_iso2"]).upper(), str(geo_id)))
        split_parents = osm_section["split_parent_regions"]
        for geo_id, src_key in sorted(osm_section["source_key_map"].items()):
            parent_id = geo_id.rsplit("/", 1)[0]
            country = str(split_parents[parent_id]).upper() if parent_id in split_parents else str(src_key).split("_", 1)[0].upper()
            nominal_entries.append((str(src_key), country, str(geo_id)))
        nominal_entries.sort(key=lambda t: t[0])
        if offline:
            offline_rows: List[Dict[str, Any]] = []
            for src_key, country, geo_id in nominal_entries:
                leaf = geo_id.rsplit("/", 1)[-1]
                fname = f"{leaf}-latest.osm.pbf"
                offline_rows.append({
                    "source_key": src_key, "country_iso2": country, "geofabrik_id": geo_id, "overlap_ratio": None,
                    "upstream_url": f"https://download.geofabrik.de/{geo_id}-latest.osm.pbf",
                    "md5_url": f"https://download.geofabrik.de/{geo_id}-latest.osm.pbf.md5",
                    "remote_md5": None, "remote_size_bytes": None, "remote_etag": None, "remote_last_modified": None,
                    "upstream_filename": fname, "target_rel_path": f"osm/{src_key}__{fname}",
                    "discovery_status": "OFFLINE_SKIPPED", "reason": "offline_mode",
                })
            return offline_rows, []
        index_url = str(osm_section["index_url"]).strip()
        try:
            idx_resp = (
                http_get(index_url, timeout_sec)
                if http_get is not None
                else requests.get(index_url, timeout=timeout_sec, allow_redirects=True, headers={"User-Agent": user_agent})
            )
            if int(getattr(idx_resp, "status_code", 200)) >= 400:
                raise RuntimeError(f"[TOOL-DEVEX-10] HTTP {getattr(idx_resp, 'status_code', '?')} fetching Geofabrik index '{index_url}'.")
            index_geojson = idx_resp.json()
        except (requests.RequestException, OSError, ValueError, RuntimeError, KeyError) as exc:
            logger.warning(f"[TOOL-DEVEX-10] Geofabrik index '{index_url}' unreachable: {exc}")
            err_rows: List[Dict[str, Any]] = []
            for src_key, country, geo_id in nominal_entries:
                leaf = geo_id.rsplit("/", 1)[-1]
                fname = f"{leaf}-latest.osm.pbf"
                err_rows.append({
                    "source_key": src_key, "country_iso2": country, "geofabrik_id": geo_id, "overlap_ratio": None,
                    "upstream_url": f"https://download.geofabrik.de/{geo_id}-latest.osm.pbf",
                    "md5_url": f"https://download.geofabrik.de/{geo_id}-latest.osm.pbf.md5",
                    "remote_md5": None, "remote_size_bytes": None, "remote_etag": None, "remote_last_modified": None,
                    "upstream_filename": fname, "target_rel_path": f"osm/{src_key}__{fname}",
                    "discovery_status": "UNREACHABLE_SOURCE", "reason": str(exc),
                })
            return err_rows, []
        included, excluded = cls.filter_geofabrik_features_by_bbox(index_geojson, osm_section, target_bbox)
        enriched: List[Dict[str, Any]] = []
        for item in included:
            src_key, pbf_url, md5_url = str(item["source_key"]), str(item["upstream_url"]), str(item["md5_url"])
            md5_hex, md5_fname, md5_err = cls.fetch_geofabrik_md5_sidecar(md5_url, timeout_sec=timeout_sec, user_agent=user_agent, http_get=http_get)
            head = cls._probe_http_head(pbf_url, timeout_sec=timeout_sec, user_agent=user_agent, http_head=http_head)
            raw_fname = md5_fname or head["filename"] or Path(unquote(urlparse(pbf_url).path)).name
            sanitized = _SAFE_UPSTREAM_RE.sub("_", raw_fname).strip("_")
            if not sanitized.lower().endswith(".osm.pbf"):
                sanitized = f"{sanitized}.osm.pbf"
            full_name = f"{src_key}__{sanitized}"
            if not _DROP_NAME_RE.fullmatch(full_name):
                raise ValueError(f"[TOOL-DEVEX-10] Sanitized OSM filename violates drop grammar: '{full_name}'.")
            unreachable = (not head["ok"]) and (md5_hex is None)
            enriched.append({
                "source_key": src_key, "country_iso2": item["country_iso2"], "geofabrik_id": item["geofabrik_id"],
                "overlap_ratio": item["overlap_ratio"], "upstream_url": head["final_url"] if head["ok"] else pbf_url,
                "md5_url": md5_url, "remote_md5": md5_hex, "remote_size_bytes": head["size_bytes"],
                "remote_etag": head["etag"], "remote_last_modified": head["last_modified"],
                "upstream_filename": sanitized, "target_rel_path": f"osm/{full_name}",
                "discovery_status": "UNREACHABLE_SOURCE" if unreachable else "OK",
                "reason": (head["error"] or md5_err) if unreachable else None,
            })
        return enriched, excluded
