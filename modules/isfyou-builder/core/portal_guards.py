# core/portal_guards.py
"""[BUILDER-BUILD-03] [BUILDER-PUB-04] [BUILDER-SITE-02] Canonical IP content guards and mini-portal rewrite helpers."""

import csv
import html
import io
import json
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from core.base_builder import BANNED_CRS_RE, BANNED_VIOLET_HEX_CODES

_VERTICAL_SKU_PAT = r"\bV[1-6]_(?:PROPTECH|RETAIL|MOBILITY|INSURANCE|INDUSTRY_LOGISTICS|LOGISTICS|CROSSBORDER)[A-Z0-9_]*\b"
_AWS_CLI_PAT = r"\baws\s+(?:s3\s+(?:sync|cp|mv|rm|ls|mb|rb|presign|website)|s3api|sts|iam|configure)\b"
CANONICAL_CONTENT_GUARDS: Tuple[Tuple[str, str, re.Pattern[str]], ...] = (
    ("forbidden_private_offer_content", "PRIVATE_OFFER content", re.compile(r"\bPRIVATE_OFFER\b", re.IGNORECASE)),
    ("forbidden_vertical_sku_content", "private vertical SKU", re.compile(_VERTICAL_SKU_PAT, re.IGNORECASE)),
    ("forbidden_aws_key_content", "AWS key prefix", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z_]{4,}\b")),
    ("forbidden_legacy_s3_content", "legacy eu-west-1 S3 reference", re.compile(r"s3://geo-etl-commercial-eu-west-1|\beu-west-1\b", re.IGNORECASE)),
    ("forbidden_aws_cli_content", "S3 CLI command", re.compile(_AWS_CLI_PAT, re.IGNORECASE)),
)
FORBIDDEN_CONTENT_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = tuple((code, pat) for code, _lbl, pat in CANONICAL_CONTENT_GUARDS)
PUBLIC_FORBIDDEN_PARTS: Tuple[str, ...] = (
    ".vscode", ".devcontainer", ".dockerignore", "Dockerfile", "docker-compose.yml",
    "Makefile", "makefiles", "missions", "isfyou-site.txt", "portal_build.ini", ".env",
)
PUBLIC_FORBIDDEN_EXTS: Tuple[str, ...] = (".parquet", ".geoparquet", ".gpkg", ".gz", ".db", ".sqlite", ".pem", ".key")
PUBLIC_FORBIDDEN_PRIVATE_TOKENS: Tuple[str, ...] = (
    "private", "v1_proptech", "v2_retail", "v3_mobility", "v4_insurance", "v5_logistics", "v6_crossborder",
)
PUBLIC_TEXT_SCAN_SUFFIXES: Tuple[str, ...] = (".html", ".css", ".js", ".xml", ".svg", ".txt", ".md")
DATARADE_TEXT_SCAN_SUFFIXES: Tuple[str, ...] = (".md", ".json", ".csv", ".geojson", ".html", ".txt", ".svg", ".css", ".js")
GENERAL_ASSET_PREFIXES: Tuple[str, ...] = ("01_", "02_", "03_", "04_", "06_")

BREADCRUMB_RE = re.compile(r'<nav class="breadcrumb"[^>]*>.*?</nav>', re.IGNORECASE | re.DOTALL)
EULA_LINK_RE = re.compile(r"(?:\.\./){4,5}legal/DIRECT_B2B_EULA_TEMPLATE\.md")
PARENT_INDEX_HREF_RE = re.compile(r'href="(\.\./(?:\.\./){0,2}index\.html)"')
HTML_LINK_RE = re.compile(r'(?:href|src)="([^"]+)"', re.IGNORECASE)

PORTAL_SKU_BY_KIND: Mapping[str, str] = {"free_sample": "FREE_SAMPLE", "public": "PRO_FULL"}
PUBLIC_PARENT_LINK_MAPS: Mapping[str, Mapping[str, str]] = {
    "free_sample": {"../../../index.html": "../../index.html", "../../index.html": "../index.html", "../index.html": "../index.html"},
    "public": {"../../../index.html": "../../../index.html", "../../index.html": "../../index.html", "../index.html": "../index.html"},
}
DATARADE_PARENT_LINK_MAP: Mapping[str, str] = {
    "../../../index.html": "../../listings/README.md", "../../index.html": "../../listings/README.md", "../index.html": "index.html",
}


