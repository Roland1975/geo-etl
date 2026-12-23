# tests/conftest.py

from pathlib import Path
import pytest

from tests.mixin_builder_fixture import BuilderFixtureMixin


@pytest.fixture
def builder_workspace(tmp_path: Path) -> Path:
    """[BUILDER-ARCH-01] Provides an isolated hermetic isfyou-builder workspace with mock exports pin and templates."""
    return BuilderFixtureMixin.create_hermetic_workspace(tmp_path)
