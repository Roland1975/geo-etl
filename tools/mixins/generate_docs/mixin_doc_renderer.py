# tools/mixins/generate_docs/mixin_doc_renderer.py
# VERSION ID: 06

import logging
from pathlib import Path
import shutil
from typing import Any, Dict
from jinja2 import Environment, FileSystemLoader
import yaml

logger = logging.getLogger(__name__)


class DocRendererMixin:
    """[GLOBAL-ARC-4] & [GLOBAL-ARC-31] Orthogonal Jinja2 HTML Time Capsule renderer mixin."""

    @classmethod
    def generate_html_docs(
        cls: Any,
        run_dir: Path,
        version: str,
        root_dir: Path = Path("."),
        refresh_yaml: bool = False,
    ) -> None:
        if not str(version).strip().startswith("v"):
            raise ValueError(f"[GLOBAL-ARC-4] [GLOBAL-ARC-27] Invalid documentation version '{version}'.")
        yaml_dir, html_dir, md_out_dir = run_dir / "yaml", run_dir / "html", run_dir / "md"
        tpl_dir = (
            (root_dir / "tools/templates")
            if (root_dir / "tools/templates").exists()
            else Path("tools/templates")
        )
        if not tpl_dir.exists():
            raise FileNotFoundError(
                f"[GLOBAL-ARC-4] [GLOBAL-ARC-27] Required templates directory {tpl_dir.as_posix()} does not exist."
            )
        if refresh_yaml:
            cls._populate_yaml_capsule(run_dir, version, root_dir)
        html_dir.mkdir(parents=True, exist_ok=True)
        md_out_dir.mkdir(parents=True, exist_ok=True)
        env = Environment(loader=FileSystemLoader(str(tpl_dir)))
        yaml_targets = [
            (yaml_dir / "parquet_contracts.yaml", "parquet_contracts.html.j2", "parquet_contracts.html"),
            (yaml_dir / "pipeline.yaml", "pipeline.html.j2", "pipeline.html"),
            (yaml_dir / "specs.yaml", "specs.html.j2", "specs.html"),
            (yaml_dir / "pipeline.yaml", "configuration.html.j2", "configuration.html"),
        ]
        md_sources = cls._collect_md_sources(root_dir)
        nav_links = [
            {"href": "README.html", "label": "README"},
            {"href": "pipeline.html", "label": "Pipeline"},
            {"href": "specs.html", "label": "Specs"},
            {"href": "parquet_contracts.html", "label": "Contracts"},
            {"href": "configuration.html", "label": "Config (INI)"},
            *[{"href": out_n, "label": lbl} for _, out_n, lbl in md_sources if out_n != "README.html"],
        ]
        for y_path, tpl_f, out_f in yaml_targets:
            if not y_path.exists():
                raise FileNotFoundError(f"[GLOBAL-ARC-4] Missing YAML source {y_path.name}.")
            data: Dict[str, Any] = yaml.safe_load(y_path.read_text(encoding="utf-8")) or {}
            data.setdefault("document", {})["version"] = version
            (html_dir / out_f).write_text(env.get_template(tpl_f).render(data), encoding="utf-8")
        md_tpl = env.get_template("markdown_doc.html.j2")
        for md_p, out_h, lbl in md_sources:
            shutil.copy2(md_p, md_out_dir / md_p.name)
            rendered = cls.render_markdown_to_html(md_p.read_text(encoding="utf-8"))
            (html_dir / out_h).write_text(
                md_tpl.render(
                    title=lbl,
                    version=version,
                    source_path=md_p.as_posix(),
                    current_file=out_h,
                    nav_links=nav_links,
                    content_html=rendered,
                ),
                encoding="utf-8",
            )