def assert_datarade_content_clean(content: str, rel: str) -> None:
    """Enforce canonical IP content guards against a staged Datarade text file."""
    for _code, label, pattern in CANONICAL_CONTENT_GUARDS:
        if pattern.search(content):
            raise ValueError(f"[BUILDER-BUILD-03] Forbidden {label} detected in '{rel}'.")


def validate_datarade_staged_file(fpath: Path, out_dir: Path, assert_hygiene: Callable[[str, str], None]) -> None:
    """Validate path, extension, CRS/palette hygiene, and IP content of one staged Datarade file."""
    rel_path = fpath.relative_to(out_dir)
    rel = rel_path.as_posix()
    if fpath.suffix.lower() in (".parquet", ".geoparquet"):
        raise ValueError(f"[BUILDER-BUILD-03] Forbidden Parquet file in Datarade kit: '{rel}'.")
    if fpath.name == "s3_upload_manifest.json":
        raise ValueError(f"[BUILDER-BUILD-03] Forbidden s3_upload_manifest.json in Datarade kit: '{rel}'.")
    if "private_offer" in rel.lower() or any(part.lower() == "private" for part in rel_path.parts):
        raise ValueError(f"[BUILDER-BUILD-03] Forbidden private path in Datarade kit: '{rel}'.")
    if fpath.suffix.lower() in DATARADE_TEXT_SCAN_SUFFIXES:
        txt = fpath.read_text(encoding="utf-8")
        assert_hygiene(txt, rel)
        assert_datarade_content_clean(txt, rel)


def audit_public_tree(src_dir: Path, required_files: Sequence[str], max_bytes: int) -> Tuple[List[str], int, int]:
    """Scan a staged public portal tree for required files, IP/content leaks, and broken HTML links."""
    violations: List[str] = [f"missing_required:{req}" for req in required_files if not (src_dir / req).is_file()]
    src_resolved, html_files, files_checked = src_dir.resolve(), [], 0
    for item in sorted(src_dir.rglob("*")):
        rel_path = item.relative_to(src_dir)
        rel, parts_low = rel_path.as_posix(), {p.lower() for p in rel_path.parts}
        violations.extend(f"forbidden_dev_artifact:{rel}" for forb in PUBLIC_FORBIDDEN_PARTS if forb.lower() in parts_low)
        if not item.is_file():
            continue
        files_checked += 1
        low_rel, suffix_low = rel.lower(), item.suffix.lower()
        if any(low_rel.endswith(ext) for ext in PUBLIC_FORBIDDEN_EXTS):
            violations.append(f"forbidden_extension:{rel}")
        if any(tok in low_rel for tok in PUBLIC_FORBIDDEN_PRIVATE_TOKENS):
            violations.append(f"forbidden_private_leak:{rel}")
        if (size_b := item.stat().st_size) > max_bytes:
            violations.append(f"oversized_public_asset:{rel} ({size_b} B)")
        if suffix_low in PUBLIC_TEXT_SCAN_SUFFIXES:
            txt = item.read_text(encoding="utf-8", errors="replace")
            if BANNED_CRS_RE.search(txt):
                violations.append(f"banned_crs:{rel}")
            if any(hx in txt.upper() for hx in BANNED_VIOLET_HEX_CODES):
                violations.append(f"banned_violet:{rel}")
            violations.extend(f"{code}:{rel}" for code, pat in FORBIDDEN_CONTENT_PATTERNS if pat.search(txt))
            if suffix_low == ".html":
                html_files.append(item)

    for html_p in html_files:
        html_rel = html_p.relative_to(src_dir).as_posix()
        for raw_ref in HTML_LINK_RE.findall(html_p.read_text(encoding="utf-8")):
            ref = raw_ref.strip()
            if not ref or ref.startswith(("http://", "https://", "mailto:", "#", "data:")):
                continue
            if not (clean_ref := ref.split("#", 1)[0].split("?", 1)[0]):
                continue
            if clean_ref.startswith("/"):
                violations.append(f"non_relative_link:{html_rel}->{ref}")
                continue
            target = (html_p.parent / clean_ref).resolve()
            if not target.is_relative_to(src_resolved):
                violations.append(f"escaped_link:{html_rel}->{ref}")
            elif not target.exists():
                violations.append(f"broken_link:{html_rel}->{ref}")
    return violations, files_checked, len(html_files)


