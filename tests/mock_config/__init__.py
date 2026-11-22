# tests/mock_config/__init__.py
# VERSION ID: 13

from pathlib import Path
from typing import Any, Dict

TEST_CONFIG_OVERRIDES: Dict[str, Dict[str, Any]] = {
    "engine": {
        "mode": "memory",
        "active_profile": "fair",
    },
    "engine.profiles": {
        "fair": {
            "cpu_max_workers": 2,
            "io_max_workers": 4,
            "spatial_batch_size_cpu": 10,
            "spatial_batch_size_io": 10,
            "parquet_row_group_size": 100000,
            "max_memory_per_thread": "1GB",
            "max_memory_global": "4GB",
        }
    },
    "fractal_limits": {
        "max_lines_python": 260,
        "max_lines_yaml_spec": 45,
        "max_lines_conftest": 60,
    },
    "global": {
        "export_parquet": False,
        "audit_samples_limit": 2,
        "active_toi": "test_toi",
        "toi_test_toi": [4.34, 50.80, 4.37, 50.82],
        "transit_baseline_dir": "data/baselines/transit",
        "valhalla_cache_dir": "tmp/test_valhalla_cache",
        "routing_profiles": [
            {"mode": "pedestrian", "contour": 5, "origin_res": 9, "target_res": 9},
            {"mode": "auto", "contour": 10, "origin_res": 8, "target_res": 9},
            {"mode": "auto", "contour": 15, "origin_res": 8, "target_res": 9},
        ],
    },
    "ingest_overture_transit": {
        "overture_source_dataset": "overture",
    },
    "filter_entity_store": {
        "base_land_use_filter_values": [
            "residential", "developed", "park", "recreation", "protected", "nature_reserve", "garden"
        ],
        "base_water_filter_values": ["river", "canal", "pond"],
        "places_place_filter_values": [
            "cafe", "restaurant", "pharmacy", "pharmacy_and_drug_store", "doctors_office",
            "school", "college_university", "park", "nature_reserve"
        ],
        "buildings_building_filter_values": ["*"],
        "transportation_segment_filter_values": [
            "motorway", "trunk", "primary", "secondary", "tertiary", "residential",
            "living_street", "unclassified", "pedestrian", "service", "footway"
        ],
    },
    "route_valhalla_sparse_res11": {
        "valhalla_api_url": "http://localhost:8002",
        "valhalla_api_urls": ["http://localhost:8002", "http://localhost:8003"],
        "use_valhalla_cache": False,
        "use_isochrones_prefilter": False,
    },
    "probe_regional_macro_routes": {
        "valhalla_api_url": "http://localhost:8002",
        "valhalla_api_urls": ["http://localhost:8002", "http://localhost:8003"],
        "use_valhalla_cache": False,
    },
    "build_wide_feature_table_res12": {
        "use_isochrones_res9_mask": False,
    },
}


def _short_val(val: Any, width: int = 24) -> str:
    s = str(val).replace("\n", " ")
    return s if len(s) <= width else s[: width - 3] + "..."


def build_test_override_ini(override_path: Path = Path("tmp/test_override.ini")) -> Path:
    """[GLOBAL-ARC-28] Generates the dynamic mini override INI file in tmp/ for test suites."""
    override_path.parent.mkdir(parents=True, exist_ok=True)
    blocks = [f"; {override_path.as_posix()}\n; VERSION ID: 01"] + [
        "\n".join([f"[{sec}]", *(f"{k} = {v if isinstance(v, str) else repr(v)}" for k, v in kv.items())])
        for sec, kv in TEST_CONFIG_OVERRIDES.items()
    ]
    override_path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    return override_path


def format_test_override_delta(
    prod_cfg: Dict[str, Any], test_cfg: Dict[str, Any], override_path: Path = Path("tmp/test_override.ini")
) -> str:
    """[GLOBAL-ARC-28] Formats a side-by-side console delta table comparing prod SSOT vs test override."""
    sep = "=" * 78
    rows = [
        f"{f'[{sec}] {k}':<36} | {(_short_val(prod_cfg[f'{sec}.{k}']) if f'{sec}.{k}' in prod_cfg else '<UNSET>'):<24} -> {(_short_val(test_cfg[f'{sec}.{k}']) if f'{sec}.{k}' in test_cfg else '<UNSET>')}"
        for sec, kv in TEST_CONFIG_OVERRIDES.items() for k in kv.keys()
    ]
    return "\n".join([sep, f"🧪 TEST CONFIG OVERRIDE DELTA ({override_path.as_posix()} vs config/ini/ SSOT)", sep, f"{'[section] key':<36} | {'PROD VALUE':<24} -> TEST OVERRIDE", "-" * 78, *rows, sep])
