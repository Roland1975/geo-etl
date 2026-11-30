# core/utils/logging/cli_log_formatters.py

import logging
import re

COLOR_GREEN = "\033[92m"
COLOR_RED = "\033[91m"
COLOR_CYAN = "\033[96m"
COLOR_YELLOW = "\033[93m"
COLOR_BOLD_YELLOW = "\033[1;93m"
COLOR_RESET = "\033[0m"

_COMPACT_EXEC_PREFIXES = (
    "🚀 STARTING GEO ETL DAG DISPATCHER",
    "▶ [",
    "✅ [",
    "⏭️",
    "🎉 ETL DAG PIPELINE FINISHED",
    "❌ ETL PIPELINE ABORTED CRITICALLY",
)


class ColorConsoleFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        t_str = f"\033[90m{self.formatTime(record, self.datefmt)}\033[0m"
        c_code = (
            "91"
            if record.levelno >= logging.ERROR
            else ("93" if record.levelno >= logging.WARNING else "96")
        )
        lvl = f"\033[1;{c_code}m{record.levelname:<8}\033[0m"
        out = f"{t_str} | {lvl} | \033[35m{record.name:<15}\033[0m | {record.getMessage()}"
        if record.exc_info:
            out += f"\n\033[91m{record.exc_text or self.formatException(record.exc_info)}\033[0m"
        return out


class StripANSIFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        raw = (
            f"{self.formatTime(record, self.datefmt)} | {record.levelname:<8} | "
            f"{record.name:<15} | {record.getMessage()}"
        )
        if record.exc_info:
            raw += f"\n{record.exc_text or self.formatException(record.exc_info)}"
        return re.sub(r"\x1b\[[0-9;]*m", "", raw)


class ExecutionCompactFilter(logging.Filter):
    """[GLOBAL-ARC-46] Retains executive lifecycle banners and WARNING/ERROR lines in real-time execution_*.txt before final atomic ASCII summary rewrite."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno >= logging.WARNING:
            return True
        clean_msg = re.sub(r"\x1b\[[0-9;]*m", "", record.getMessage()).strip()
        return clean_msg.startswith(_COMPACT_EXEC_PREFIXES)
