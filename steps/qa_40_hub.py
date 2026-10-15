# steps/qa_40_hub.py
# VERSION ID: 10

import logging
import duckdb
from pathlib import Path
from typing import Dict, Any

from core.logic_40_qa_hub import QAHubExtractor
from steps.base_qa_controller import BaseQAController

logger = logging.getLogger(__name__)


def run_qa_hub(
    config: Dict[str, Any],
    run_name: str,
    base_dir: Path,
    conn: duckdb.DuckDBPyConnection,
    role_dirs: Dict[str, Path],
    out_dir: Path
) -> None:
    """
    [UI-PORTAL-02] & [GLOBAL-ARC-31] Orchestrates the extraction and Jinja2 rendering of the QA Hub & Spoke
    via BaseQAController.
    """
    logger.info("   🎯 Triggering Accessibility QA Hub & Spoke [UI-PORTAL-02]...")

    run_dir = base_dir / "data" / "runs" / run_name
    try:
        toi_name = str(config["global.toi_name"])
    except KeyError:
        toi_name = "default"

    active_res = int(config["global.active_h3_resolution"]) if "global.active_h3_resolution" in config else 9
    costing = "pedestrian"
    contour = 15
    limit = 5

    try:
        extractor = QAHubExtractor(conn)
        context = extractor.extract_hub_context(
            run_dir,
            role_dirs,
            toi_name,
            costing=costing,
            contour=contour,
            limit=limit,
            active_res=active_res
        )

        # [GLOBAL-ARC-27] Strict Fail-Fast Enforcement
        if "error" in context:
            error_msg = (
                f"[GLOBAL-ARC-27] QA Hub generation aborted: {context['error']} "
                f"(Required {costing}_{contour}m profile missing)."
            )
            logger.error(f"   ❌ {error_msg}")
            raise FileNotFoundError(error_msg)

        controller = BaseQAController(
            run_name=run_name,
            base_dir=base_dir,
            role_dirs=role_dirs,
            out_dir=out_dir
        )

        # 1. Render Central Hub Dashboard
        controller.render_to_file(
            "qa_hub_index.html.j2",
            out_dir / "qa_hub_index.html",
            **context
        )

        # 2. Render Individual Spoke Details
        for origin in context["origins"]:
            spoke_filename = f"qa_spoke_{origin['origin_h3_str']}.html"
            controller.render_to_file(
                "qa_spoke_detail.html.j2",
                out_dir / spoke_filename,
                run_id=context["run_id"],
                costing=context["costing"],
                contour=context["contour"],
                origin=origin
            )

        logger.info(
            f"   ✅ QA Hub generated successfully with \033[1;92m{len(context['origins'])}\033[0m individual Spoke details."
        )

    except Exception as e:
        logger.error(f"Critical failure during QA Hub generation: {str(e)}")
        raise e