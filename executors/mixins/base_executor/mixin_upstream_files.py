# executors/mixins/base_executor/mixin_upstream_files.py

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set
import h3.api.basic_int as h3_int
import pyarrow.parquet as pq

from core.utils.config.toi_ring_resolver import parse_toi_ring_slug
from core.utils.dag.infra_pillars_guard import resolve_overture_v3_routing_path
from core.utils.execution.exec_valhalla_h3_coverage import compute_toi_required_h3_res6, parse_pinned_res6_scope
from core.utils.geometry.halo_envelope import load_perimeter_spec


class UpstreamFilesMixin:
    """[GLOBAL-ARC-31] & [REG-GEN-SRC-01] Upstream Parquet file resolution mixin."""
    config: Dict[str, Any]
    dag_id: str
    toi_name: str
    inputs_dict: Dict[str, Path]
    get_active_schemas: Callable[[], List[str]]

    def find_upstream_file(self, filename: str) -> Optional[Path]:
        for dep_dir in self.inputs_dict.values():
            candidate = dep_dir / filename
            if candidate.exists():
                return candidate
            if filename.endswith(".parquet") and not filename.endswith(f"_{self.toi_name}.parquet"):
                legacy = dep_dir / f"{filename[:-8]}_{self.toi_name}.parquet"
                if legacy.exists():
                    return legacy
        return None

    def _resolve_pq(self, dep_id: str, filename: str) -> Optional[str]:
        stg_dir = self.inputs_dict[dep_id] if dep_id in self.inputs_dict else None
        pq_path = (
            (stg_dir / filename)
            if (stg_dir is not None and (stg_dir / filename).exists())
            else self.find_upstream_file(filename)
        )
        return f"read_parquet('{pq_path.as_posix()}')" if pq_path else None

    def resolve_overture_v3_expr(
        self,
        artifact_filename: str,
        subdir: str = "routing",
        scope: str = "none",
        extra_expr: Optional[str] = None,
    ) -> Optional[str]:
        """[GLOBAL-ARC-14] [REG-DL-03] Resolves OVERTURE v3 derived/{routing,morphology} Parquet with optional TOI/halo H3 Res 6 scope."""
        pq_paths: List[Path] = []
        if (
            "global.overture_base_dir" in self.config
            and ("global.overture_source_dataset" in self.config or "ingest_overture_transit.overture_source_dataset" in self.config)
            and "global.active_toi" in self.config
        ):
            ov_p = resolve_overture_v3_routing_path(self.config, artifact_filename, subdir=subdir)
            if ov_p is not None:
                pq_paths.append(ov_p)
        if extra_expr and extra_expr.startswith("read_parquet('") and extra_expr.endswith("')"):
            pq_paths.append(Path(extra_expr[14:-2].replace("''", "'")))
        if not pq_paths:
            return extra_expr
        if len(pq_paths) == 1:
            esc = pq_paths[0].as_posix().replace("'", "''")
            base_expr = f"read_parquet('{esc}', hive_partitioning=false)"
        else:
            joined = ", ".join("'" + p.as_posix().replace("'", "''") + "'" for p in pq_paths)
            base_expr = f"read_parquet([{joined}], hive_partitioning=false)"
        if scope in ("toi", "halo") and "global.active_toi" in self.config:
            active_toi = str(self.config["global.active_toi"]).strip().strip('"').strip("'")
            if active_toi and (
                f"global.toi_{active_toi}" in self.config
                or load_perimeter_spec(self.config, active_toi, require_enabled=False) is not None
                or parse_toi_ring_slug(active_toi, config=self.config) is not None
            ):
                toi_hex = set(compute_toi_required_h3_res6(self.config, toi_slug=active_toi))
                pin_hex = (
                    parse_pinned_res6_scope(self.config["global.pinned_res6_scope"])
                    if "global.pinned_res6_scope" in self.config
                    else []
                )
                if pin_hex:
                    toi_hex = toi_hex & set(pin_hex)
                if toi_hex:
                    cols_set: Set[str] = set()
                    try:
                        cols_set = set(pq.read_schema(pq_paths[0].as_posix()).names)
                    except OSError:
                        cols_set = set()
                    if scope == "halo":
                        halo_ints = sorted({int(n) for h in toi_hex for n in h3_int.grid_disk(int(h, 16), 1)})
                        in_csv = ",".join(str(v) for v in halo_ints)
                        if "h3_res6" in cols_set:
                            return f"(SELECT * FROM {base_expr} WHERE COALESCE(h3_res6, 0) = 0 OR h3_res6 IN ({in_csv}))"
                        if "h3_res9" in cols_set or not cols_set:
                            return f"(SELECT * FROM {base_expr} WHERE COALESCE(h3_res9, 0) = 0 OR h3_to_parent_macro(h3_res9, 6) IN ({in_csv}))"
                        if "h3_res8" in cols_set:
                            return f"(SELECT * FROM {base_expr} WHERE COALESCE(h3_res8, 0) = 0 OR h3_to_parent_macro(h3_res8, 6) IN ({in_csv}))"
                        if "origin_res11" in cols_set:
                            return f"(SELECT * FROM {base_expr} WHERE COALESCE(origin_res11, 0) = 0 OR h3_to_parent_macro(origin_res11, 6) IN ({in_csv}))"
                        return base_expr
                    toi_ints = sorted(int(h, 16) for h in toi_hex)
                    in_csv = ",".join(str(v) for v in toi_ints)
                    if "h3_res6" in cols_set and "origin_res11" in cols_set:
                        return f"(SELECT * FROM {base_expr} WHERE (CASE WHEN COALESCE(h3_res6, 0) > 1000 THEN h3_res6 ELSE h3_to_parent_macro(origin_res11, 6) END) IN ({in_csv}))"
                    if "h3_res6" in cols_set:
                        return f"(SELECT * FROM {base_expr} WHERE h3_res6 IN ({in_csv}))"
                    if "h3_res9" in cols_set:
                        return f"(SELECT * FROM {base_expr} WHERE h3_to_parent_macro(h3_res9, 6) IN ({in_csv}))"
                    if "h3_res8" in cols_set:
                        return f"(SELECT * FROM {base_expr} WHERE h3_to_parent_macro(h3_res8, 6) IN ({in_csv}))"
                    if "origin_res11" in cols_set or not cols_set:
                        return f"(SELECT * FROM {base_expr} WHERE h3_to_parent_macro(origin_res11, 6) IN ({in_csv}))"
        return base_expr

    def discover_upstream_schema_exprs(
        self, schemas: Optional[List[str]] = None, dep_id: str = "filter_entity_store"
    ) -> Dict[str, str]:
        target_schemas = schemas if schemas is not None else self.get_active_schemas()
        dep_dir = self.inputs_dict[dep_id] if dep_id in self.inputs_dict else None
        exprs: Dict[str, str] = {}
        for schema in target_schemas:
            fname, legacy_fname = f"{schema}.parquet", f"{schema}_{self.toi_name}.parquet"
            if dep_dir is not None and (dep_dir / fname).exists():
                cand: Optional[Path] = dep_dir / fname
            elif dep_dir is not None and (dep_dir / legacy_fname).exists():
                cand = dep_dir / legacy_fname
            else:
                cand = self.find_upstream_file(fname)
            if cand is not None and cand.exists():
                exprs[schema] = f"read_parquet('{cand.as_posix()}')"
        return exprs
