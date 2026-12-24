# tests/conftest.py

from pathlib import Path
from typing import Any, Dict, Tuple
import pytest

from config.settings import load_config
from core.logic_build_portal import PortalBuilderProcessor
from tests.mixin_builder_fixture import BuilderFixtureMixin


@pytest.fixture
def builder_workspace(tmp_path: Path) -> Path:
    """[BUILDER-ARCH-01] Provides an isolated hermetic isfyou-builder workspace with mock exports pin and templates."""
    return BuilderFixtureMixin.create_hermetic_workspace(tmp_path)


@pytest.fixture(scope="session")
def public_built_workspace(tmp_path_factory: pytest.TempPathFactory) -> Tuple[Path, Dict[str, Any], Path]:
    """[BUILDER-SITE-02] [BUILDER-PUB-04] Builds one shared hermetic public portal for read-only assertions and probes."""
    ws = BuilderFixtureMixin.create_hermetic_workspace(tmp_path_factory.mktemp("pub_ro"))
    cfg = load_config(ws)
    res = PortalBuilderProcessor(root_dir=ws, config=cfg).run_build(target="public")
    return ws, cfg, Path(res["public"]["public_dist_dir"]).resolve()
