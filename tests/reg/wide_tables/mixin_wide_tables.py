# tests/reg/wide_tables/mixin_wide_tables.py

from pathlib import Path
from typing import Dict, List, Sequence, Tuple
import h3

from core.utils.execution.exec_overture_locks import resolve_active_overture_release
from core.utils.utils_execution import get_stage_run_dir
from tests.base_test import BaseGeoETLTest


class WideTablesSuiteMixin(BaseGeoETLTest):
    """[REG-WIDE-01] & [GLOBAL-ARC-28] Shared base mixin for Dual Wide H3 Resolution 12 tests."""

    def resolve_h3_hierarchy(self, lat: float, lon: float) -> Tuple[int, int, int, int, str]:
        """Resolves (h3_res12, h3_res11, h3_res9, h3_res8, mag_hex) for a WGS84 coordinate."""
        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        parent_fn = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")
        raw_c12 = lat_fn(lat, lon, 12)
        c12 = raw_c12 if isinstance(raw_c12, int) else int(raw_c12, 16)
        mag_hex = hex(c12)[2:]
        c11 = parent_fn(mag_hex, 11)
        c9 = parent_fn(mag_hex, 9)
        c8 = parent_fn(mag_hex, 8)
        return (
            c12,
            c11 if isinstance(c11, int) else int(c11, 16),
            c9 if isinstance(c9, int) else int(c9, 16),
            c8 if isinstance(c8, int) else int(c8, 16),
            mag_hex,
        )

    def create_wide_stage_dirs(self, run_name: str, stage_ids: Sequence[str]) -> Tuple[Path, Dict[str, Path]]:
        """Creates an isolated run directory and requested upstream stage subdirectories."""
        run_dir = self.tmp_path / "data" / "runs" / run_name
        dirs: Dict[str, Path] = {}
        for sid in stage_ids:
            sdir = get_stage_run_dir(self.config, run_dir, sid)
            sdir.mkdir(parents=True, exist_ok=True)
            dirs[sid] = sdir
        return run_dir, dirs

    def write_contract_parquet(
        self, table_name: str, contract: Dict[str, str], rows: List[Dict[str, str]], out_path: Path
    ) -> None:
        """Creates a contract-typed DuckDB table and exports it to Parquet."""
        self.given_table(table_name, contract, rows)
        self.db.execute(f"COPY {table_name} TO '{out_path.as_posix()}' (FORMAT PARQUET)")

    def init_overture_v3_dirs(self, sub_name: str = "ov_v3") -> Tuple[Path, Path]:
        """Configures isolated OVERTURE v3 derived/{morphology,routing} directories inside tmp_path."""
        ov_base = self.tmp_path / sub_name
        rel = resolve_active_overture_release(self.config)
        self.config["ingest_overture_transit.overture_release"] = rel
        ds = str(self.config["ingest_overture_transit.overture_source_dataset"]).strip().strip('"').strip("'")
        self.config["global.overture_base_dir"] = ov_base.as_posix()
        morph_dir = ov_base / rel / ds / "derived" / "morphology"
        rout_dir = ov_base / rel / ds / "derived" / "routing"
        morph_dir.mkdir(parents=True, exist_ok=True)
        rout_dir.mkdir(parents=True, exist_ok=True)
        return morph_dir, rout_dir
