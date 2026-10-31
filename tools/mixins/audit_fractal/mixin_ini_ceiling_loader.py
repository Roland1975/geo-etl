# tools/mixins/audit_fractal/mixin_ini_ceiling_loader.py
# VERSION ID: 02

from typing import Dict, Optional, Tuple

from config.settings import StrictConfig


class IniCeilingLoaderMixin:
    """
    [GLOBAL-ARC-25] & [GLOBAL-ARC-31] Loads official fractal line ceilings from INI SSOT
    and resolves optional CLI simulation target overrides[cite: 1].
    """
    config: StrictConfig

    def resolve_ini_and_sim_ceilings(
        self,
        prod_sim: Optional[int] = None,
        sql_sim: Optional[int] = None,
        tool_sim: Optional[int] = None,
        test_sim: Optional[int] = None,
        ini_sim: Optional[int] = None,
    ) -> Tuple[Dict[str, int], Dict[str, int]]:
        try:
            ini_ceilings: Dict[str, int] = {
                "PROD": int(self.config["global.fractal_max_lines_prod"]),
                "SQL": int(self.config["global.fractal_max_lines_sql_and_helpers"]),
                "TOOL": int(self.config["global.fractal_max_lines_tools"]),
                "TEST": int(self.config["global.fractal_max_lines_test"]),
                "INI": int(self.config["global.fractal_max_lines_ini"]),
            }
        except KeyError as e:
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing fractal ceiling key in INI configuration: {e}"
            ) from e

        sim_ceilings: Dict[str, int] = {
            "PROD": int(prod_sim) if prod_sim is not None else ini_ceilings["PROD"],
            "SQL": int(sql_sim) if sql_sim is not None else ini_ceilings["SQL"],
            "TOOL": int(tool_sim) if tool_sim is not None else ini_ceilings["TOOL"],
            "TEST": int(test_sim) if test_sim is not None else ini_ceilings["TEST"],
            "INI": int(ini_sim) if ini_sim is not None else ini_ceilings["INI"],
        }
        return ini_ceilings, sim_ceilings