def filter_public_data_dictionary(src_csv: Path) -> str:
    """Read upstream DATA_DICTIONARY.csv and strip the private verticals_pipe column."""
    if not src_csv.is_file():
        raise FileNotFoundError(f"[BUILDER-BUILD-03] Missing upstream DATA_DICTIONARY.csv: '{src_csv.as_posix()}'.")
    with src_csv.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        fieldnames, rows = list(reader.fieldnames or []), list(reader)
    clean_cols = [c for c in fieldnames if c != "verticals_pipe"]
    if not clean_cols or not rows:
        raise ValueError(f"[BUILDER-BUILD-03] Empty or invalid DATA_DICTIONARY.csv: '{src_csv.as_posix()}'.")
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=clean_cols, lineterminator="\n")
    writer.writeheader()
    writer.writerows({c: row.get(c, "") for c in clean_cols} for row in rows)
    return buf.getvalue()


def filter_public_territory_geojson(src_geojson: Path, allowed_slugs: Set[str]) -> Dict[str, Any]:
    """Filter upstream territory_boundaries.geojson to allowlisted public/sample territory slugs."""
    if not src_geojson.is_file():
        raise FileNotFoundError(f"[BUILDER-BUILD-03] Missing upstream territory_boundaries.geojson: '{src_geojson.as_posix()}'.")
    gj_doc = json.loads(src_geojson.read_text(encoding="utf-8"))
    if not isinstance(gj_doc, dict) or not isinstance(gj_doc.get("features"), list):
        raise ValueError(f"[BUILDER-BUILD-03] Invalid GeoJSON payload in '{src_geojson.as_posix()}'.")
    filtered = [
        f for f in gj_doc["features"]
        if isinstance(f, dict) and isinstance(f.get("properties"), dict) and str(f["properties"].get("territory_slug", "")).strip() in allowed_slugs
    ]
    found_slugs = {str(f["properties"]["territory_slug"]).strip() for f in filtered}
    if allowed_slugs - found_slugs:
        raise ValueError(f"[BUILDER-BUILD-03] Missing allowed territories in GeoJSON: {sorted(allowed_slugs - found_slugs)}.")
    return {**gj_doc, "features": filtered}


def copy_allowlisted_datarade_assets(
    datarade_dir: Path, catalog: Mapping[str, Any], out_dir: Path, copy_file: Callable[[Path, Path], Path],
) -> int:
    """Copy allowlisted general visuals, dataset/sample maps, and route-filtered portal previews."""
    assets_src = datarade_dir / "assets"
    if not assets_src.is_dir():
        raise FileNotFoundError(f"[BUILDER-BUILD-03] Missing upstream assets directory: '{assets_src.as_posix()}'.")
    assets_count = 0
    for item in [p for p in sorted(assets_src.iterdir()) if p.is_file() and p.suffix.lower() in (".png", ".svg")]:
        if item.name.startswith(GENERAL_ASSET_PREFIXES) or item.name in ("05_map_samples.png", "05_map_samples.svg"):
            copy_file(item, out_dir / "assets" / item.name)
            assets_count += 1
    for ds in catalog["public_datasets"]:
        copied = [copy_file(c, out_dir / "assets" / c.name) for k in ("map_png_source", "map_svg_source") if (c := datarade_dir / str(ds[k])).is_file()]
        if not copied:
            raise FileNotFoundError(f"[BUILDER-BUILD-03] Missing public dataset map visual for '{ds['slug']}'.")
        assets_count += len(copied)
    allowed_routes = tuple(str(e["route_id"]).strip() for e in (*catalog["public_datasets"], *catalog["public_samples"]))
    portal_assets_src = datarade_dir / "docs" / "portal" / "assets"
    if portal_assets_src.is_dir():
        for item in [p for p in sorted(portal_assets_src.iterdir()) if p.is_file() and p.suffix.lower() in (".png", ".svg")]:
            if any(item.name.startswith(f"{r}_") for r in allowed_routes):
                copy_file(item, out_dir / "assets" / "portal_previews" / item.name)
                assets_count += 1
    return assets_count


