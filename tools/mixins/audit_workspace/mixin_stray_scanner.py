# tools/mixins/audit_workspace/mixin_stray_scanner.py

from pathlib import Path
import shutil
from typing import Any, List, Mapping, Optional, Tuple
import yaml

_DEFAULT_STRAY_RULES_CACHE: Optional[Tuple[Tuple[str, ...], Tuple[str, ...]]] = None

BASE_MIXIN_SUBDIRS: Tuple[str, ...] = (
    "core/mixins/base_processor",
    "core/mixins/base_mapreduce",
    "executors/mixins/base_executor",
)


class StrayScannerMixin:
    """[GLOBAL-ARC-31] & [GLOBAL-ARC-52] Detects and purges legacy files and empty deleted package directories."""

    @staticmethod
    def _load_stray_rules(root_dir: Optional[Path] = None, rules_path: Optional[Path] = None) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
        global _DEFAULT_STRAY_RULES_CACHE
        use_default_cache = False
        if rules_path is not None:
            target = Path(rules_path)
            if not target.is_file():
                raise FileNotFoundError(f"[GLOBAL-ARC-31] [GLOBAL-ARC-27] Audit rules file not found: {target}")
        else:
            local_rp = (Path(root_dir) / "config/audit_rules.yaml") if root_dir is not None else None
            if local_rp is not None and local_rp.is_file():
                target = local_rp
            else:
                if _DEFAULT_STRAY_RULES_CACHE is not None:
                    return _DEFAULT_STRAY_RULES_CACHE
                target = Path(__file__).resolve().parents[3] / "config/audit_rules.yaml"
                if not target.is_file():
                    raise FileNotFoundError(f"[GLOBAL-ARC-31] [GLOBAL-ARC-27] Default audit rules file not found: {target}")
                use_default_cache = True
        try:
            doc = yaml.safe_load(target.read_text(encoding="utf-8"))
            if not isinstance(doc, dict) or not isinstance(doc["stray_scanner"], dict):
                raise ValueError(f"[GLOBAL-ARC-31] [GLOBAL-ARC-27] Invalid 'stray_scanner' mapping in {target}")
            sec = doc["stray_scanner"]
            leg, t_subs = sec["legacy_files_to_eliminate"], sec["tool_mixin_subdirs"]
            if not isinstance(leg, list) or not isinstance(t_subs, list):
                raise ValueError(f"[GLOBAL-ARC-31] [GLOBAL-ARC-27] Invalid list fields in 'stray_scanner' ({target})")
            parsed = (tuple(str(p) for p in leg), tuple(str(d) for d in t_subs))
            if use_default_cache:
                _DEFAULT_STRAY_RULES_CACHE = parsed
            return parsed
        except (yaml.YAMLError, KeyError, TypeError) as exc:
            raise ValueError(f"[GLOBAL-ARC-31] [GLOBAL-ARC-27] Invalid audit rules in {target}: {exc}") from exc

    @staticmethod
    def resolve_expected_mixin_subdirs(
        config: Optional[Mapping[str, Any]] = None, root_dir: Optional[Path] = None, rules_path: Optional[Path] = None
    ) -> Tuple[str, ...]:
        _, tool_subdirs = StrayScannerMixin._load_stray_rules(root_dir=root_dir, rules_path=rules_path)
        if config is None:
            from config.settings import CONFIG
            active_cfg: Mapping[str, Any] = CONFIG
        else:
            active_cfg = config
        from core.utils.utils_dag_routing import get_all_dag_stage_ids

        stage_dirs = tuple(f"core/mixins/{sid}" for sid in sorted(get_all_dag_stage_ids(active_cfg)))
        return BASE_MIXIN_SUBDIRS + stage_dirs + tool_subdirs

    @staticmethod
    def collect_stray_files(
        root_dir: Path, clean_stray: bool = False, rules_path: Optional[Path] = None
    ) -> Tuple[List[Path], List[str]]:
        legacy_files, _ = StrayScannerMixin._load_stray_rules(root_dir=root_dir, rules_path=rules_path)
        for rel_pkg in ("core", "executors", "tools", "tests"):
            pkg_root = root_dir / rel_pkg
            if not pkg_root.exists():
                continue
            for sub in sorted(pkg_root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                if sub.is_dir() and sub.name != "__pycache__" and not ({"modules", "orchestrator"} & set(sub.relative_to(root_dir).parts)):
                    for pyc in sub.glob("__pycache__"):
                        shutil.rmtree(pyc, ignore_errors=True)
                    if not any(sub.iterdir()):
                        sub.rmdir()

        stray: List[Path] = [
            root_dir / p for p in legacy_files if not ({"modules", "orchestrator"} & set(Path(p).parts)) and (root_dir / p).exists()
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
