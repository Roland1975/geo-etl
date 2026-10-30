# core/base_wide_context_processor.py
# VERSION ID: 05

from typing import Tuple

from core.base_processor import BaseProcessor
from core.mixins.base_wide_context import WideTopologyLookupMixin

BUILDING_SUBTYPES: Tuple[str, ...] = (
    "residential", "commercial", "industrial", "education", "civic",
    "medical", "religious", "transportation", "entertainment"
)
ROAD_CLASSES: Tuple[str, ...] = ("primary", "secondary", "tertiary", "residential")
TRANSIT_MODES: Tuple[str, ...] = ("tram", "metro", "rail", "bus")
ORPHAN_DIAGNOSTIC_COLS: Tuple[str, ...] = (
    "has_orphan_address", "has_orphan_poi", "is_isolated_habited_bld", "has_fused_superpoi"
)


def get_target_match_sql(target: str, alias: str = "fs") -> str:
    p, s, th, ty = f"{alias}.primary_cat", f"{alias}.secondary_cat", f"{alias}.theme", f"{alias}.type"
    mapping = {
        "park": f"({th} = 'base' AND {ty} = 'land_use' AND ({p} IN ('park', 'recreation') OR {s} IN ('park', 'recreation', 'garden', 'nature_reserve')))",
        "college_university": f"({th} = 'places' AND {ty} = 'place' AND ({p} = 'college_university' OR {s} = 'college_university'))",
        "school": f"({th} = 'places' AND {ty} = 'place' AND ({p} IN ('elementary_school', 'middle_school', 'high_school', 'preschool', 'place_of_learning', 'school') OR {s} IN ('elementary_school', 'middle_school', 'high_school', 'preschool', 'place_of_learning', 'school')))",
        "hospital": f"({th} = 'places' AND {ty} = 'place' AND ({p} = 'hospital' OR {s} = 'hospital'))",
        "pharmacy": f"({th} = 'places' AND {ty} = 'place' AND ({p} = 'pharmacy' OR {s} = 'pharmacy'))",
        "supermarket": f"({th} = 'places' AND {ty} = 'place' AND ({p} IN ('food_and_beverage_store', 'convenience_store', 'supermarket') OR {s} IN ('supermarket', 'grocery_store', 'food_and_beverage_store', 'convenience_store')))",
        "restaurant": f"({th} = 'places' AND {ty} = 'place' AND ({p} IN ('restaurant', 'casual_eatery', 'fast_food_restaurant', 'cafe') OR {s} IN ('restaurant', 'casual_eatery', 'fast_food_restaurant', 'cafe')))",
        "stop_tram": f"({th} = 'transit' AND {ty} = 'stop' AND {s} IN ('stop_tram', '0', 'tram'))",
        "stop_metro": f"({th} = 'transit' AND {ty} = 'stop' AND {s} IN ('stop_metro', '1', 'metro'))",
        "stop_rail": f"({th} = 'transit' AND {ty} = 'stop' AND {s} IN ('stop_rail', '2', 'rail'))",
        "stop_bus": f"({th} = 'transit' AND {ty} = 'stop' AND {s} IN ('stop_bus', '3', 'bus'))",
    }
    return mapping[target] if target in mapping else f"({p} = '{target}' OR {s} = '{target}')"


class BaseWideContextProcessor(WideTopologyLookupMixin, BaseProcessor):
    """
    [REG-WIDE-01], [REG-SUPER-01] & [GLOBAL-ARC-31] Shared OOP Base Processor for Stage 51 & Stage 52
    inheriting WideTopologyLookupMixin and BaseProcessor[cite: 1].
    """
    BUILDING_SUBTYPES = BUILDING_SUBTYPES
    ROAD_CLASSES = ROAD_CLASSES
    TRANSIT_MODES = TRANSIT_MODES
    ORPHAN_DIAGNOSTIC_COLS = ORPHAN_DIAGNOSTIC_COLS

    @staticmethod
    def bld_agg_sql(alias: str = "b") -> str:
        known_in = ", ".join(f"'{s}'" for s in BUILDING_SUBTYPES)
        sub_cols = [f"COALESCE(BOOL_OR({alias}.subtype = '{s}'), FALSE) AS has_bld_{s}" for s in BUILDING_SUBTYPES]
        sub_cols.append(
            f"COALESCE(BOOL_OR({alias}.subtype = '' OR {alias}.subtype NOT IN ({known_in})), FALSE) AS has_bld_unclassified"
        )
        return ", ".join(sub_cols)

    @staticmethod
    def topo_agg_sql(alias: str = "t") -> str:
        cols = [f"is_face_to_{rc}" for rc in ROAD_CLASSES] + ["is_facing_road_with_tram", "is_facing_road_with_bus"] + [f"has_pass_{i}" for i in range(1, 5)]
        return ", ".join([f"COALESCE(BOOL_OR({alias}.{c}), FALSE) AS {c}" for c in cols])

    @staticmethod
    def trans_agg_sql() -> str:
        return ", ".join(
            [f"COALESCE(BOOL_OR(tok = 'road_{rc}'), FALSE) AS has_road_{rc}" for rc in ROAD_CLASSES]
            + [f"COALESCE(BOOL_OR(tok IN ('route_{m}', '{i}')), FALSE) AS has_route_{m}" for i, m in enumerate(TRANSIT_MODES)]
            + [f"COALESCE(BOOL_OR(tok IN ('stop_{m}', '{i}')), FALSE) AS has_stop_{m}" for i, m in enumerate(TRANSIT_MODES)]
        )