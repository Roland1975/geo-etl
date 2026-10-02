# tests/test_REG_VAL_06_adaptive_hull.py
# VERSION ID: 02
import pytest
import shapely
import shapely.wkb
import shapely.geometry
from config.settings import CONFIG
from core.udfs_spatial import adaptive_hull_wkb, parse_hull_profile
from core.logic_step_4 import get_hull_sql_expression

def test_REG_VAL_06_profile_parsing() -> None:
    """
    [REG-VAL-06] Validates parametric extraction of hull profiles from INI dictionary.
    [GLOBAL-ARC-25] Enforces strict Fail-Fast when a profile is missing (zero permissive fallback).
    """
    config = {
        "step_4.isochrone_hull_profiles": {
            "auto": {
                5: {"method": "concave", "ratio": 0.15, "tolerance": 25.0},
                10: {"method": "concave", "ratio": 0.05, "tolerance": 25.0}
            },
            "transit": {
                15: {"method": "convex"},
                30: {"method": "concave", "ratio": 0.05, "tolerance": 25.0}
            }
        }
    }

    # Auto 5 min -> Concave Balanced
    p_auto_5 = parse_hull_profile(config, "auto", 5)
    assert p_auto_5["method"] == "concave"
    assert p_auto_5["ratio"] == 0.15
    assert p_auto_5["tolerance"] == 25.0

    # Transit 15 min -> Convex
    p_transit_15 = parse_hull_profile(config, "transit", 15)
    assert p_transit_15["method"] == "convex"

    # [GLOBAL-ARC-25] Unconfigured mode or contour MUST FAIL FAST with KeyError
    with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\]"):
        parse_hull_profile(config, "unknown_mode", 15)

    with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\]"):
        parse_hull_profile(config, "auto", 99)

def test_REG_VAL_06_adaptive_hull_computation() -> None:
    """
    [REG-VAL-06] Verifies geometric computation of Convex vs Concave on a non-convex shape.
    """
    u_shape = shapely.geometry.Polygon([
        (650000, 660000),
        (650000, 670000),
        (652000, 670000),
        (652000, 663000),
        (654000, 663000),
        (654000, 670000),
        (656000, 670000),
        (656000, 660000),
        (650000, 660000)
    ])
    wkb_in = shapely.wkb.dumps(u_shape)

    convex_wkb = adaptive_hull_wkb(wkb_in, method="convex")
    assert convex_wkb is not None
    geom_convex = shapely.wkb.loads(convex_wkb)

    concave_wkb = adaptive_hull_wkb(wkb_in, method="concave", ratio=0.05, tolerance=25.0)
    assert concave_wkb is not None
    geom_concave = shapely.wkb.loads(concave_wkb)

    assert geom_concave.area < geom_convex.area
    assert geom_concave.is_valid

    assert adaptive_hull_wkb(None) is None
    empty_poly_wkb = shapely.wkb.dumps(shapely.geometry.Polygon())
    assert adaptive_hull_wkb(empty_poly_wkb) is None

def test_REG_VAL_06_sql_expression_generation() -> None:
    """
    [REG-VAL-06] Validates DuckDB SQL generation matches the profile.
    """
    config = {
        "step_4.isochrone_hull_profiles": {
            "auto": {10: {"method": "concave", "ratio": 0.05, "tolerance": 25.0}},
            "transit": {15: {"method": "convex"}}
        }
    }

    sql_concave = get_hull_sql_expression(config, "auto", 10, "geom_cells_3812")
    assert "adaptive_hull_wkb" in sql_concave
    assert "'concave', 0.05, 25.0" in sql_concave

    sql_convex = get_hull_sql_expression(config, "transit", 15, "geom_cells_3812")
    assert sql_convex == "ST_ConvexHull(geom_cells_3812)"

def test_REG_VAL_06_ini_configuration_integrity() -> None:
    """
    [GLOBAL-ARC-25 / REG-VAL-06] Verifies that 100% of declared routing_profiles in active INI
    have a matching explicit hull definition with no missing tuples.
    """
    routing_profiles = CONFIG["step_4.routing_profiles"]
    hull_profiles = CONFIG["step_4.isochrone_hull_profiles"]

    for profile in routing_profiles:
        mode = profile["mode"]
        contour = profile["contour"]
        assert mode in hull_profiles, f"Mode '{mode}' missing from isochrone_hull_profiles in active INI."
        assert (contour in hull_profiles[mode] or str(contour) in hull_profiles[mode]), (
            f"Contour {contour}m for mode '{mode}' missing from isochrone_hull_profiles in active INI."
        )