# tools/base_tool.py

from pathlib import Path
from typing import Any, Dict, Optional

from config.settings import StrictConfig, load_config

ANSI_RESET = "\033[0m"
ANSI_BOLD_YELLOW = "\033[1;33m"
ANSI_BOLD_GREEN = "\033[1;32m"
ANSI_BOLD_CYAN = "\033[1;36m"
ANSI_BOLD_RED = "\033[1;31m"


def colorize(text: str, ansi_code: str) -> str:
    """[BUILDER-BUILD-03] Wraps text in ANSI color sequence with deterministic reset."""
    return f"{ansi_code}{text}{ANSI_RESET}"


class BaseCLITool:
    """[BUILDER-ARCH-01] [BUILDER-BUILD-03] Base OOP CLI tool with strict config resolution."""

    def __init__(
        self,
        root_dir: Path = Path("."),
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.root_dir: Path = Path(root_dir).resolve()
        self._config: Optional[StrictConfig] = None
        self._raw_config: Optional[Dict[str, Any]] = config

    @property
    def config(self) -> StrictConfig:
        if self._config is None:
            if self._raw_config is not None:
                self._config = (
                    self._raw_config
                    if isinstance(self._raw_config, StrictConfig)
                    else StrictConfig(self._raw_config)
                )
                self._raw_config = None
            else:
                self._config = load_config(self.root_dir)
        return self._config
