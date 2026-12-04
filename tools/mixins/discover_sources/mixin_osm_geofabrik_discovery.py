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
        unitary, split_parents, key_map = osm_section["unitary_regions"], osm_section["split_parent_regions"], osm_section["source_key_map"]
        included: List[Dict[str, Any]] = []
        excluded: List[Dict[str, Any]] = []
        for feat in (index_geojson["features"] if "features" in index_geojson else []):
            if not isinstance(feat, Mapping) or "properties" not in feat or "geometry" not in feat or feat["geometry"] is None:
                continue
            props = feat["properties"]
            geo_id = str(props["id"]).strip() if "id" in props else ""
            parent_id = str(props["parent"]).strip() if ("parent" in props and props["parent"] is not None) else ""
            geo_leaf, parent_leaf = geo_id.rsplit("/", 1)[-1], parent_id.rsplit("/", 1)[-1]
            if geo_id in unitary or geo_leaf in unitary:
                u_meta = unitary[geo_id] if geo_id in unitary else unitary[geo_leaf]
                source_key, country = str(u_meta["source_key"]).strip(), str(u_meta["country_iso2"]).strip().upper()
            elif parent_id in split_parents or parent_leaf in split_parents:
                country = str(split_parents[parent_id] if parent_id in split_parents else split_parents[parent_leaf]).strip().upper()
                mapped = key_map[geo_id] if geo_id in key_map else (key_map[geo_leaf] if geo_leaf in key_map else None)
                source_key = str(mapped).strip() if mapped is not None else f"{country.lower()}_{re.sub(r'[^a-z0-9]+', '_', geo_leaf.lower()).strip('_')}"
            else:
                continue
            urls = props["urls"] if ("urls" in props and isinstance(props["urls"], Mapping)) else {}
            pbf_url = str(urls["pbf"]).strip() if "pbf" in urls else ""
            if not pbf_url:
                continue
            geom = shape(feat["geometry"])
            overlap_ratio = InfraSourcesOsmMixin.compute_bbox_overlap_ratio(geom.bounds, target_bbox)
            if not geom.intersects(target_box) or overlap_ratio <= 0.0:
                excluded.append({"source_key": source_key, "country_iso2": country, "geofabrik_id": geo_id, "upstream_url": pbf_url, "overlap_ratio": 0.0, "reason": "EXCLUDED_OUT_OF_BBOX"})
                continue
            included.append({"source_key": source_key, "country_iso2": country, "geofabrik_id": geo_id, "upstream_url": pbf_url, "md5_url": f"{pbf_url}.md5", "overlap_ratio": overlap_ratio})
        included.sort(key=lambda item: str(item["source_key"]))
        excluded.sort(key=lambda item: str(item["source_key"]))
        return included, excluded

    @staticmethod
    def fetch_geofabrik_md5_sidecar(
        md5_url: str,
        timeout_sec: float,
        user_agent: str,
        http_get: Optional[Any] = None,
    ) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        try:
            resp = (
                http_get(md5_url, timeout_sec)
                if http_get is not None
                else requests.get(md5_url, timeout=(min(timeout_sec, 15.0), min(timeout_sec, 45.0)), allow_redirects=True, headers={"User-Agent": user_agent})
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
        active_countries: Optional[Sequence[str]] = None,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        osm_section = catalog["osm_geofabrik"]
        http_block = catalog["http"]
        timeout_sec, user_agent = float(http_block["timeout_sec"]), str(http_block["user_agent"]).strip()
        if timeout_sec <= 0 or not user_agent:
            raise ValueError("[TOOL-DEVEX-10] [GLOBAL-ARC-25] Invalid catalog['http'] timeout_sec or user_agent.")
        unitary, split_parents = osm_section["unitary_regions"], osm_section["split_parent_regions"]
        country_to_parent = {str(c).strip().upper(): str(p).strip() for p, c in split_parents.items()}
        nominal_entries: List[Tuple[str, str, str, str]] = []
        for geo_id, meta in sorted(unitary.items()):
            gid = str(geo_id).strip()
            rel = f"{gid}-latest.osm.pbf" if "/" in gid else f"europe/{gid}/{gid}-latest.osm.pbf"
            nominal_entries.append((str(meta["source_key"]), str(meta["country_iso2"]).upper(), gid, rel))
        for geo_id, src_key in sorted(osm_section["source_key_map"].items()):
            gid = str(geo_id).strip()
            p_id = gid.rsplit("/", 1)[0] if "/" in gid else ""
            country = str(split_parents[p_id]).upper() if p_id in split_parents else str(src_key).split("_", 1)[0].upper()
            p_slug = country_to_parent[country] if country in country_to_parent else ""
            rel = f"{gid}-latest.osm.pbf" if "/" in gid else (f"europe/{p_slug}/{gid}/{gid}-latest.osm.pbf" if p_slug else f"europe/{gid}-latest.osm.pbf")
            nominal_entries.append((str(src_key), country, gid, rel))
        nominal_entries.sort(key=lambda t: t[0])
        if offline:
            return [{
                "source_key": k, "country_iso2": c, "geofabrik_id": gid, "overlap_ratio": None,
                "upstream_url": f"https://download.geofabrik.de/{rel}", "md5_url": f"https://download.geofabrik.de/{rel}.md5",
                "remote_md5": None, "remote_size_bytes": None, "remote_etag": None, "remote_last_modified": None,
                "upstream_filename": f"{gid.rsplit('/', 1)[-1]}-latest.osm.pbf", "target_rel_path": f"osm/{k}__{gid.rsplit('/', 1)[-1]}-latest.osm.pbf",
                "discovery_status": "OFFLINE_SKIPPED", "reason": "offline_mode",
            } for k, c, gid, rel in nominal_entries], []
        index_url = str(osm_section["index_url"]).strip()
        try:
            idx_resp = http_get(index_url, timeout_sec) if http_get is not None else requests.get(index_url, timeout=(min(timeout_sec, 15.0), min(timeout_sec, 45.0)), allow_redirects=True, headers={"User-Agent": user_agent})
            if int(getattr(idx_resp, "status_code", 200)) >= 400:
                raise RuntimeError(f"[TOOL-DEVEX-10] HTTP {getattr(idx_resp, 'status_code', '?')} fetching Geofabrik index '{index_url}'.")
            index_geojson = idx_resp.json()
        except (requests.RequestException, OSError, ValueError, RuntimeError, KeyError) as exc:
            logger.warning(f"[TOOL-DEVEX-10] Geofabrik index '{index_url}' unreachable: {exc}")
            return [{
                "source_key": k, "country_iso2": c, "geofabrik_id": gid, "overlap_ratio": None,
                "upstream_url": f"https://download.geofabrik.de/{rel}", "md5_url": f"https://download.geofabrik.de/{rel}.md5",
                "remote_md5": None, "remote_size_bytes": None, "remote_etag": None, "remote_last_modified": None,
                "upstream_filename": f"{gid.rsplit('/', 1)[-1]}-latest.osm.pbf", "target_rel_path": f"osm/{k}__{gid.rsplit('/', 1)[-1]}-latest.osm.pbf",
                "discovery_status": "UNREACHABLE_SOURCE", "reason": str(exc),
            } for k, c, gid, rel in nominal_entries], []
        included, excluded = cls.filter_geofabrik_features_by_bbox(index_geojson, osm_section, target_bbox)
        catalog_countries = {str(m["country_iso2"]).strip().upper() for m in unitary.values()} | {str(c).strip().upper() for c in split_parents.values()}
        expected_countries = {str(c).strip().upper() for c in (active_countries or []) if str(c).strip() and str(c).strip() != "*"}
        if not included and (not expected_countries or bool(expected_countries & catalog_countries)):
            raise RuntimeError(
                f"[TOOL-DEVEX-10] Zero OSM Geofabrik extracts resolved for target_bbox={list(target_bbox)} "
                f"(active_countries={sorted(expected_countries)}, excluded={len(excluded)}); check Geofabrik index-v1.json IDs vs sources_catalog.yaml."
            )
        enriched: List[Dict[str, Any]] = []
        for item in included:
            src_key, pbf_url, md5_url = str(item["source_key"]), str(item["upstream_url"]), str(item["md5_url"])
            md5_hex, md5_fname, md5_err = cls.fetch_geofabrik_md5_sidecar(md5_url, timeout_sec=timeout_sec, user_agent=user_agent, http_get=http_get)
            head = cls._probe_http_head(pbf_url, timeout_sec=timeout_sec, user_agent=user_agent, http_head=http_head)
            head_fname = str(head["filename"]) if (head["ok"] and head["filename"]) else ""
            raw_fname = head_fname if (head_fname and not head_fname.lower().endswith("-latest.osm.pbf")) else (md5_fname or head_fname or Path(unquote(urlparse(pbf_url).path)).name)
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
