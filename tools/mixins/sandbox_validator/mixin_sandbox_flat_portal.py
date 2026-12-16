# tools/mixins/sandbox_validator/mixin_sandbox_flat_portal.py

import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

_INACTIVE_PORTALS: Tuple[str, ...] = ("carto", "databricks", "snowflake")
_VALID_FLAT_CATEGORIES: Tuple[str, ...] = ("public", "private", "free_sample")
_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_BANNED_VIOLET_HEX: Tuple[str, ...] = ("#CC79A7", "#332288", "#882255")
_ZEBRA_CSS_RE = re.compile(r"nth-child|nth-of-type|\beven\b|\bodd\b", re.IGNORECASE)
_LINK_ATTR_RE = re.compile(r"""(?:href|src)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


class SandboxFlatPortalMixin:
    """[REG-EXP-04] [GLOBAL-ARC-10] [GLOBAL-ARC-27] Validates Datarade flat 01..06 layout, .txt parity, s3_upload_manifest & HTML portal links."""

    @classmethod
    def validate_flat_catalog_layout(
        cls: Any, release_dir: Path, portal: str, active_portals: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Enforces mono-portal sealing, flat data/{category}/{territory}/{SKU}/{file} layout and 1:1 .txt companion parity."""
        if portal != "datarade":
            return {"status": "SKIPPED", "reason": f"Portal '{portal}' is not Datarade flat layout"}
        rel_dir, portal_dir = Path(release_dir).resolve(), (Path(release_dir) / portal).resolve()
        data_dir, allowed = portal_dir / "data", (set(active_portals) if active_portals else {"datarade"})
        errs: List[str] = [f"inactive_portal_dir:{p}" for p in _INACTIVE_PORTALS if p not in allowed and ((rel_dir / p).exists() or (rel_dir / p).is_symlink())]
        if not data_dir.is_dir():
            raise FileNotFoundError(f"[REG-EXP-04] Missing Datarade flat data directory: {data_dir.as_posix()}")
        for d in sorted(data_dir.rglob("*")):
            if (d.is_dir() or d.is_symlink()) and d.name in ("canonical", "rollups"):
                errs.append(f"forbidden_legacy_dir:{d.relative_to(portal_dir).as_posix()}")
        data_files = sorted(p for p in data_dir.rglob("*") if p.is_file())
        if not data_files:
            errs.append("empty_flat_data_dir")
        pq_cnt, txt_cnt = 0, 0
        for fp in data_files:
            rel = fp.relative_to(portal_dir)
            rel_s = rel.as_posix()
            if len(rel.parts) != 5 or rel.parts[0] != "data" or rel.parts[1] not in _VALID_FLAT_CATEGORIES:
                errs.append(f"invalid_flat_path:{rel_s}")
            if "rollup_res8" in fp.name or "rollup_geo_res8" in fp.name or "_bool" in fp.name:
                errs.append(f"forbidden_flat_artifact:{rel_s}")
            if fp.suffix in (".parquet", ".geoparquet"):
                pq_cnt += 1
                txt_p = fp.with_suffix(".txt")
                if not txt_p.is_file() or txt_p.stat().st_size == 0:
                    errs.append(f"missing_companion_txt:{rel_s}")
            elif fp.suffix == ".txt":
                txt_cnt += 1
                if not (fp.with_suffix(".parquet").is_file() or fp.with_suffix(".geoparquet").is_file()):
                    errs.append(f"orphan_companion_txt:{rel_s}")
        if errs:
            raise ValueError(f"[REG-EXP-04] Datarade flat catalog layout validation failed ({len(errs)} issues): {errs[:8]}")
        return {"status": "PASS", "data_files": len(data_files), "parquet_files": pq_cnt, "txt_companions": txt_cnt}

    @classmethod
    def validate_s3_upload_manifest(cls: Any, portal_dir: Path, portal_manifest: Mapping[str, Any]) -> Dict[str, Any]:
        """Validates s3_upload_manifest.json artifact_role segregation, disk bijection and portal release_manifest.json role coherence."""
        p_dir = Path(portal_dir).resolve()
        s3_path = p_dir / "manifests" / "s3_upload_manifest.json"
        if not s3_path.is_file():
            raise FileNotFoundError(f"[REG-EXP-04] Missing Datarade S3 upload manifest: {s3_path.as_posix()}")
        s3_doc = json.loads(s3_path.read_text(encoding="utf-8"))
        files = s3_doc.get("files") if isinstance(s3_doc, Mapping) else None
        errs: List[str] = []
        if not isinstance(s3_doc, Mapping) or str(s3_doc.get("portal", "")).strip().lower() != "datarade":
            errs.append("invalid_s3_manifest_portal")
        if not isinstance(files, list) or len(files) == 0 or int(s3_doc.get("files_count", -1)) != len(files):
            errs.append("invalid_s3_files_count")
            files = []
        exp_deliv_cnt = int(s3_doc.get("deliverables_count", -1)) if isinstance(s3_doc, Mapping) else -1
        exp_qa_cnt = int(s3_doc.get("qa_companions_count", -1)) if isinstance(s3_doc, Mapping) else -1
        if exp_deliv_cnt + exp_qa_cnt != len(files):
            errs.append("s3_role_counts_sum_mismatch")
        deliv_paths, s3_paths, qa_targets, deliv_cnt, qa_cnt = set(), set(), [], 0, 0
        for entry in files:
            ep = str(entry.get("path", "")).strip() if isinstance(entry, Mapping) else ""
            role = str(entry.get("artifact_role", "")).strip() if isinstance(entry, Mapping) else ""
            s3_paths.add(ep)
            fp = p_dir / ep
            if role == "deliverable":
                deliv_cnt += 1
                deliv_paths.add(ep)
                uri, comp_p = entry.get("s3_uri"), entry.get("companion_txt_path")
                if entry.get("upload_to_client_s3") is not True or not isinstance(uri, str) or not uri.startswith("s3://") or not uri.endswith(f"/{ep}"):
                    errs.append(f"invalid_deliverable_s3_flags:{ep}")
                if not fp.is_file():
                    errs.append(f"missing_deliverable_file:{ep}")
                if fp.suffix in (".parquet", ".geoparquet"):
                    exp_txt = Path(ep).with_suffix(".txt").as_posix()
                    if comp_p != exp_txt or not (p_dir / exp_txt).is_file():
                        errs.append(f"invalid_deliverable_companion_txt:{ep}:{comp_p}")
                elif comp_p is not None:
                    errs.append(f"unexpected_companion_txt_for_non_parquet:{ep}:{comp_p}")
            elif role == "qa_companion_txt":
                qa_cnt += 1
                if entry.get("upload_to_client_s3") is not False or entry.get("s3_uri") is not None or not ep.endswith(".txt") or not fp.is_file():
                    errs.append(f"invalid_qa_companion_flags:{ep}")
                qa_targets.append((ep, str(entry.get("target_deliverable_path", "")).strip()))
            else:
                errs.append(f"invalid_s3_artifact_role:{ep}:{role}")
        errs.extend(f"qa_companion_unknown_target:{ep}:{tgt}" for ep, tgt in qa_targets if tgt not in deliv_paths)
        if deliv_cnt != exp_deliv_cnt or qa_cnt != exp_qa_cnt:
            errs.append(f"s3_role_counts_mismatch:{deliv_cnt}/{exp_deliv_cnt}:{qa_cnt}/{exp_qa_cnt}")
        disk_data: Set[str] = {fp.relative_to(p_dir).as_posix() for fp in (p_dir / "data").rglob("*") if fp.is_file()}
        if s3_paths != disk_data:
            errs.append(f"s3_manifest_disk_mismatch:missing={sorted(disk_data - s3_paths)[:3]}:extra={sorted(s3_paths - disk_data)[:3]}")
        for pe in portal_manifest.get("files", ()):
            pp = str(pe.get("path", "")).strip() if isinstance(pe, Mapping) else ""
            exp_role = "qa_companion_txt" if (pp.startswith("data/") and pp.endswith(".txt")) else ("deliverable" if pp.startswith("data/") else "portal_kit_doc")
            if str(pe.get("artifact_role", "")) != exp_role:
                errs.append(f"portal_manifest_role_mismatch:{pp}:{pe.get('artifact_role')!r}!={exp_role}")
        if errs:
            raise ValueError(f"[REG-EXP-04] Datarade S3 upload manifest validation failed ({len(errs)} issues): {errs[:8]}")
        return {"status": "PASS", "files_count": len(files), "deliverables_count": deliv_cnt, "qa_companions_count": qa_cnt}

    @classmethod
    def validate_html_portal_links(cls: Any, portal_dir: Path) -> Dict[str, Any]:
        """Validates docs/portal/ CSS/JS hygiene (0 zebra, 0 violet, 0 legacy CRS, 0 backtick JS) and 100% relative confined links."""
        p_dir = Path(portal_dir).resolve()
        portal_root = p_dir / "docs" / "portal"
        idx_p, css_p, js_p, errs = portal_root / "index.html", portal_root / "style.css", portal_root / "interactive_map.js", []
        if not idx_p.is_file(): errs.append("missing_portal_index_html")
        if not css_p.is_file(): errs.append("missing_portal_style_css")
        else:
            css_raw = css_p.read_text(encoding="utf-8")
            if _ZEBRA_CSS_RE.search(css_raw): errs.append("forbidden_zebra_css:docs/portal/style.css")
            if _BANNED_CRS_RE.search(css_raw): errs.append("banned_crs:docs/portal/style.css")
            if any(hx in css_raw.upper() for hx in _BANNED_VIOLET_HEX): errs.append("banned_violet_hex:docs/portal/style.css")
        if js_p.is_file():
            js_raw = js_p.read_text(encoding="utf-8")
            if _BANNED_CRS_RE.search(js_raw): errs.append("banned_crs:docs/portal/interactive_map.js")
            if any(hx in js_raw.upper() for hx in _BANNED_VIOLET_HEX): errs.append("banned_violet_hex:docs/portal/interactive_map.js")
            if "`" in js_raw: errs.append("raw_backtick_js:docs/portal/interactive_map.js")
        html_pages = sorted(portal_root.rglob("*.html")) if portal_root.is_dir() else []
        if not html_pages: errs.append("no_portal_html_pages")
        links_checked = 0
        for html_p in html_pages:
            raw, rel_html = html_p.read_text(encoding="utf-8"), html_p.relative_to(p_dir).as_posix()
            if _BANNED_CRS_RE.search(raw): errs.append(f"banned_crs:{rel_html}")
            if any(hx in raw.upper() for hx in _BANNED_VIOLET_HEX): errs.append(f"banned_violet_hex:{rel_html}")
            for raw_href in _LINK_ATTR_RE.findall(raw):
                href = raw_href.strip()
                if not href or href.startswith("#"): continue
                if href.startswith(("/", "http://", "https://", "file://", "mailto:", "javascript:")):
                    errs.append(f"non_relative_portal_link:{rel_html}:{href}")
                    continue
                target = href.split("#", 1)[0].split("?", 1)[0]
                if not target: continue
                resolved = (html_p.parent / target).resolve()
                links_checked += 1
                if not resolved.is_relative_to(p_dir): errs.append(f"escaped_portal_link:{rel_html}:{href}")
                elif not resolved.is_file(): errs.append(f"broken_portal_link:{rel_html}:{href}")
        if errs:
            raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Datarade HTML portal validation failed ({len(errs)} issues): {errs[:8]}")
        return {"status": "PASS", "html_pages": len(html_pages), "links_checked": links_checked}

    @classmethod
    def validate_flat_portal_suite(
        cls: Any, release_dir: Path, portal: str, portal_manifest: Mapping[str, Any], active_portals: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Runs the complete Datarade flat catalog, S3 upload manifest and HTML portal link validation suite."""
        if portal != "datarade":
            return {"status": "SKIPPED", "reason": f"Portal '{portal}' does not use Datarade flat portal suite"}
        p_dir = Path(release_dir) / portal
        return {
            "status": "PASS",
            "layout": cls.validate_flat_catalog_layout(release_dir, portal, active_portals=active_portals),
            "s3_manifest": cls.validate_s3_upload_manifest(p_dir, portal_manifest),
            "html_portal": cls.validate_html_portal_links(p_dir),
            "business_sql": cls.validate_datarade_business_sql_duckdb(p_dir),
        }
