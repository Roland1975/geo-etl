# core/base_builder.py

import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, Tuple

BANNED_VIOLET_HEX_CODES: Tuple[str, ...] = ("#CC79A7", "#332288", "#882255")
BANNED_CRS_RE = re.compile(r"\b(?:EPSG:(?:4326|3812)|WGS\s*84)\b", re.IGNORECASE)
SAFE_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


class BaseBuilder:
    """[BUILDER-ARCH-01] [BUILDER-BUILD-03] Base builder providing atomic IO, hygiene checks, and formatting."""

    def __init__(self, root_dir: Path, config: Dict[str, Any]) -> None:
        self.root_dir: Path = Path(root_dir).resolve()
        self.config: Dict[str, Any] = config

    def resolve_path(self, raw_path: str) -> Path:
        cand = Path(str(raw_path).strip())
        return cand if cand.is_absolute() else (self.root_dir / cand)

    def assert_confined_output_dir(self, out_dir: Path, label: str) -> Path:
        raw_out = Path(out_dir)
        if raw_out.is_symlink():
            raise ValueError(
                f"[BUILDER-ARCH-01] Output directory '{label}' must not be a symlink: '{raw_out.as_posix()}'."
            )
        dist_root = (self.root_dir / "data" / "isfyou-builder" / "dist").resolve()
        resolved_out = raw_out.resolve()
        if resolved_out == dist_root or not resolved_out.is_relative_to(dist_root):
            raise ValueError(
                f"[BUILDER-ARCH-01] Output directory '{label}' must stay strictly inside '{dist_root.as_posix()}': "
                f"got '{resolved_out.as_posix()}'."
            )
        for key in ("sources.pins_root_dir", "sources.common_root_dir", "sources.ssot_root_dir", "paths.site_out_dir"):
            prot = self.resolve_path(str(self.config[key])).resolve()
            if resolved_out.is_relative_to(prot) or prot.is_relative_to(resolved_out):
                raise ValueError(
                    f"[BUILDER-ARCH-01] Output directory '{label}' ('{resolved_out.as_posix()}') "
                    f"overlaps protected directory '{key}' ('{prot.as_posix()}')."
                )
        return resolved_out

    @staticmethod
    def validate_safe_slug(raw_slug: str, label: str = "slug") -> str:
        slug = str(raw_slug).strip()
        if not SAFE_SLUG_RE.fullmatch(slug):
            raise ValueError(
                f"[BUILDER-BUILD-03] Unsafe {label} '{raw_slug}' (expected [A-Za-z0-9][A-Za-z0-9_-]*)."
            )
        return slug

    @staticmethod
    def resolve_confined_subpath(
        root_dir: Path, raw_rel: str, label: str, single_filename: bool = False,
    ) -> Path:
        rel = str(raw_rel).strip()
        if not rel or "\\" in rel or "\x00" in rel:
            raise ValueError(f"[BUILDER-BUILD-03] Unsafe relative path for '{label}': '{raw_rel}'.")
        rel_p = Path(rel)
        if rel_p.is_absolute() or ".." in rel_p.parts:
            raise ValueError(f"[BUILDER-BUILD-03] Path traversal or absolute path forbidden for '{label}': '{raw_rel}'.")
        if single_filename and ("/" in rel or len(rel_p.parts) != 1 or rel_p.name in ("", ".", "..")):
            raise ValueError(f"[BUILDER-BUILD-03] Expected single filename for '{label}': '{raw_rel}'.")
        root_res = Path(root_dir).resolve()
        cur = root_res
        for part in rel_p.parts:
            cur = cur / part
            if cur.is_symlink():
                raise ValueError(f"[BUILDER-BUILD-03] Forbidden symlink in '{label}': '{raw_rel}'.")
        cand = root_res / rel_p
        if cand.is_symlink():
            raise ValueError(f"[BUILDER-BUILD-03] Forbidden symlink in '{label}': '{raw_rel}'.")
        resolved = cand.resolve()
        if resolved == root_res or not resolved.is_relative_to(root_res):
            raise ValueError(
                f"[BUILDER-BUILD-03] Path '{label}' ('{raw_rel}') escapes root '{root_res.as_posix()}'."
            )
        return resolved

    def assert_text_hygiene(self, content: str, label: str) -> None:
        if BANNED_CRS_RE.search(content):
            raise ValueError(
                f"[BUILDER-BUILD-03] Banned legacy CRS detected in '{label}' (use OGC:CRS84)."
            )
        upper_txt = content.upper()
        for hex_code in BANNED_VIOLET_HEX_CODES:
            if hex_code.upper() in upper_txt:
                raise ValueError(
                    f"[BUILDER-BUILD-03] Banned violet hex '{hex_code}' detected in '{label}'."
                )

    def atomic_write_text(self, out_path: Path, content: str, check_hygiene: bool = True) -> Path:
        if check_hygiene:
            self.assert_text_hygiene(content, out_path.as_posix())
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.parent / f".{out_path.name}.tmp.{os.getpid()}"
        try:
            tmp_path.write_text(content, encoding="utf-8")
            os.replace(tmp_path, out_path)
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            raise RuntimeError(
                f"[BUILDER-BUILD-03] Failed atomic text write '{out_path.as_posix()}': {exc}"
            ) from exc
        return out_path

    def atomic_write_json(self, out_path: Path, payload: Any) -> Path:
        return self.atomic_write_text(
            out_path,
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            check_hygiene=False,
        )

    @staticmethod
    def sha256_file(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def copy_file_clean(src: Path, dst: Path) -> Path:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return dst

    @staticmethod
    def format_compact_count(value: int) -> str:
        if value >= 1_000_000:
            return f"{value / 1_000_000.0:.2f}M"
        if value >= 1_000:
            return f"{value / 1_000.0:.1f}k"
        return str(value)
