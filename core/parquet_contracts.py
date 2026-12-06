# core/parquet_contracts.py

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.audit.utils_contract_validator import _raise_contract_error, validate_parquet_file_contract
from core.audit.utils_parquet_contracts import (
    expand_h3_contract_columns,
    load_ssot_contracts_yaml,
    normalize_executor_id,
    resolve_contract_columns,
    validate_metric_crs,
)

__all__ = ["ParquetContractValidator", "_raise_contract_error"]


class ParquetContractValidator:
    """[REG-H3-SCH-01], [REG-H3-SCH-03] & [GLOBAL-ARC-31] Validates GeoParquet schemas against SSOT contracts."""
    _yaml_cache: Dict[str, Any] = {}
    _V3_CONTRACT_IDS: Tuple[str, ...] = (
        "poi_brand_catalog_full", "ov_road_topology_res12", "ov_road_magnets_res12", "ov_building_3d_bosa_res12", "ov_division_lookup",
        "ov_highway_access_targets", "ov_super_magnet_features", "ov_magnet_bosa_stats_res12", "ov_magnet_nuisances_res12",
        "ov_origins_res11", "ov_origin_res12_to_res11_map", "targets_0d_overture_res11", "ov_targets_1d_line_res11",
        "ov_targets_2d_single_street", "ov_targets_2d_multi_street", "ov_elected_nms_poles_res11", "overture_n3_cell_masses_res9", "valhalla_isochrones_pyramid", "targets_0d_transit_res11", "elected_nms_poles_infra_res11",
        "gtfs_magnet_features", "gtfs_magnet_nuisances_res12")

    def __init__(self, metric_crs: str = "EPSG:3035") -> None:
        self.metric_crs: str = validate_metric_crs(metric_crs)

    def get_contract(
        self, executor_name: str, theme: Optional[str] = None, feature_type: Optional[str] = None
    ) -> Dict[str, str]:
        return self._get_contract(executor_name, theme=theme, feature_type=feature_type, metric_crs=self.metric_crs)

    @staticmethod
    def _normalize_executor_id(exec_name: str) -> str:
        return normalize_executor_id(exec_name)

    @classmethod
    def _load_yaml(cls) -> Dict[str, Any]:
        if not cls._yaml_cache:
            cls._yaml_cache = load_ssot_contracts_yaml()
        return cls._yaml_cache

    @classmethod
    def _get_contract(
        cls,
        executor_name: str,
        theme: Optional[str] = None,
        feature_type: Optional[str] = None,
        metric_crs: str = "EPSG:3035",
    ) -> Dict[str, str]:
        return resolve_contract_columns(
            cls._load_yaml(), executor_name, theme=theme, feature_type=feature_type, metric_crs=metric_crs
        )

    @classmethod
    def _expand_h3_contract(cls, base_contract: Dict[str, str], resolutions: List[int]) -> Dict[str, str]:
        return expand_h3_contract_columns(base_contract, resolutions)

    @classmethod
    def get_division_contour_contract(cls, metric_crs: str = "EPSG:3035") -> Dict[str, str]:
        return cls._get_contract("overture_division_level_contour", metric_crs=metric_crs)

    @classmethod
    def get_division_bridge_contract(cls) -> Dict[str, str]:
        return cls._get_contract("overture_division_h3_res9_bridge")

    @classmethod
    def get_overture_division_contour_contract(cls, metric_crs: str = "EPSG:3035") -> Dict[str, str]:
        return cls._get_contract("overture_division_level_contour", metric_crs=metric_crs)

    @classmethod
    def get_overture_division_bridge_contract(cls) -> Dict[str, str]:
        return cls._get_contract("overture_division_h3_res9_bridge")

    @classmethod
    def get_country_envelopes_contract(cls, metric_crs: str = "EPSG:3035") -> Dict[str, str]:
        return cls._get_contract("country_envelopes", metric_crs=metric_crs)

    @classmethod
    def get_address_profile_by_cell_contract(cls) -> Dict[str, str]: return cls._get_contract("address_profile_by_cell")
    @classmethod
    def get_address_unmatched_residuals_contract(cls) -> Dict[str, str]: return cls._get_contract("address_unmatched_residuals")
    @classmethod
    def get_building_3d_calibration_contract(cls) -> Dict[str, str]: return cls._get_contract("building_3d_calibration")
    @classmethod
    def get_poi_brand_chains_contract(cls) -> Dict[str, str]: return cls._get_contract("poi_brand_chains")
    @classmethod
    def get_places_quality_calibration_contract(cls) -> Dict[str, str]: return cls._get_contract("places_quality_calibration")

    @classmethod
    def get_super_magnet_index_contract(cls, metric_crs: str = "EPSG:3035") -> Dict[str, str]:
        return cls._get_contract("super_magnet_index", metric_crs=metric_crs)

    @classmethod
    def get_magnet_pyramid_scores_res12_contract(cls) -> Dict[str, str]:
        return cls._get_contract("magnet_pyramid_scores_res12")

    @classmethod
    def get_elected_nms_poles_res11_contract(cls) -> Dict[str, str]:
        return cls._get_contract("elected_nms_poles_res11")

    @classmethod
    def get_targets_0d_point_res11_contract(cls) -> Dict[str, str]:
        return cls._get_contract("targets_0d_point_res11")

    @classmethod
    def get_tt_matrix_res12_contract(cls) -> Dict[str, str]:
        return cls._get_contract("res12_tt_matrix")

    @classmethod
    def get_tt_edges_res12_contract(cls) -> Dict[str, str]:
        return cls._get_contract("res12_tt_edges")

    @classmethod
    def get_wide_feature_bool_res12_contract(cls) -> Dict[str, str]:
        return cls._get_contract("wide_feature_bool_res12")

    @classmethod
    def get_wide_feature_count_res12_contract(cls) -> Dict[str, str]:
        return cls._get_contract("wide_feature_count_res12")

    @classmethod
    def get_telemetry_heartbeats_contract(cls) -> Dict[str, str]:
        return cls._get_contract("telemetry_heartbeats")

    @classmethod
    def get_telemetry_events_contract(cls) -> Dict[str, str]:
        return cls._get_contract("telemetry_events")

    @classmethod
    def get_run_metrics_contract(cls) -> Dict[str, str]: return cls._get_contract("run_metrics")
    @classmethod
    def get_stage_metrics_contract(cls) -> Dict[str, str]: return cls._get_contract("stage_metrics")
    @classmethod
    def get_crescendo_matrix_contract(cls) -> Dict[str, str]: return cls._get_contract("crescendo_matrix")

    @classmethod
    def get_valhalla_edges_res11_cache_contract(cls) -> Dict[str, str]:
        return cls._get_contract("valhalla_edges_res11_cache")

    @classmethod
    def get_valhalla_macro_edges_res9_cache_contract(cls) -> Dict[str, str]:
        return cls._get_contract("valhalla_macro_edges_res9_cache")

    @classmethod
    def get_valhalla_transit_probes_res9_cache_contract(cls) -> Dict[str, str]:
        return cls._get_contract("valhalla_transit_probes_res9_cache")

    @classmethod
    def get_valhalla_isochrones_res9_contract(cls) -> Dict[str, str]:
        return cls._get_contract("valhalla_isochrones_res9")

    @classmethod
    def get_transit_stop_baseline_contract(cls) -> Dict[str, str]:
        return cls._get_contract("transit_stop_baseline")

    @classmethod
    def get_transit_route_baseline_contract(cls) -> Dict[str, str]:
        return cls._get_contract("transit_route_baseline")

    @classmethod
    def get_infra_audit_drop_report_contract(cls) -> Dict[str, str]:
        return cls._get_contract("infra_audit_drop_report")

    @classmethod
    def get_semantic_filter_mappings(cls) -> Dict[str, str]:
        return {
            f"{c['theme']}_{c['type']}": str(c["filter_in"]).strip().removeprefix("misc.")
            for c in cls._load_yaml().get("contracts", [])
            if cls._normalize_executor_id(str(c.get("executor", ""))).startswith("exec_ingest_overture_transit")
            and c.get("theme") and c.get("type") and c.get("filter_in")
        }

    @classmethod
    def validate_file(
        cls,
        conn: duckdb.DuckDBPyConnection,
        file_path: Path,
        expected_contract: Dict[str, str],
        require_misc: bool = True,
        rule_tag: str = "[GLOBAL-ARC-36]",
        metric_crs: Optional[str] = None,
    ) -> bool:
        resolved_contract = expected_contract
        if metric_crs is not None:
            crs = validate_metric_crs(metric_crs)
            resolved_contract = {k: v.replace("{metric_crs}", crs) for k, v in expected_contract.items()}
        return validate_parquet_file_contract(
            conn, file_path, resolved_contract, require_misc=require_misc, rule_tag=rule_tag
        )
