# core/mixins/base_processor/mixin_relation_introspection.py

from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set
import duckdb

_VALID_ROUTING_STRATA = {
    "STRATUM_0_DISCRETE_POLE",
    "STRATUM_1_PROXIMITY_R11",
    "STRATUM_2_QUARTER_R10",
    "STRATUM_3_CATCHMENT_R9",
    "STRATUM_0_NON_ROUTED",
}
_STRATUM_CSV_NAMES = (
    "routing_tuples_cfg.csv",
    "wide_isochrone_tuples_cfg.csv",
    "wide_daas_kpis_cfg.csv",
    "road_magnets_cfg.csv",
    "pyramid_strata_nms_cfg.csv",
)
_VALID_LANGUAGE_ZONES = {"*", "FR", "NL", "DE", "FR_NL", "FR_DE_LB"}


class RelationIntrospectionMixin:
    """
    [GLOBAL-ARC-25], [GLOBAL-ARC-31], [REG-GEO-04] & [REG-VAL-08] DuckDB relation column introspection,
    canonical entity_id resolution, and Time Capsule *_cfg.csv loader with routing_stratum validation.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]
    _csv_cfg_cache: Dict[str, Dict[str, Dict[str, str]]]

    def get_relation_columns(
        self,
        expr: str,
        target_conn: Optional[duckdb.DuckDBPyConnection] = None,
    ) -> List[str]:
        active_conn = target_conn if target_conn is not None else self.conn
        try:
            rows = active_conn.execute(f"DESCRIBE SELECT * FROM {expr}").fetchall()
            return [str(r[0]) for r in rows]
        except duckdb.Error:
            return []

    def resolve_entity_id_expr(
        self,
        expr: str,
        cols: Optional[List[str]] = None,
        target_conn: Optional[duckdb.DuckDBPyConnection] = None,
    ) -> str:
        """
        [REG-GEO-04] Resolves canonical parent entity_id expression on clipped or raw tables,
        stripping any physical 15-hex-char H3 fragment suffix (<uuid>_<h3_hex15>_<idx>).
        """
        resolved_cols = (
            cols
            if cols is not None
            else self.get_relation_columns(expr, target_conn=target_conn)
        )
        base_expr = (
            "COALESCE(NULLIF(entity_id, id), id)"
            if "entity_id" in resolved_cols
            else "id"
        )
        return f"regexp_replace({base_expr}::VARCHAR, '_[0-9a-f]{{15}}_[0-9]+$', '')"

    def _validate_routing_stratum_csv(
        self, csv_name: str, rows_by_pk: Dict[str, Dict[str, str]]
    ) -> None:
        """[REG-VAL-08] & [GLOBAL-ARC-25] Fail-Fast validation of routing_stratum invariants on CSV load."""
        target_csv = next(
            (c for c in _STRATUM_CSV_NAMES if csv_name == c or csv_name.endswith(c)),
            "",
        )
        if not target_csv:
            return
        for pk, row in rows_by_pk.items():
            stratum = row["routing_stratum"].strip()
            if stratum not in _VALID_ROUTING_STRATA:
                raise ValueError(
                    f"[REG-VAL-08] [GLOBAL-ARC-25] Invalid or missing routing_stratum in '{csv_name}' for '{pk}': '{stratum}'."
                )
            if target_csv == "routing_tuples_cfg.csv":
                is_enabled = row["enabled"].strip().lower() == "true"
                quota = int(row["knn_quota"].strip())
                q_grp = row["quota_group_slug"].strip()
                e_role = row["entity_role"].strip()
                if not q_grp:
                    raise ValueError(
                        f"[REG-VAL-08] [GLOBAL-ARC-25] Missing quota_group_slug in routing_tuples_cfg.csv for '{pk}'."
                    )
                is_deferred_transit = (not is_enabled) and (e_role == "TRANSIT_STOP")
                if stratum == "STRATUM_0_DISCRETE_POLE" and ((not is_enabled and not is_deferred_transit) or quota < 1 or q_grp == "NONE"):
                    raise ValueError(
                        f"[REG-VAL-08] [GLOBAL-ARC-25] STRATUM_0_DISCRETE_POLE tuple '{pk}' in routing_tuples_cfg.csv must have enabled=true (or deferred TRANSIT_STOP), knn_quota >= 1, and quota_group_slug != 'NONE'."
                    )
                if stratum == "STRATUM_0_NON_ROUTED" and (is_enabled or quota != 0 or q_grp != "NONE"):
                    raise ValueError(
                        f"[REG-VAL-08] [GLOBAL-ARC-25] STRATUM_0_NON_ROUTED tuple '{pk}' in routing_tuples_cfg.csv must have enabled=false, knn_quota == 0, and quota_group_slug == 'NONE'."
                    )
                if quota > 0 and e_role != "NMS_POLE" and ((not is_enabled and not is_deferred_transit) or stratum != "STRATUM_0_DISCRETE_POLE"):
                    raise ValueError(
                        f"[REG-VAL-08] [GLOBAL-ARC-25] Tuple '{pk}' with knn_quota > 0 in routing_tuples_cfg.csv must have enabled=true (or deferred TRANSIT_STOP) and STRATUM_0_DISCRETE_POLE."
                    )
                if not row["canonical_cat_key"].strip() or row["is_2d_terminal_node"].strip().lower() not in ("true", "false"):
                    raise ValueError(
                        f"[REG-VAL-08] [GLOBAL-ARC-25] Invalid canonical_cat_key or is_2d_terminal_node in routing_tuples_cfg.csv for '{pk}'."
                    )
            elif target_csv == "pyramid_strata_nms_cfg.csv":
                ring_k = int(row["ring_k"].strip())
                rw_parts = [p.strip() for p in row["ring_weights_pipe"].strip().split("|")]
                if (
                    stratum not in {"STRATUM_1_PROXIMITY_R11", "STRATUM_2_QUARTER_R10", "STRATUM_3_CATCHMENT_R9"}
                    or int(row["h3_res"].strip()) not in (9, 10, 11)
                    or ring_k != 3
                    or int(row["nms_k"].strip()) != 3
                    or len(rw_parts) != ring_k + 1
                    or any(float(w) <= 0.0 for w in rw_parts)
                    or float(row["tau_abs_floor"].strip()) <= 0
                    or float(row["tau_med_urban"].strip()) < float(row["tau_abs_floor"].strip())
                    or float(row["rel_res8_mean_floor"].strip()) <= 0.0
                    or int(row["knn_quota"].strip()) < 1
                ):
                    raise ValueError(
                        f"[REG-VAL-08] [GLOBAL-ARC-25] Invalid pyramid NMS configuration for stratum '{pk}' in '{csv_name}'."
                    )
            elif target_csv == "wide_daas_kpis_cfg.csv":
                tgt = row["target_group_or_slug"].strip()
                if (tgt == "NONE" and stratum != "STRATUM_0_NON_ROUTED") or (tgt != "NONE" and stratum == "STRATUM_0_NON_ROUTED"):
                    raise ValueError(
                        f"[REG-VAL-08] [GLOBAL-ARC-25] Invalid routing_stratum '{stratum}' for KPI '{pk}' (target='{tgt}')."
                    )
            elif target_csv == "road_magnets_cfg.csv":
                hw_slug = row["highway_target_slug"].strip()
                expected = "STRATUM_0_NON_ROUTED" if hw_slug == "NONE" else "STRATUM_0_DISCRETE_POLE"
                if stratum != expected:
                    raise ValueError(
                        f"[REG-VAL-08] [GLOBAL-ARC-25] Invalid routing_stratum '{stratum}' for road_class '{pk}' (highway_target_slug='{hw_slug}', expected '{expected}')."
                    )

    def load_cfg_csv_to_temp_table(
        self, cfg_key: str, table_name: str
    ) -> Dict[str, Dict[str, str]]:
        """
        [GLOBAL-ARC-25], [GLOBAL-ARC-31] & [REG-VAL-08] Reads self.config[cfg_key], creates a DuckDB TEMP TABLE
        via read_csv_auto(comment='#', header=true, all_varchar=true), and returns a dict keyed by col 0.
        """
        if cfg_key not in self.config:
            raise KeyError(f"[GLOBAL-ARC-25] Missing '{cfg_key}' in configuration.")
        if hasattr(self, "_csv_cfg_cache") and table_name in self._csv_cfg_cache:
            return self._csv_cfg_cache[table_name]
        raw_path = str(self.config[cfg_key]).strip()
        csv_path = Path(raw_path)
        if not csv_path.exists():
            fallback_path = Path("config/csv") / csv_path.name
            if fallback_path.exists():
                csv_path = fallback_path
            else:
                raise FileNotFoundError(
                    f"[GLOBAL-ARC-25] CSV configuration file missing for '{cfg_key}': '{csv_path.as_posix()}'."
                )

        csv_posix = csv_path.as_posix()
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE {table_name} AS "
            f"SELECT * FROM read_csv_auto('{csv_posix}', comment='#', header=true, all_varchar=true)"
        )
        cur = self.conn.execute(f"SELECT * FROM {table_name}")
        col_names = [str(desc[0]) for desc in (cur.description or [])]
        records = cur.fetchall()
        if not col_names:
            return {}

        has_country = "country_iso2" in col_names
        has_lang = "language_zone" in col_names
        active_countries: Set[str] = set()
        if has_country:
            active_countries = {
                str(c).strip() for c in self.config["global.active_countries"] if str(c).strip()
            }
            if not active_countries:
                raise ValueError("[GLOBAL-ARC-25] Empty global.active_countries.")
        out: Dict[str, Dict[str, str]] = {}
        seen_pks: Set[str] = set()
        for row_idx, row in enumerate(records, start=1):
            row_dict: Dict[str, str] = {}
            for i in range(len(col_names)):
                val = str(row[i]).strip() if row[i] is not None else ""
                if not val:
                    raise ValueError(
                        f"[GLOBAL-ARC-25] Empty/NULL cell in '{csv_path.name}' at row {row_idx}, column '{col_names[i]}'."
                    )
                row_dict[col_names[i]] = val
            pk = row_dict[col_names[0]]
            if pk in seen_pks:
                raise ValueError(
                    f"[GLOBAL-ARC-25] Duplicate primary key '{pk}' in '{csv_path.name}' at row {row_idx}."
                )
            seen_pks.add(pk)
            if has_lang:
                lz = row_dict["language_zone"]
                if lz not in _VALID_LANGUAGE_ZONES:
                    raise ValueError(
                        f"[GLOBAL-ARC-25] Invalid language_zone '{lz}' in '{csv_path.name}' at row {row_idx}."
                    )
            if has_country:
                c_iso = row_dict["country_iso2"]
                if not re.fullmatch(r"\*|[A-Z]{2}", c_iso):
                    raise ValueError(
                        f"[GLOBAL-ARC-25] Invalid country_iso2 '{c_iso}' in '{csv_path.name}' at row {row_idx}."
                    )
                if c_iso not in active_countries:
                    continue
            out[pk] = row_dict
        if has_country:
            in_sql = ", ".join(
                f"'{c.replace(chr(39), chr(39) * 2)}'" for c in sorted(active_countries)
            )
            self.conn.execute(
                f"DELETE FROM {table_name} WHERE TRIM(country_iso2) NOT IN ({in_sql})"
            )
        if csv_path.name in ("routing_tuples_cfg.csv", "wide_isochrone_tuples_cfg.csv"):
            from core.utils.config.ssot_footprint_resolver import resolve_toi_active_operators
            active_ops = resolve_toi_active_operators(self.config)
            drop_pks = [
                pk for pk, r in out.items()
                if r["entity_role"] == "TRANSIT_STOP" and r["enabled"].lower() == "true" and r["primary_cat"] not in active_ops
            ]
            for pk in drop_pks:
                out.pop(pk, None)
            if active_ops:
                ops_sql = ", ".join(f"'{o.replace(chr(39), chr(39) * 2)}'" for o in sorted(active_ops))
                self.conn.execute(
                    f"DELETE FROM {table_name} WHERE TRIM(entity_role) = 'TRANSIT_STOP' "
                    f"AND LOWER(TRIM(enabled)) = 'true' AND TRIM(primary_cat) NOT IN ({ops_sql})"
                )
            else:
                self.conn.execute(
                    f"DELETE FROM {table_name} WHERE TRIM(entity_role) = 'TRANSIT_STOP' AND LOWER(TRIM(enabled)) = 'true'"
                )
        self._validate_routing_stratum_csv(csv_path.name, out)
        if hasattr(self, "_csv_cfg_cache"):
            self._csv_cfg_cache[table_name] = out
        return out
