# core/portal_guards.py
"""[BUILDER-BUILD-03] [BUILDER-PUB-04] [BUILDER-SITE-02] Canonical IP content guards and mini-portal rewrite helpers."""

import csv
import io
import json
from pathlib import Path
import re
import struct
from typing import Any, Callable, Dict, List, Mapping, Sequence, Set, Tuple

from core.base_builder import BANNED_CRS_RE, BANNED_VIOLET_HEX_CODES
from core.mini_portal_rewriter import (
    BREADCRUMB_RE as BREADCRUMB_RE,
    DATARADE_PARENT_LINK_MAP as DATARADE_PARENT_LINK_MAP,
    EULA_LINK_RE as EULA_LINK_RE,
    PARENT_INDEX_HREF_RE as PARENT_INDEX_HREF_RE,
    PORTAL_SKU_BY_KIND as PORTAL_SKU_BY_KIND,
    PUBLIC_PARENT_LINK_MAPS as PUBLIC_PARENT_LINK_MAPS,
    build_mini_portal_breadcrumb as build_mini_portal_breadcrumb,
    copy_and_rewrite_mini_portal as copy_and_rewrite_mini_portal,
)

_VERTICAL_SKU_PAT = r"\bV[1-6]_(?:PROPTECH|RETAIL|MOBILITY|INSURANCE|INDUSTRY_LOGISTICS|LOGISTICS|CROSSBORDER)[A-Z0-9_]*\b"
_AWS_CLI_PAT = r"\baws\s+(?:s3\s+(?:sync|cp|mv|rm|ls|mb|rb|presign|website)|s3api|sts|iam|configure)\b"
_HOST_PATH_PAT = r"(?:/(?:home|Users|datadisk)/|(?<![A-Za-z0-9._-])/site_out(?:/|\b)|\b[A-Za-z]:\\)"
_AWS_SECRET_PAT = r"\.aws[/\\](?:credentials|config)\b|\b(?:accessKeys|aws_access_key_id|aws_secret_access_key|aws_session_token)\b"
_CONTAINER_PATH_PAT = r"(?:(?<![A-Za-z0-9._-])/app/|(?i:\bdocker\.sock\b))"
CANONICAL_CONTENT_GUARDS: Tuple[Tuple[str, str, re.Pattern[str]], ...] = (
    ("forbidden_private_offer_content", "PRIVATE_OFFER content", re.compile(r"\bPRIVATE_OFFER\b", re.IGNORECASE)),
    ("forbidden_vertical_sku_content", "private vertical SKU", re.compile(_VERTICAL_SKU_PAT, re.IGNORECASE)),
    ("forbidden_aws_key_content", "AWS key prefix", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z_]{4,}\b")),
    ("forbidden_legacy_s3_content", "legacy eu-west-1 S3 reference", re.compile(r"s3://geo-etl-commercial-eu-west-1|\beu-west-1\b", re.IGNORECASE)),
    ("forbidden_aws_cli_content", "S3 CLI command", re.compile(_AWS_CLI_PAT, re.IGNORECASE)),
    ("forbidden_private_badge_css", "private badge CSS selector", re.compile(r"\.badge-private\b", re.IGNORECASE)),
    ("forbidden_host_path_content", "host filesystem path", re.compile(_HOST_PATH_PAT)),
    ("forbidden_aws_secret_content", "AWS credentials or secret token", re.compile(_AWS_SECRET_PAT, re.IGNORECASE)),
    ("forbidden_pem_key_content", "PEM private key header", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----", re.IGNORECASE)),
    ("forbidden_container_path_content", "container internal path", re.compile(_CONTAINER_PATH_PAT)),
)
FORBIDDEN_CONTENT_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = tuple((code, pat) for code, _lbl, pat in CANONICAL_CONTENT_GUARDS)
FORBIDDEN_SECRET_FILENAME_RE = re.compile(r"(?:accesskeys|credentials).*\.csv$", re.IGNORECASE)
PUBLIC_FORBIDDEN_PARTS: Tuple[str, ...] = (
    ".vscode", ".devcontainer", ".dockerignore", "Dockerfile", "docker-compose.yml",
    "Makefile", "makefiles", "missions", "isfyou-site.txt", "portal_build.ini", ".env",
    ".git", ".aws", "AGENTS.md", "meta_prompt.yaml", "agent_harness_contract.yaml",
    "mypy.ini", "pytest.ini", "datarade_editorial_manifest.json", "s3_upload_manifest.json",
    "ssot_manifest.json", "common_manifest.json", "release.json",
)
DATARADE_FORBIDDEN_PARTS: Tuple[str, ...] = tuple(p for p in PUBLIC_FORBIDDEN_PARTS if p != "datarade_editorial_manifest.json")
PUBLIC_FORBIDDEN_EXTS: Tuple[str, ...] = (".parquet", ".geoparquet", ".gpkg", ".gz", ".db", ".sqlite", ".pem", ".key")
PUBLIC_FORBIDDEN_PRIVATE_TOKENS: Tuple[str, ...] = (
    "private", "v1_proptech", "v2_retail", "v3_mobility", "v4_insurance", "v5_logistics", "v6_crossborder",
)
PUBLIC_TEXT_SCAN_SUFFIXES: Tuple[str, ...] = (
    ".html", ".css", ".js", ".xml", ".svg", ".txt", ".md",
    ".json", ".csv", ".geojson", ".yaml", ".yml",
)
DATARADE_TEXT_SCAN_SUFFIXES: Tuple[str, ...] = PUBLIC_TEXT_SCAN_SUFFIXES
GENERAL_ASSET_PREFIXES: Tuple[str, ...] = ("01_", "02_", "03_", "04_", "06_")

HTML_LINK_RE = re.compile(r"""(?<![A-Za-z0-9_-])(?:href|src)\s*=\s*(?:"([^"]+)"|'([^']+)')""", re.IGNORECASE)
LOGO_REL_PATH = "assets/img/logo.jpeg"
LOGO_MAX_BYTES = 100_000
LOGO_MIN_WIDTH = 360
LOGO_MIN_HEIGHT = 100
LOGO_MIN_RATIO = 3.4
LOGO_MAX_RATIO = 3.8
JPEG_SOF_MARKERS: Tuple[int, ...] = (0xC0, 0xC1, 0xC2)


def parse_jpeg_dimensions(payload: bytes, source_label: str = LOGO_REL_PATH) -> Tuple[int, int]:
    """Parse (width, height) from a JPEG SOF0/SOF1/SOF2 frame header using Python stdlib only."""
    n = len(payload)
    if n < 4 or payload[:2] != b"\xff\xd8":
        raise ValueError(f"[BUILDER-PUB-04] Invalid JPEG header in '{source_label}': missing SOI marker.")
    pos = 2
    while pos < n:
        if payload[pos] != 0xFF:
            raise ValueError(f"[BUILDER-PUB-04] Invalid JPEG marker alignment in '{source_label}' at byte {pos}.")
        while pos < n and payload[pos] == 0xFF:
            pos += 1
        if pos >= n:
            break
        marker = payload[pos]
        pos += 1
        if marker in (0xD9, 0xDA):
            break
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            continue
        if marker == 0x00 or pos + 2 > n:
            raise ValueError(f"[BUILDER-PUB-04] Truncated or invalid JPEG marker 0x{marker:02X} in '{source_label}'.")
        (seg_len,) = struct.unpack(">H", payload[pos : pos + 2])
        if seg_len < 2 or pos + seg_len > n:
            raise ValueError(f"[BUILDER-PUB-04] Invalid JPEG segment length ({seg_len}) in '{source_label}' for marker 0x{marker:02X}.")
        if marker in JPEG_SOF_MARKERS:
            if seg_len < 7:
                raise ValueError(f"[BUILDER-PUB-04] Truncated JPEG SOF{marker - 0xC0} segment in '{source_label}' (len={seg_len}).")
            height, width = struct.unpack(">HH", payload[pos + 3 : pos + 7])
            if width <= 0 or height <= 0:
                raise ValueError(f"[BUILDER-PUB-04] Non-positive JPEG dimensions ({width}x{height}) in '{source_label}'.")
            return int(width), int(height)
        pos += seg_len
    raise ValueError(f"[BUILDER-PUB-04] No supported JPEG SOF0/SOF1/SOF2 marker found in '{source_label}'.")


def audit_public_logo(src_dir: Path, logo_rel: str = LOGO_REL_PATH) -> List[str]:
    """Audit public JPEG logo byte size, stdlib SOF0/SOF1/SOF2 dimensions, and aspect ratio."""
    logo_path = src_dir / logo_rel
    if not logo_path.is_file():
        return [f"missing_logo:{logo_rel}"]
    payload = logo_path.read_bytes()
    violations: List[str] = []
    if len(payload) > LOGO_MAX_BYTES:
        violations.append(f"oversized_logo:{logo_rel} ({len(payload)} B > {LOGO_MAX_BYTES} B)")
    try:
        width, height = parse_jpeg_dimensions(payload, logo_rel)
    except ValueError as exc:
        violations.append(f"invalid_logo_jpeg:{logo_rel} ({exc})")
        return violations
    if width < LOGO_MIN_WIDTH or height < LOGO_MIN_HEIGHT:
        violations.append(f"undersized_logo_dimensions:{logo_rel} ({width}x{height} < {LOGO_MIN_WIDTH}x{LOGO_MIN_HEIGHT})")
    ratio = width / height
    if not (LOGO_MIN_RATIO <= ratio <= LOGO_MAX_RATIO):
        violations.append(f"invalid_logo_aspect_ratio:{logo_rel} ({ratio:.4f} outside [{LOGO_MIN_RATIO:.1f}, {LOGO_MAX_RATIO:.1f}])")
    return violations


def assert_datarade_content_clean(content: str, rel: str) -> None:
    """Enforce canonical IP content guards against a staged Datarade text file."""
    for _code, label, pattern in CANONICAL_CONTENT_GUARDS:
        if pattern.search(content):
            raise ValueError(f"[BUILDER-BUILD-03] Forbidden {label} detected in '{rel}'.")


def validate_datarade_staged_file(fpath: Path, out_dir: Path, assert_hygiene: Callable[[str, str], None]) -> None:
    """Validate path, extension, secret filename, CRS/palette hygiene, and IP content of one staged Datarade file."""
    rel_path = fpath.relative_to(out_dir)
    rel = rel_path.as_posix()
    if fpath.is_symlink():
        raise ValueError(f"[BUILDER-BUILD-03] Forbidden symlink in Datarade kit: '{rel}'.")
    parts_low = {p.lower() for p in rel_path.parts}
    for forb in DATARADE_FORBIDDEN_PARTS:
        if forb.lower() in parts_low:
            raise ValueError(f"[BUILDER-BUILD-03] Forbidden {forb} in Datarade kit: '{rel}'.")
    low_rel, suffix_low = rel.lower(), fpath.suffix.lower()
    if suffix_low in (".parquet", ".geoparquet"):
        raise ValueError(f"[BUILDER-BUILD-03] Forbidden Parquet file in Datarade kit: '{rel}'.")
    if any(low_rel.endswith(ext) for ext in PUBLIC_FORBIDDEN_EXTS):
        raise ValueError(f"[BUILDER-BUILD-03] Forbidden extension in Datarade kit: '{rel}'.")
    if FORBIDDEN_SECRET_FILENAME_RE.search(fpath.name):
        raise ValueError(f"[BUILDER-BUILD-03] Forbidden secret CSV filename in Datarade kit: '{rel}'.")
    if any(tok in low_rel for tok in PUBLIC_FORBIDDEN_PRIVATE_TOKENS):
        raise ValueError(f"[BUILDER-BUILD-03] Forbidden private path in Datarade kit: '{rel}'.")
    if suffix_low in DATARADE_TEXT_SCAN_SUFFIXES:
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
        if item.is_symlink():
            violations.append(f"forbidden_symlink:{rel}")
            continue
        if not item.is_file():
            continue
        files_checked += 1
        low_rel, suffix_low = rel.lower(), item.suffix.lower()
        if any(low_rel.endswith(ext) for ext in PUBLIC_FORBIDDEN_EXTS):
            violations.append(f"forbidden_extension:{rel}")
        if FORBIDDEN_SECRET_FILENAME_RE.search(item.name):
            violations.append(f"forbidden_secret_filename:{rel}")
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
        for match in HTML_LINK_RE.finditer(html_p.read_text(encoding="utf-8")):
            ref = (match.group(1) or match.group(2) or "").strip()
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
    if (src_dir / LOGO_REL_PATH).is_file():
        violations.extend(audit_public_logo(src_dir))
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
