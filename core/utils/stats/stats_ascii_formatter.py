# core/utils/stats/stats_ascii_formatter.py
# VERSION ID: 01

from typing import Any, List, Optional, Tuple


def parse_cell_filter_list(raw_cells: Any) -> Optional[List[int]]:
    if not raw_cells:
        return None
    items = raw_cells if isinstance(raw_cells, list) else str(raw_cells).split(",")
    parsed = [
        int(str(t).strip()) if str(t).strip().isdigit() else int(str(t).strip(), 16)
        for t in items
        if str(t).strip()
    ]
    return parsed if parsed else None


def format_ascii_table(headers: Tuple[str, ...], rows: List[Tuple[str, ...]]) -> str:
    widths = [max([len(h)] + [len(r[i]) for r in rows]) for i, h in enumerate(headers)]
    sep = "+-" + "-+-".join("-" * w for w in widths) + "-+"
    lines = [
        sep,
        "| " + " | ".join(headers[i].ljust(widths[i]) for i in range(len(headers))) + " |",
        sep,
    ]
    lines.extend(
        "| " + " | ".join(row[i].ljust(widths[i]) for i in range(len(headers))) + " |"
        for row in rows
    )
    lines.append(sep)
    return "\n".join(lines)