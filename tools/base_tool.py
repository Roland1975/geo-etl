# tools/base_tool.py

from pathlib import Path
from typing import Any, Dict, Optional

from config.settings import CONFIG, StrictConfig
from core.utils.utils_logging_cli import get_latest_doc_version


class BaseCLITool:
    """
    [GLOBAL-ARC-31], [TOOL-DEVEX-01], [TOOL-DEVEX-02], [TOOL-DEVEX-03], [TOOL-DEVEX-04], [TOOL-DEVEX-05],
    [TOOL-DEVEX-06], [TOOL-DEVEX-07] & [TOOL-DEVEX-08] Base OOP CLI Tool centralizing
    root directory resolution, StrictConfig binding, and doc version discovery.
    """
    def __init__(
        self,
        root_dir: Path = Path("."),
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.root_dir: Path = root_dir
        self.config: StrictConfig = (
            config
            if isinstance(config, StrictConfig)
            else StrictConfig(config if config is not None else CONFIG)
        )

    def get_latest_version(self) -> str:
        return get_latest_doc_version(self.root_dir / "docs")

    def execute(self, *args: Any, **kwargs: Any) -> Any:
        return None