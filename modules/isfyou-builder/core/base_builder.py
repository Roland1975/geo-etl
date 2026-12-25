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


class BaseBuilder:
    """[BUILDER-ARCH-01] [BUILDER-BUILD-03] Base builder providing atomic IO, hygiene checks, and formatting."""

    def __init__(self, root_dir: Path, config: Dict[str, Any]) -> None:
        self.root_dir: Path = Path(root_dir).resolve()
        self.config: Dict[str, Any] = config

    def resolve_path(self, raw_path: str) -> Path:
        cand = Path(str(raw_path).strip())
        return cand if cand.is_absolute() else (self.root_dir / cand)

    def assert_confined_output_dir(self, out_dir: Path, label: str) -> Path:
        resolved_out = Path(out_dir).resolve()
        root_resolved = self.root_dir.resolve()
        if resolved_out == root_resolved or not resolved_out.is_relative_to(root_resolved):
            raise ValueError(
                f"[BUILDER-ARCH-01] Output directory '{label}' must stay strictly inside module root "
                f"'{root_resolved.as_posix()}': got '{resolved_out.as_posix()}'."
            )
        for key in ("sources.pins_root_dir", "sources.common_root_dir", "sources.ssot_root_dir", "paths.site_out_dir"):
            prot = self.resolve_path(str(self.config[key])).resolve()
            if resolved_out.is_relative_to(prot) or prot.is_relative_to(resolved_out):
                raise ValueError(
                    f"[BUILDER-ARCH-01] Output directory '{label}' ('{resolved_out.as_posix()}') "
                    f"overlaps protected directory '{key}' ('{prot.as_posix()}')."
                )
        return resolved_out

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
