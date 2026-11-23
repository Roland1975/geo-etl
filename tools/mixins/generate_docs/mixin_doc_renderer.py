# tools/mixins/generate_docs/mixin_doc_renderer.py

import logging
from pathlib import Path
import shutil
from typing import Any, Dict, List
from jinja2 import Environment, FileSystemLoader
import yaml

logger = logging.getLogger(__name__)


class DocRendererMixin:
    """[GLOBAL-ARC-4], [GLOBAL-ARC-31] & [GLOBAL-ARC-52] Orthogonal Jinja2 HTML Time Capsule renderer mixin."""

    @staticmethod
    def _group_steps_by_dag(
        steps: List[Dict[str, Any]], active_dag: str = ""
    ) -> List[Dict[str, Any]]:
        if not steps:
            return []
        from config.settings import CONFIG
        from core.utils.dag.dag_registry import get_dag_spec, list_registered_dags

        registered_dags = list_registered_dags(CONFIG)
        prefix_map: Dict[str, str] = {"global": "GLOBAL"}
        for d_name in registered_dags:
            prefix_map[d_name] = str(get_dag_spec(CONFIG, d_name)["prefix"]).strip().upper()
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for step in steps:
            step_id = str(step.get("id", ""))
            raw_dag = str(step.get("dag", "")).strip().lower()
            dag_id = raw_dag if raw_dag else ("global" if step_id == "pre_flight" else "iso")
            grouped.setdefault(dag_id, []).append(step)
        ordered_dags: List[str] = ["global"] if "global" in grouped else []
        for d_name in registered_dags:
            if d_name in grouped and d_name not in ordered_dags:
                ordered_dags.append(d_name)
        for d_name in sorted(grouped):
            if d_name not in ordered_dags:
                ordered_dags.append(d_name)
        dag_groups: List[Dict[str, Any]] = []
        for dag_id in ordered_dags:
            g_steps = grouped[dag_id]
            pfx = prefix_map.get(dag_id, dag_id.upper())
            title = (
                "Shared Pre-Flight & Global Configuration"
                if dag_id == "global"
                else f"DAG {pfx} ({dag_id})"
            )
            dag_groups.append(
                {
                    "dag": dag_id,
                    "prefix": pfx,
                    "title": title,
                    "is_active": bool(active_dag and dag_id == active_dag),
                    "steps": g_steps,
                    "config_steps": [s for s in g_steps if s.get("ini_keys")],
                }
            )
        return dag_groups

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
            doc_meta = data.setdefault("document", {})
            doc_meta["version"] = version
            if tpl_f in ("pipeline.html.j2", "configuration.html.j2"):
                active_dag = str(doc_meta.get("active_dag", "")).strip().lower()
                dag_prefix = str(doc_meta.get("dag_prefix", "")).strip().upper()
                if not active_dag:
                    active_dag, dag_prefix = cls._detect_capsule_dag(run_dir)
                    if active_dag:
                        doc_meta["active_dag"] = active_dag
                        doc_meta["dag_prefix"] = dag_prefix
                raw_steps = data.get("steps", [])
                steps_list = raw_steps if isinstance(raw_steps, list) else []
                data["active_dag"] = active_dag
                data["dag_prefix"] = dag_prefix
                data["dag_groups"] = cls._group_steps_by_dag(steps_list, active_dag=active_dag)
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