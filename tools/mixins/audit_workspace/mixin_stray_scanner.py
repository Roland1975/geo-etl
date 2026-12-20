# tools/mixins/audit_workspace/mixin_stray_scanner.py

from pathlib import Path
import shutil
from typing import Any, Dict, List, Mapping, Optional, Tuple
import yaml

_STRAY_RULES: Dict[str, Any] = yaml.safe_load((Path(__file__).resolve().parents[3] / "config/audit_rules.yaml").read_text(encoding="utf-8"))["stray_scanner"]
LEGACY_FILES_TO_ELIMINATE: Tuple[str, ...] = tuple(str(p) for p in _STRAY_RULES["legacy_files_to_eliminate"])

BASE_MIXIN_SUBDIRS: Tuple[str, ...] = (
    "core/mixins/base_processor",
    "core/mixins/base_mapreduce",
    "executors/mixins/base_executor",
)

TOOL_MIXIN_SUBDIRS: Tuple[str, ...] = tuple(str(d) for d in _STRAY_RULES["tool_mixin_subdirs"])


class StrayScannerMixin:
    """[GLOBAL-ARC-31] & [GLOBAL-ARC-52] Detects and purges legacy files and empty deleted package directories."""

    @staticmethod
    def resolve_expected_mixin_subdirs(config: Optional[Mapping[str, Any]] = None) -> Tuple[str, ...]:
        from config.settings import CONFIG
        from core.utils.utils_dag_routing import get_all_dag_stage_ids

        active_cfg = config if config is not None else CONFIG
        stage_dirs = tuple(f"core/mixins/{sid}" for sid in sorted(get_all_dag_stage_ids(active_cfg)))
        return BASE_MIXIN_SUBDIRS + stage_dirs + TOOL_MIXIN_SUBDIRS

    @staticmethod
    def collect_stray_files(
        root_dir: Path, clean_stray: bool = False
    ) -> Tuple[List[Path], List[str]]:
        for rel_pkg in ("core", "executors", "tools", "tests"):
            pkg_root = root_dir / rel_pkg
            if not pkg_root.exists():
                continue
            for sub in sorted(pkg_root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                if sub.is_dir() and sub.name != "__pycache__":
                    for pyc in sub.glob("__pycache__"):
                        shutil.rmtree(pyc, ignore_errors=True)
                    if not any(sub.iterdir()):
                        sub.rmdir()

        stray: List[Path] = [
            root_dir / p for p in LEGACY_FILES_TO_ELIMINATE if (root_dir / p).exists()
        ]
        for m_rel in ("core/mixins", "executors/mixins", "tools/mixins"):
            m_root = root_dir / m_rel
            if m_root.exists():
                for flat_f in sorted(m_root.glob("*.py")):
                    if flat_f.name != "__init__.py" and flat_f not in stray:
                        stray.append(flat_f)

        cleaned: List[str] = []
        if clean_stray and stray:
            for sf in list(stray):
                rel_s = sf.relative_to(root_dir).as_posix()
                sf.unlink(missing_ok=True)
                cleaned.append(rel_s)
            stray = [p for p in stray if p.exists()]
        return stray, cleaned


EXPECTED_MIXIN_SUBDIRS: Tuple[str, ...] = StrayScannerMixin.resolve_expected_mixin_subdirs()