def build_mini_portal_breadcrumb(mode: str, html_name: str, html_stem: str, title: str) -> str:
    """Build exact mini-portal navigation breadcrumb HTML for public or Datarade modes."""
    esc_title, esc_stem, is_idx = html.escape(title), html.escape(html_stem), html_name == "index.html"
    lbl = "Interactive Mini-Portal" if mode == "public_pro_full" else esc_title
    tail = f'<span class="crumb-current">{lbl}</span>' if is_idx else (
        f'<a href="index.html">{lbl}</a><span class="sep">/</span><span class="crumb-current">{esc_stem}</span>'
    )
    if mode == "public_pro_full":
        return (
            '<nav class="breadcrumb" aria-label="Breadcrumb"><a href="../../../index.html">Home</a><span class="sep">/</span>'
            f'<a href="../../index.html">Datasets</a><span class="sep">/</span><a href="../index.html">{esc_title}</a><span class="sep">/</span>{tail}</nav>'
        )
    if mode == "public_free_sample":
        return (
            '<nav class="breadcrumb" aria-label="Breadcrumb"><a href="../../index.html">Home</a>'
            f'<span class="sep">/</span><a href="../index.html">Free Samples</a><span class="sep">/</span>{tail}</nav>'
        )
    if mode == "datarade_free_sample":
        return f'<nav class="breadcrumb" aria-label="Breadcrumb"><a href="../../listings/README.md">Datarade Kit</a><span class="sep">/</span>{tail}</nav>'
    raise ValueError(f"[BUILDER-BUILD-03] Unsupported mini-portal breadcrumb mode: '{mode}'.")


