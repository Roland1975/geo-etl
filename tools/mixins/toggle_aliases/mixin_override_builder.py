# tools/mixins/toggle_aliases/mixin_override_builder.py

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple


class OverrideBuilderMixin:
    """[TOOL-DEVEX-01], [TOOL-DEVEX-05] & [GLOBAL-ARC-35] Orthogonal non-destructive INI override section builder mixin."""

    @staticmethod
    def _build_perimeter_override_lines(
        spec: Dict[str, Any],
        include_macro_hub: bool,
    ) -> Tuple[List[str], Dict[str, str]]:
        global_lines = [
            f"active_countries = {json.dumps(spec['active_countries'])}",
            f'default_country_iso2 = "{spec["default_country_iso2"]}"',
            f'default_region_scope = "{spec["default_region_scope"]}"',
            f'metric_crs = "{spec["metric_crs"]}"',
            f"halo_buffer_km = {spec['halo_buffer_km']}",
            f'active_osm_bundle = "{spec["osm_bundle_id"]}"',
            f'active_gtfs_profile = "{spec["default_gtfs_profile"]}"',
            f"valhalla_health_probe_origin_lat = {spec['valhalla_probe_origin_lat']}",
            f"valhalla_health_probe_origin_lon = {spec['valhalla_probe_origin_lon']}",
            f"valhalla_health_probe_target_lat = {spec['valhalla_probe_target_lat']}",
            f"valhalla_health_probe_target_lon = {spec['valhalla_probe_target_lon']}",
        ]
        stage_headers: Dict[str, str] = {}
        if include_macro_hub:
            stage_headers["probe_regional_macro_routes"] = (
                f"central_hub_lat = {spec['central_hub_lat']}\n"
                f"central_hub_lon = {spec['central_hub_lon']}"
            )
        return global_lines, stage_headers

    @classmethod
    def build_override_sections(
        cls: Any,
        normalized_order: List[Tuple[int, str]],
        active_aliases: Set[str],
        base_config: Dict[str, Any],
        header_block: str,
        resolved_toi: str,
        ingest_header: str,
        target_runs_dir: Path,
        triplet_glob: str,
        chosen_cache: Dict[Tuple[str, ...], Path],
        input_fn: Optional[Callable[[str], str]] = None,
        extra_global_lines: Optional[List[str]] = None,
        stage_headers: Optional[Dict[str, str]] = None,
    ) -> List[str]:
        valid_ids = [dag_id for _, dag_id in normalized_order]
        extra_stage_headers: Dict[str, str] = {
            k: v for k, v in (stage_headers or {}).items() if v.strip()
        }
        global_lines = ["[global]", f"active_toi = {resolved_toi}"]
        if extra_global_lines:
            global_lines.extend(extra_global_lines)
        sections_blocks: List[str] = [header_block, "\n".join(global_lines)]

        if valid_ids and set(valid_ids).issubset(active_aliases):
            if ingest_header.strip():
                sections_blocks.append(f"[ingest_overture_transit]\n{ingest_header}")
            for sec_name, body in extra_stage_headers.items():
                sections_blocks.append(f"[{sec_name}]\n{body}")
            return sections_blocks

        has_ingest_section = False
        emitted_headers: Set[str] = set()
        for _, dag_id in normalized_order:
            is_active = dag_id in active_aliases
            block_lines = [f"[{dag_id}]"]
            if dag_id == "ingest_overture_transit" and ingest_header.strip():
                has_ingest_section = True
                block_lines.append(ingest_header)
            if dag_id in extra_stage_headers:
                emitted_headers.add(dag_id)
                block_lines.append(extra_stage_headers[dag_id])

            if not is_active:
                block_lines.append("enabled = false")
            else:
                block_lines.append("enabled = true")
                for dep_id in [str(d) for d in base_config[f"{dag_id}.depends_on"]]:
                    dep_active = dep_id in active_aliases
                    block_lines.append(
                        f"load_{dep_id}_current_run = {'true' if dep_active else 'false'}"
                    )
                    if not dep_active:
                        resolved_fb = cls._resolve_stage_fallback(
                            dep_id, base_config, target_runs_dir, triplet_glob, chosen_cache, input_fn
                        )
                        block_lines.append(f"fallback_{dep_id}_dir = {resolved_fb.as_posix()}")

            sections_blocks.append("\n".join(block_lines))

        insert_pos = 2
        if not has_ingest_section and ingest_header.strip():
            sections_blocks.insert(insert_pos, f"[ingest_overture_transit]\n{ingest_header}")
            insert_pos += 1
        for sec_name, body in extra_stage_headers.items():
            if sec_name not in emitted_headers:
                sections_blocks.insert(insert_pos, f"[{sec_name}]\n{body}")
                insert_pos += 1
        return sections_blocks