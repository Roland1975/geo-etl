# tools/mixins/audit_fractal/mixin_ascii_table_renderer.py
# VERSION ID: 01

from typing import Dict, List, Tuple

from core.utils.utils_stats import format_ascii_table


class AsciiTableRendererMixin:
    """
    [GLOBAL-ARC-31] Renders the ASCII table and category summary for fractal ceiling audits.
    """

    @staticmethod
    def render_fractal_report(
        rows: List[Tuple[str, str, int, int, int, int, str]],
        ini_ceilings: Dict[str, int],
        sim_ceilings: Dict[str, int],
    ) -> str:
        header_banner = (
            "=" * 108 + "\n"
            f"📐 FRACTAL CEILING AUDIT | INI Max -> PROD:{ini_ceilings['PROD']}L "
            f"SQL:{ini_ceilings['SQL']}L TOOL:{ini_ceilings['TOOL']}L "
            f"TEST:{ini_ceilings['TEST']}L INI:{ini_ceilings['INI']}L\n"
            f"🎯 SIMULATED TARGETS    | Sim Max -> PROD:{sim_ceilings['PROD']}L "
            f"SQL:{sim_ceilings['SQL']}L TOOL:{sim_ceilings['TOOL']}L "
            f"TEST:{sim_ceilings['TEST']}L INI:{sim_ceilings['INI']}L\n"
            + "=" * 108
        )
        if not rows:
            return f"{header_banner}\n✅ Zero files exceed the target fractal ceilings."

        fmt_rows: List[Tuple[str, ...]] = [
            (
                cat,
                rel_str,
                str(lines),
                str(ini_max),
                str(sim_max),
                f"+{delta}" if delta > 0 else str(delta),
                status,
            )
            for cat, rel_str, lines, ini_max, sim_max, delta, status in rows
        ]
        table_str = format_ascii_table(
            ("Cat", "File Path", "Lines", "INI Max", "Sim Target", "Delta", "Status"),
            fmt_rows,
        )
        over_cnt = sum(1 for r in rows if r[5] > 0)
        cat_counts = ", ".join(
            f"{c}: {sum(1 for r in rows if r[0] == c and r[5] > 0)} OVER"
            for c in ("PROD", "SQL", "TOOL", "TEST", "INI")
        )
        summary = f"📊 Displayed: {len(rows)} files | Total OVER: {over_cnt} ({cat_counts})"
        return f"{header_banner}\n{table_str}\n{summary}"