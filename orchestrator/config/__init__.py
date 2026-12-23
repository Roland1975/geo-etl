# config/__init__.py
"""[ORCH-ARC-01] Public configuration exports for the autonomous orchestrator package."""

from config.settings import CONFIG, DEFAULT_ORCHESTRATOR_INI, DEFAULT_ORCHESTRATOR_ROOT, StrictConfig, load_config

__all__ = ["CONFIG", "DEFAULT_ORCHESTRATOR_INI", "DEFAULT_ORCHESTRATOR_ROOT", "StrictConfig", "load_config"]
