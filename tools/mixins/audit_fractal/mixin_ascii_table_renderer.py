# tools/mixins/audit_fractal/mixin_ascii_table_renderer.py

from typing import Any, Dict, List, Sequence, Tuple

from core.utils.utils_stats import format_ascii_table


class AsciiTableRendererMixin:
    """
    [GLOBAL-ARC-31] & [TOOL-DEVEX-06] Renders the ASCII table, AST Defs budget column, and category summary for fractal ceiling audits.
    """

    @staticmethod
    def render_fractal_report(
        rows: Sequence[Tuple[Any, ...]],
        ini_ceilings: Dict[str, int],
        sim_ceilings: Dict[str, int],
    ) -> str:
        header_banner = (
            "=" * 108 + "\n"
            f"📐 FRACTAL CEILING AUDIT | INI Max -> PROD:{ini_ceilings['PROD']}L "
            f"SQL:{ini_ceilings['SQL']}L TOOL:{ini_ceilings['TOOL']}L "
            f"TEST:{ini_ceilings['TEST']}L INI:{ini_ceilings['INI']}L "
            f"CONFTEST:{ini_ceilings['CONFTEST']}L YAML_SPEC:{ini_ceilings['YAML_SPEC']}L\n"
            f"🎯 SIMULATED TARGETS    | Sim Max -> PROD:{sim_ceilings['PROD']}L "
            f"SQL:{sim_ceilings['SQL']}L TOOL:{sim_ceilings['TOOL']}L "
            f"TEST:{sim_ceilings['TEST']}L INI:{sim_ceilings['INI']}L "
            f"CONFTEST:{sim_ceilings['CONFTEST']}L YAML_SPEC:{sim_ceilings['YAML_SPEC']}L\n"
            + "=" * 108
        )
        if not rows:
            return f"{header_banner}\n✅ Zero files exceed the target fractal ceilings."

        fmt_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]),
                str(r[1]),
                str(r[2]),
                str(r[3]),
                str(r[4]),
                f"+{r[5]}" if int(r[5]) > 0 else str(r[5]),
                str(r[7]) if len(r) > 7 else "-",
                str(r[6]),
            )
            for r in rows
        ]
        table_str = format_ascii_table(
            ("Cat", "File Path", "Lines", "INI Max", "Sim Target", "Delta", "Defs", "Status"),
            fmt_rows,
        )
        over_cnt = sum(1 for r in rows if int(r[5]) > 0 or str(r[6]) == "OVER")
        near_cnt = sum(1 for r in rows if str(r[6]) == "NEAR")
        cat_counts = ", ".join(
            f"{c}: {sum(1 for r in rows if r[0] == c and (int(r[5]) > 0 or str(r[6]) == 'OVER'))} OVER"
            for c in ("PROD", "SQL", "TOOL", "TEST", "INI", "CONFTEST", "YAML_SPEC")
        )
        summary = (
            f"📊 Displayed: {len(rows)} files | Total OVER: {over_cnt} | "
            f"NEAR >= 85%: {near_cnt} ({cat_counts})"
        )
        return f"{header_banner}\n{table_str}\n{summary}"