# tests/mixin_builder_fixture.py

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, Dict, List

from tests.fixture_payloads import (
    BUILD_ID,
    CANONICAL_COMMON_FILES,
    GTFS_OPERATORS,
    LEGAL_DOCS,
    PUBLIC_SVG_NAMES,
    RELEASE_ID,
    build_common_manifest,
    build_common_payloads,
    build_release_pin_doc,
    build_territory_features,
    write_mini_portals,
)


class BuilderFixtureMixin:
    """[BUILDER-ARCH-01] [BUILDER-BUILD-03] Hermetic fixture factory for isfyou-builder unit tests."""

    @staticmethod
    def seal_common_bundle(ws: Path, gtfs_count: int = 13, ssot_sha: str = "") -> str:
        """Computes canonical file digests and seals common_manifest.json and release.json."""
        common_dir = ws / f"data/common/{RELEASE_ID}_{BUILD_ID}"
        pin_path = ws / f"data/pins/{RELEASE_ID}/release.json"
        pin_doc = json.loads(pin_path.read_text(encoding="utf-8"))
        active_ssot_sha = ssot_sha or str(pin_doc["ssot_bundle_sha256"])

        files_entries: List[Dict[str, Any]] = []
        total_bytes = 0
        for rel in sorted(CANONICAL_COMMON_FILES):
            raw = (common_dir / rel).read_bytes()
            sha = hashlib.sha256(raw).hexdigest()
            files_entries.append({"path": rel, "sha256": sha, "size_bytes": len(raw)})
            total_bytes += len(raw)

        agg_payload = "\n".join(f"{e['path']}:{e['sha256']}" for e in files_entries)
        bundle_sha = hashlib.sha256(agg_payload.encode("utf-8")).hexdigest()
        common_manifest = build_common_manifest(
            files_entries, total_bytes, bundle_sha, gtfs_count, active_ssot_sha, pin_doc
        )
        (common_dir / "common_manifest.json").write_text(
            json.dumps(common_manifest, indent=2, sort_keys=True), encoding="utf-8"
        )
        pin_doc["common_bundle_sha256"] = bundle_sha
        pin_doc["ssot_bundle_sha256"] = active_ssot_sha
        pin_path.write_text(json.dumps(pin_doc, indent=2, sort_keys=True), encoding="utf-8")
        return bundle_sha

    @staticmethod
    def create_hermetic_workspace(tmp_path: Path, with_ssot: bool = True) -> Path:
        """Builds an isolated workspace under tmp_path with the sealed (v1.03.01, b775-lot327.2) triangle."""
        repo_root = Path(__file__).resolve().parent.parent
        ws = tmp_path / "ws_builder"
        ws.mkdir(parents=True, exist_ok=True)

        for rel in ("config/ini/portal_build.ini", "config/site_public_catalog.yaml"):
            dst = ws / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(repo_root / rel, dst)
        for rel_dir in ("config/static", "config/templates"):
            shutil.copytree(repo_root / rel_dir, ws / rel_dir)

        logo_dst = ws / "config/static/img/logo.jpeg"
        if not logo_dst.is_file():
            logo_dst.parent.mkdir(parents=True, exist_ok=True)
            logo_dst.write_bytes(b"\xff\xd8\xff\xe0MOCKJPEG")

        pin_dir = ws / f"data/pins/{RELEASE_ID}"
        datarade = pin_dir / f"exports/release_{RELEASE_ID}/datarade"
        for sub in ("manifests", "legal", "assets", "docs/portal/assets"):
            (datarade / sub).mkdir(parents=True, exist_ok=True)

        features = build_territory_features()
        gj_text = json.dumps({"type": "FeatureCollection", "crs_name": "OGC:CRS84", "features": features})
        rm_text = json.dumps({"catalog_version": RELEASE_ID, "drop_date": "2026-12-23", "crs": "OGC:CRS84"})
        (datarade / "manifests/territory_boundaries.geojson").write_text(gj_text, encoding="utf-8")
        (datarade / "manifests/release_manifest.json").write_text(rm_text, encoding="utf-8")
        for fname, txt in LEGAL_DOCS.items():
            (datarade / "legal" / fname).write_text(txt, encoding="utf-8")

        svg_stub = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900"></svg>\n'
        for svg_name in PUBLIC_SVG_NAMES:
            (datarade / "assets" / svg_name).write_text(svg_stub, encoding="utf-8")
        (datarade / "assets/01_layers_res12.png").write_bytes(b"\x89PNG\r\n\x1a\nMOCKPNG")
        (datarade / "docs/portal/style.css").write_text(
            "body{background:#0B1120;color:#F8FAFC;}\n.badge-public{color:#22D3EE;}.badge-private{color:#F59E0B;}.badge-free_sample{color:#EC4899;}\n",
            encoding="utf-8",
        )
        (datarade / "docs/portal/interactive_map.js").write_text("(function(){'use strict';})();\n", encoding="utf-8")
        (datarade / "docs/portal/assets/dr_be_v1_proptech_m1.png").write_bytes(b"\x89PNG\r\n\x1a\nPRIVPNG")
        write_mini_portals(datarade)

        common_dir = ws / f"data/common/{RELEASE_ID}_{BUILD_ID}"
        for sub in ("catalog", "exports_meta", "legal"):
            (common_dir / sub).mkdir(parents=True, exist_ok=True)
        for rel, content in build_common_payloads(features, rm_text).items():
            (common_dir / rel).write_text(content, encoding="utf-8")

        ssot_sha = hashlib.sha256(f"AGENTS.md:{BUILD_ID}".encode("utf-8")).hexdigest()
        pin_doc = build_release_pin_doc(ssot_sha)
        (pin_dir / "release.json").write_text(json.dumps(pin_doc, indent=2, sort_keys=True), encoding="utf-8")
        BuilderFixtureMixin.seal_common_bundle(ws, gtfs_count=len(GTFS_OPERATORS), ssot_sha=ssot_sha)

        if with_ssot:
            ssot_dir = ws / f"data/ssot/{BUILD_ID}"
            ssot_dir.mkdir(parents=True, exist_ok=True)
            (ssot_dir / "ssot_manifest.json").write_text(
                json.dumps({"build_id": BUILD_ID, "bundle_sha256": ssot_sha, "file_count": 1, "scope": "portable"}),
                encoding="utf-8",
            )

        site_out = tmp_path / "isfyou_site_out"
        (site_out / ".git").mkdir(parents=True, exist_ok=True)
        (site_out / ".git/HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        return ws
