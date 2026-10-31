# tests/mock_config/__init__.py
# VERSION ID: 04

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
        "max_lines_yaml_spec": 32,
        "max_lines_conftest": 60,
    },
    "global": {
        "export_parquet": False,
        "audit_samples_limit": 2,
        "active_toi": "test_toi",
        "toi_test_toi": [4.34, 50.80, 4.37, 50.82],
        "transit_baseline_dir": "data/baselines/transit",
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
            "primary", "secondary", "tertiary", "residential", "living_street",
            "unclassified", "pedestrian", "trunk", "service", "footway"
        ],
    },
    "build_isochrones": {
        "valhalla_api_url": "http://localhost:8002",
        "island_area_ratio_thresholds": '{"pedestrian": 0.1, "bicycle": 0.1, "auto": 0.1, "transit": 0.1}',
        "isochrone_smoothing_profiles": {},
    },
    "smooth_isochrones": {
        "isochrone_hull_profiles": {
            "pedestrian": {
                5: {"method": "concave", "ratio": 0.2, "tolerance": 0.001},
                15: {"method": "concave", "ratio": 0.15, "tolerance": 15.0},
            },
            "auto": {
                5: {"method": "concave", "ratio": 0.2, "tolerance": 0.001},
                10: {"method": "concave", "ratio": 0.2, "tolerance": 0.001},
                15: {"method": "concave", "ratio": 0.2, "tolerance": 0.001},
            },
        }
    },
    "topology_face_to_face": {
        "road_parameters": (
            '{"residential": {"distances": [3.0], "active_passes": [1], "seg": 5.0}, '
            '"secondary": {"distances": [3.0], "active_passes": [1], "seg": 5.0}}'
        ),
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