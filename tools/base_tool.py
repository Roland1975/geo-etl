# tools/base_tool.py

import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional

from config.settings import CONFIG, StrictConfig
from core.utils.utils_logging_cli import (
    get_latest_doc_version,
    resolve_current_build_id,
    resolve_ssot_dir,
)

logger = logging.getLogger(__name__)


class BaseCLITool:
    """
    [GLOBAL-ARC-27], [GLOBAL-ARC-31], [TOOL-DEVEX-01], [TOOL-DEVEX-02], [TOOL-DEVEX-03], [TOOL-DEVEX-04], [TOOL-DEVEX-05],
    [TOOL-DEVEX-06], [TOOL-DEVEX-07], [TOOL-DEVEX-08], [TOOL-DEVEX-09], [TOOL-DEVEX-10], [TOOL-DEVEX-11], [TOOL-DEVEX-12],
    [TOOL-DEVEX-13], [TOOL-DEVEX-14], [TOOL-DEVEX-15] & [TOOL-DEVEX-16]
    Base OOP CLI Tool centralizing root directory resolution, StrictConfig binding, doc version discovery, and atomic IO/SHA-256 helpers.
    """
    def __init__(
        self,
        root_dir: Path = Path("."),
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.root_dir: Path = root_dir
        self.config: StrictConfig = (
            config
            if isinstance(config, StrictConfig)
            else StrictConfig(config if config is not None else CONFIG)
        )

    def get_latest_version(self) -> str:
        return get_latest_doc_version(self.root_dir / "docs")

    def resolve_ssot_dir(self) -> Path:
        return resolve_ssot_dir(self.root_dir)

    def get_current_build_id(self, batch_dir: Optional[Path] = None) -> str:
        return resolve_current_build_id(self.root_dir, batch_dir=batch_dir)

    def execute(self, *args: Any, **kwargs: Any) -> Any:
        return None

    @staticmethod
    def atomic_write_text(path: Path, content: str, rule_tag: str = "[GLOBAL-ARC-31]") -> None:
        """[GLOBAL-ARC-31] [GLOBAL-ARC-27] Atomically writes UTF-8 text via pid-scoped temp file and os.replace."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.parent / f".{path.name}.tmp.{os.getpid()}"
        try:
            tmp.write_text(content, encoding="utf-8")
            os.replace(tmp, path)
        except Exception as exc:
            tmp.unlink(missing_ok=True)
            logger.error(f"{rule_tag} [GLOBAL-ARC-27] Failed atomic write {path}: {exc}")
            raise RuntimeError(f"{rule_tag} [GLOBAL-ARC-27] Failed atomic write {path}: {exc}") from exc

    @classmethod
    def atomic_write_json(cls, path: Path, payload: Any, rule_tag: str = "[GLOBAL-ARC-31]") -> None:
        """[GLOBAL-ARC-31] [GLOBAL-ARC-27] Atomically writes deterministic sorted-key JSON via atomic_write_text."""
        cls.atomic_write_text(path, json.dumps(payload, indent=2, sort_keys=True) + "\n", rule_tag=rule_tag)

    @staticmethod
    def sha256_file(path: Path, chunk_size: int = 1048576) -> str:
        """[GLOBAL-ARC-31] Computes streamed SHA-256 hex digest of a binary file."""
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(chunk_size), b""):
                h.update(chunk)
        return h.hexdigest()