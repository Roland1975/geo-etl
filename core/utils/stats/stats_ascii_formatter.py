# core/utils/stats/stats_ascii_formatter.py
# VERSION ID: 02

from typing import List, Tuple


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