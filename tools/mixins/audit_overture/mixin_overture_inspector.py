# tools/mixins/audit_overture/mixin_overture_inspector.py

import logging
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)


class OvertureInspectorMixin:
    """[TOOL-DEVEX-03] & [GLOBAL-ARC-27] Resolves target Overture Data Lake dataset directories."""

    @staticmethod
    def _resolve_target_datasets(release_dir: Path, dataset_override: Optional[str]) -> List[Path]:
        if not release_dir.exists() or not release_dir.is_dir():
            logger.error(f"[GLOBAL-ARC-27] Overture release directory does not exist: {release_dir.as_posix()}")
            raise FileNotFoundError(
                f"[GLOBAL-ARC-27] Overture release directory does not exist: {release_dir.as_posix()}"
            )

        clean_ds = (dataset_override or "").strip()
        if clean_ds:
            ds_dir = release_dir / clean_ds
            if not ds_dir.exists() or not ds_dir.is_dir() or not list(ds_dir.glob("*.parquet")):
                logger.error(f"[GLOBAL-ARC-27] Target dataset directory missing or empty: {ds_dir.as_posix()}")
                raise FileNotFoundError(
                    f"[GLOBAL-ARC-27] Target dataset directory missing or has no Parquet files: {ds_dir.as_posix()}"
                )
            return [ds_dir]

        dataset_dirs = [d for d in sorted(release_dir.iterdir()) if d.is_dir() and list(d.glob("*.parquet"))]
        if not dataset_dirs:
            logger.error(f"[GLOBAL-ARC-27] No dataset subdirectories found in: {release_dir.as_posix()}")
            raise FileNotFoundError(
                f"[GLOBAL-ARC-27] No dataset subdirectories with *.parquet files found in: {release_dir.as_posix()}"
            )
        return dataset_dirs