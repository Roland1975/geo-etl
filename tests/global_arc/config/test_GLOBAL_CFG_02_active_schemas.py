# tests/global_arc/config/test_GLOBAL_CFG_02_active_schemas.py
# VERSION ID: 01

from config.settings import OVERTURE_SCHEMAS, StrictConfig
from executors.base_executor import BaseExecutor
from tests.base_test import BaseGeoETLTest
from tests.global_arc.config.mixin_config import ConfigSuiteMixin


class TestGlobalCfg02ActiveSchemas(ConfigSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-CFG-2] Validates granular stage and global schema activation resolution in BaseExecutor."""

    def test_GLOBAL_CFG_02_base_executor_active_schemas_filtering(self) -> None:
        config = StrictConfig({"global.toi_name": "test_toi"})
        for schema in OVERTURE_SCHEMAS:
            config[f"global.{schema}"] = False

        config["global.places_place"] = True
        config["global.buildings_building"] = True
        config["build_entity_store.buildings_building"] = False
        config["build_entity_store.addresses_address"] = True

        executor = BaseExecutor(config, self.tmp_path, "build_entity_store", {})
        assert executor.get_active_schemas() == ["addresses_address", "places_place"]