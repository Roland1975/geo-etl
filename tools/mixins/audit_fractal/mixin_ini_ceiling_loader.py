# tools/mixins/audit_fractal/mixin_ini_ceiling_loader.py

from __future__ import annotations

from typing import TYPE_CHECKING, Dict, Optional, Tuple

if TYPE_CHECKING:
    from config.settings import StrictConfig


class IniCeilingLoaderMixin:
    """
    [GLOBAL-ARC-25] & [GLOBAL-ARC-31] Loads official fractal line ceilings from INI SSOT
    and resolves optional CLI simulation target overrides.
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
                "CONFTEST": int(self.config["fractal_limits.max_lines_conftest"]),
                "YAML_SPEC": int(self.config["fractal_limits.max_lines_yaml_spec"]),
            }
            max_py = int(self.config["fractal_limits.max_lines_python"])
        except KeyError as e:
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing fractal ceiling key in INI configuration: {e}"
            ) from e
        if max(ini_ceilings["PROD"], ini_ceilings["TOOL"], ini_ceilings["TEST"]) > max_py:
            raise ValueError(
                f"[GLOBAL-ARC-31] Fractal Python ceilings exceed fractal_limits.max_lines_python={max_py}: {ini_ceilings}"
            )

        for flag_name, raw_val in (("--prod", prod_sim), ("--sql", sql_sim), ("--tool", tool_sim), ("--test", test_sim), ("--ini", ini_sim)):
            if raw_val is not None and int(raw_val) <= 0:
                raise ValueError(f"[GLOBAL-ARC-25] [GLOBAL-ARC-27] Simulated ceiling {flag_name} must be > 0, got {raw_val}.")

        sim_ceilings: Dict[str, int] = {
            "PROD": int(prod_sim) if prod_sim is not None else ini_ceilings["PROD"],
            "SQL": int(sql_sim) if sql_sim is not None else ini_ceilings["SQL"],
            "TOOL": int(tool_sim) if tool_sim is not None else ini_ceilings["TOOL"],
            "TEST": int(test_sim) if test_sim is not None else ini_ceilings["TEST"],
            "INI": int(ini_sim) if ini_sim is not None else ini_ceilings["INI"],
            "CONFTEST": ini_ceilings["CONFTEST"],
            "YAML_SPEC": ini_ceilings["YAML_SPEC"],
        }
        return ini_ceilings, sim_ceilings