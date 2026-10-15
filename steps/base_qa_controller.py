# steps/base_qa_controller.py
# VERSION ID: 01

import logging
import yaml
from pathlib import Path
from typing import Dict, Any, Optional, Type
from jinja2 import Environment, FileSystemLoader

logger = logging.getLogger(__name__)


class BaseQAController:
    """
    [GLOBAL-ARC-31] & [UI-PORTAL-01] Pure OOP Base Controller for Quality Assurance (Alias 40).
    Centralizes Jinja2 template rendering, Fail-Fast I/O handling [GLOBAL-ARC-27],
    and DAG role audit YAML resolution (supporting both current run and '_stable' fallback directories).
    """
    def __init__(
        self,
        run_name: str,
        base_dir: Path,
        role_dirs: Optional[Dict[str, Path]] = None,
        out_dir: Optional[Path] = None,
        env_cls: Type[Environment] = Environment
    ) -> None:
        self.run_name = run_name
        self.base_dir = base_dir
        self.role_dirs: Dict[str, Path] = role_dirs if role_dirs is not None else {}
        self.out_dir = out_dir if out_dir is not None else (base_dir / "data" / "runs" / run_name / "alias_40__qa")
        self.templates_dir = self.base_dir / "steps" / "templates"
        self.env = env_cls(loader=FileSystemLoader(str(self.templates_dir)))

    @staticmethod
    def resolve_role_audit_yaml(role_dir: Path) -> Optional[Path]:
        """
        [REG-GEN-SRC-01] Resolves audit_<alias>.yaml in both active run directories (<alias>)
        and fallback sanctuaries (<alias>_stable).
        """
        alias_name = role_dir.name
        candidates = [role_dir / f"audit_{alias_name}.yaml"]
        if alias_name.endswith("_stable"):
            base_alias = alias_name[:-7]
            candidates.append(role_dir / f"audit_{base_alias}.yaml")
        for candidate in candidates:
            if candidate.exists():
                return candidate
        yaml_matches = sorted(role_dir.glob("audit_*.yaml"))
        return yaml_matches[0] if yaml_matches else None

    @classmethod
    def read_role_yaml_from_dirs(cls, role_dirs: Dict[str, Path], role: str) -> Dict[str, Any]:
        """
        [TOOL-AUDIT-02] & [TOOL-AUDIT-05] Reads and parses the YAML audit artifact for a given QA role.
        """
        if role not in role_dirs or not role_dirs[role].exists():
            return {}
        role_dir = role_dirs[role]
        yaml_path = cls.resolve_role_audit_yaml(role_dir)
        if yaml_path is None:
            return {}
        with open(yaml_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        return data if isinstance(data, dict) else {}

    def read_role_yaml(self, role: str) -> Dict[str, Any]:
        return self.read_role_yaml_from_dirs(self.role_dirs, role)

    def render_to_file(self, template_name: str, output_path: Path, **context: Any) -> Path:
        """
        [UI-PORTAL-01] & [GLOBAL-ARC-27] Renders a Jinja2 template to disk with strict Fail-Fast error bubbling.
        """
        try:
            template = self.env.get_template(template_name)
            html_content = template.render(**context)
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(html_content)
            return output_path
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Error writing QA HTML output '{output_path}': {e}")
            raise e