def copy_and_rewrite_mini_portal(
    datarade_dir: Path, entry_cfg: Mapping[str, Any], out_dir: Path, portal_kind: str,
    copy_file: Callable[[Path, Path], Path], write_text: Callable[[Path, str, bool], Path],
    breadcrumb_mode: str, portal_link_map: Optional[Mapping[str, str]] = None,
    parent_link_map: Optional[Mapping[str, str]] = None, eula_target: Optional[str] = None,
    dst_rel_override: Optional[str] = None,
) -> List[str]:
    """Copy a FREE_SAMPLE or PRO_FULL mini-portal (HTML/CSS/JS/SVG/.txt QA only) and rewrite links."""
    if portal_kind not in PORTAL_SKU_BY_KIND:
        raise ValueError(f"[BUILDER-BUILD-03] Unsupported public mini-portal kind: '{portal_kind}'.")
    slug, t_slug = str(entry_cfg["slug"]).strip(), str(entry_cfg["territory_slug"]).strip()
    r_id, title, sku_id = str(entry_cfg["route_id"]).strip(), str(entry_cfg["title"]).strip(), str(entry_cfg["sku_id"]).strip()
    expected_sku = PORTAL_SKU_BY_KIND[portal_kind]
    if "PRIVATE" in sku_id.upper() or sku_id != expected_sku:
        raise ValueError(
            f"[BUILDER-BUILD-03] Forbidden or mismatched sku_id '{sku_id}' for portal_kind '{portal_kind}' (expected '{expected_sku}')."
        )
    if dst_rel_override is None:
        portal_entry_rel, entry_rel_p = str(entry_cfg["portal_entry_rel"]).strip(), Path(str(entry_cfg["portal_entry_rel"]).strip())
        if not portal_entry_rel or entry_rel_p.is_absolute() or ".." in entry_rel_p.parts or entry_rel_p.name != "index.html":
            raise ValueError(f"[BUILDER-BUILD-03] Unsafe or invalid portal_entry_rel '{portal_entry_rel}' for '{slug}'.")
        dst_rel_dir = entry_rel_p.parent
    else:
        dst_rel_dir, portal_entry_rel = Path(dst_rel_override), f"{Path(dst_rel_override).as_posix()}/index.html"
    src_subpath, src_sub_p = str(entry_cfg["source_portal_subpath"]).strip(), Path(str(entry_cfg["source_portal_subpath"]).strip())
    if not src_subpath or src_sub_p.is_absolute() or ".." in src_sub_p.parts:
        raise ValueError(f"[BUILDER-BUILD-03] Unsafe source_portal_subpath '{src_subpath}' for '{slug}'.")
    src_portal_root, src_portal_dir = datarade_dir / "docs" / "portal", datarade_dir / src_sub_p
    if not src_portal_dir.is_dir():
        raise FileNotFoundError(f"[BUILDER-BUILD-03] Missing upstream mini-portal directory: '{src_portal_dir.as_posix()}'.")
    if (depth := len(dst_rel_dir.parts)) < 1:
        raise ValueError(f"[BUILDER-BUILD-03] Invalid mini-portal depth for '{portal_entry_rel}'.")
    root_prefix, dst_portal_dir = "../" * depth, (out_dir / dst_rel_dir).resolve()
    if not dst_portal_dir.is_relative_to(out_dir.resolve()):
        raise ValueError(f"[BUILDER-BUILD-03] Mini-portal destination escapes public dist root: '{portal_entry_rel}'.")
    dst_portal_dir.mkdir(parents=True, exist_ok=True)
    for asset_name in ("style.css", "interactive_map.js"):
        if (src_portal_root / asset_name).is_file():
            copy_file(src_portal_root / asset_name, dst_portal_dir / asset_name)
    for src_dir_cand, glob_pat, sub_dst in (
        (src_portal_root / "assets", f"{r_id}_*.svg", "assets"),
        (datarade_dir / "data" / portal_kind / t_slug / sku_id, "*.txt", "qa"),
    ):
        if src_dir_cand.is_dir():
            for src_f in sorted(src_dir_cand.glob(glob_pat)):
                copy_file(src_f, dst_portal_dir / sub_dst / src_f.name)

    qa_re = re.compile(rf"(?:\.\./){{4,5}}data/{re.escape(portal_kind)}/{re.escape(t_slug)}/{re.escape(sku_id)}/")
    resolved_eula = eula_target if eula_target is not None else f"{root_prefix}data/eula/DIRECT_B2B_EULA_TEMPLATE.md"
    resolved_parent = parent_link_map if parent_link_map is not None else PUBLIC_PARENT_LINK_MAPS[portal_kind]
    written_rel_pages: List[str] = []
    for html_f in sorted(src_portal_dir.glob("*.html")):
        rewritten = (
            html_f.read_text(encoding="utf-8").replace("../../../style.css", "style.css")
            .replace("../../../interactive_map.js", "interactive_map.js").replace("../../../assets/", "assets/")
        )
        rewritten = EULA_LINK_RE.sub(resolved_eula, qa_re.sub("qa/", rewritten))
        for src_sub, dst_sub in (portal_link_map or {}).items():
            rewritten = rewritten.replace(f"../../../{src_sub}/", f"{root_prefix}{dst_sub}/")
        rewritten = PARENT_INDEX_HREF_RE.sub(lambda m: f'href="{resolved_parent[m.group(1)]}"', rewritten)
        crumb_html = build_mini_portal_breadcrumb(breadcrumb_mode, html_f.name, html_f.stem, title)
        rewritten = BREADCRUMB_RE.sub(lambda _m: crumb_html, rewritten, count=1)
        write_text(dst_portal_dir / html_f.name, rewritten, True)
        written_rel_pages.append(f"{dst_rel_dir.as_posix()}/{html_f.name}")
    if portal_entry_rel not in written_rel_pages:
        raise FileNotFoundError(f"[BUILDER-BUILD-03] Mini-portal '{slug}' ({portal_kind}) did not produce '{portal_entry_rel}'.")
    return written_rel_pages
