# tools/migrate_infra_layout.py

import argparse
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional, Tuple
import pyarrow.parquet as pq

from core.utils.execution.exec_gtfs_profiles import resolve_active_gtfs_profile
from core.utils.execution.exec_valhalla_cache import compute_valhalla_graph_fingerprint
from tools.base_tool import BaseCLITool

logger = logging.getLogger(__name__)


class MigrateInfraLayoutTool(BaseCLITool):
    """[REG-VAL-11] & [GLOBAL-ARC-27] Lossless migration tool from legacy data/in & data/valhalla_tiles to data/infra/ (infra_v2)."""

    def _resolve(self, raw_path: str) -> Path:
        p = Path(str(raw_path).strip().strip('"').strip("'"))
        return p if p.is_absolute() else (self.root_dir / p)

    @staticmethod
    def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.parent / f".{path.name}.tmp.{os.getpid()}"
        try:
            tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp, path)
        except Exception as exc:
            tmp.unlink(missing_ok=True)
            logger.error(f"[REG-VAL-11] [GLOBAL-ARC-27] Failed atomic JSON write {path}: {exc}")
            raise RuntimeError(f"[REG-VAL-11] [GLOBAL-ARC-27] Failed atomic JSON write {path}: {exc}") from exc

    @staticmethod
    def _sha256_file(path: Path) -> str:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1048576), b""):
                h.update(chunk)
        return h.hexdigest()

    @staticmethod
    def _move_dir_contents(src: Path, dst: Path) -> int:
        if not src.is_dir():
            return 0
        dst.mkdir(parents=True, exist_ok=True)
        moved = 0
        for item in sorted(src.iterdir()):
            target = dst / item.name
            if not target.exists():
                shutil.move(item.as_posix(), target.as_posix())
                moved += 1
        if src.is_dir() and not any(src.iterdir()):
            src.rmdir()
        return moved

    def _compute_resolved_fingerprint(self) -> Tuple[str, Dict[str, Any]]:
        eff_cfg: Dict[str, Any] = dict(self.config)
        for k in ("global.valhalla_osm_pbf_path", "global.gtfs_sources_cfg_csv", "global.gtfs_route_types_cfg_csv", "global.valhalla_routing_profiles_cfg_csv"):
            eff_cfg[k] = self._resolve(str(self.config[k])).as_posix()
        return compute_valhalla_graph_fingerprint(eff_cfg)

    def _detect_legacy_fingerprint(self, new_hash: str, vc_base: Path, infra_manifest_p: Path) -> Optional[str]:
        legacy_vc = self.root_dir / "data/in/valhalla_cache"
        if legacy_vc.is_dir():
            for entry in sorted(legacy_vc.iterdir()):
                if entry.is_dir():
                    return entry.name
        for candidate in (infra_manifest_p, vc_base / new_hash / "cache_manifest.json"):
            if candidate.is_file():
                doc = json.loads(candidate.read_text(encoding="utf-8"))
                if isinstance(doc, dict) and isinstance(doc.get("legacy_fingerprint"), str) and doc["legacy_fingerprint"]:
                    return str(doc["legacy_fingerprint"])
        return None

    def _run_rollback(self, new_hash: str, legacy_fp: Optional[str]) -> Dict[str, Any]:
        gtfs_rel = str(self.config["global.gtfs_release"]).strip().strip('"').strip("'")
        tb_dir = self._resolve(str(self.config["global.transit_baseline_dir"])) / gtfs_rel
        vt_base = self._resolve(str(self.config["global.valhalla_tiles_base_dir"]))
        vc_base = self._resolve(str(self.config["global.valhalla_cache_dir"]))
        infra_manifest_p = self._resolve(str(self.config["global.infra_manifest_path"]))
        if infra_manifest_p.is_file():
            doc = json.loads(infra_manifest_p.read_text(encoding="utf-8"))
            new_hash = str(doc.get("graph_hash") or new_hash)
            legacy_fp = str(doc.get("legacy_fingerprint") or legacy_fp or "")
        ops: List[str] = []
        (tb_dir / "transit_baseline_manifest.json").unlink(missing_ok=True)
        if self._move_dir_contents(tb_dir, self.root_dir / "data/in/transit_baseline"):
            ops.append("rollback:transit_baseline")
        vt_dir = vt_base / new_hash
        (vt_dir / "valhalla_tiles_manifest.json").unlink(missing_ok=True)
        if self._move_dir_contents(vt_dir, self.root_dir / "data/valhalla_tiles"):
            ops.append("rollback:valhalla_tiles")
        active_link = vt_base / "active"
        if active_link.is_symlink() or active_link.exists():
            active_link.unlink()
            ops.append("unlink:valhalla_tiles/active")
        if legacy_fp and (vc_base / new_hash).is_dir():
            dst_vc = self.root_dir / "data/in/valhalla_cache" / legacy_fp
            self._move_dir_contents(vc_base / new_hash, dst_vc)
            cm_p = dst_vc / "cache_manifest.json"
            if cm_p.is_file():
                cm_doc = json.loads(cm_p.read_text(encoding="utf-8"))
                cm_doc["graph_fingerprint"] = legacy_fp
                cm_doc.pop("legacy_fingerprint", None)
                self._atomic_write_json(cm_p, cm_doc)
            ops.append(f"rollback:valhalla_cache->{legacy_fp}")
        if infra_manifest_p.is_file():
            infra_manifest_p.unlink()
            ops.append("unlink:infra_manifest.json")
        return {"mode": "rollback", "graph_hash": new_hash, "legacy_fingerprint": legacy_fp, "operations": ops}

    def execute(self, dry_run: bool = False, rollback: bool = False) -> Dict[str, Any]:
        new_hash, fp_manifest = self._compute_resolved_fingerprint()
        osm_rel = str(self.config["global.osm_release"]).strip().strip('"').strip("'")
        gtfs_rel = str(self.config["global.gtfs_release"]).strip().strip('"').strip("'")
        active_prof = resolve_active_gtfs_profile(self.config)
        ref_date, ref_time = str(active_prof["transit_reference_date"]), str(active_prof["transit_reference_time"])
        tb_dir = self._resolve(str(self.config["global.transit_baseline_dir"])) / gtfs_rel
        vt_base = self._resolve(str(self.config["global.valhalla_tiles_base_dir"]))
        vt_tar_active = self._resolve(str(self.config["global.valhalla_tiles_tar_path"]))
        vt_dir = vt_base / new_hash
        vc_base = self._resolve(str(self.config["global.valhalla_cache_dir"]))
        vc_dir = vc_base / new_hash
        raw_gtfs = self._resolve(str(self.config["global.gtfs_root_dir"])) / gtfs_rel
        patched_dir = self._resolve(str(self.config["global.gtfs_patched_base_dir"])) / f"{gtfs_rel}_{ref_date}"
        infra_manifest_p = self._resolve(str(self.config["global.infra_manifest_path"]))
        legacy_fp = self._detect_legacy_fingerprint(new_hash, vc_base, infra_manifest_p)
        if rollback:
            return self._run_rollback(new_hash, legacy_fp)

        legacy_tb, legacy_vt, legacy_vc_root = self.root_dir / "data/in/transit_baseline", self.root_dir / "data/valhalla_tiles", self.root_dir / "data/in/valhalla_cache"
        legacy_tmp = self.root_dir / "data/tmp"
        root_logs = sorted((self.root_dir / "data").glob("*.log")) if (self.root_dir / "data").is_dir() else []
        ops: List[str] = [f"symlink:{(vt_base / 'active').as_posix()}->{new_hash}", f"manifest:{infra_manifest_p.as_posix()}"]
        if legacy_tb.is_dir():
            ops.append(f"move:{legacy_tb.as_posix()}->{tb_dir.as_posix()}")
        if legacy_vt.is_dir():
            ops.append(f"move:{legacy_vt.as_posix()}->{vt_dir.as_posix()}")
        if legacy_fp and (legacy_vc_root / legacy_fp).is_dir():
            ops.append(f"move:{(legacy_vc_root / legacy_fp).as_posix()}->{vc_dir.as_posix()}")
        if raw_gtfs.is_dir() and not (patched_dir / "gtfs_patched_manifest.json").is_file():
            ops.append(f"copy:{raw_gtfs.as_posix()}->{patched_dir.as_posix()}")
        if legacy_tmp.exists():
            ops.append(f"purge:{legacy_tmp.as_posix()}")
        ops.extend(f"purge:{lf.as_posix()}" for lf in root_logs)
        if dry_run:
            return {"mode": "dry_run", "graph_hash": new_hash, "legacy_fingerprint": legacy_fp, "operations": ops}

        now_utc = datetime.now(timezone.utc).isoformat()
        self._move_dir_contents(legacy_tb, tb_dir)
        tb_dir.mkdir(parents=True, exist_ok=True)
        tb_files = {p.name: {"rows": int(pq.read_metadata(p).num_rows), "size_bytes": int(p.stat().st_size), "sha256": self._sha256_file(p)} for p in sorted(tb_dir.glob("*.parquet"))}
        self._atomic_write_json(tb_dir / "transit_baseline_manifest.json", {"schema_version": "infra_v2", "gtfs_release": gtfs_rel, "transit_reference_date": ref_date, "transit_reference_time": ref_time, "producer_run_id": "MIGRATION_OM91", "created_at_utc": now_utc, "files": tb_files})
        self._move_dir_contents(legacy_vt, vt_dir)
        vt_dir.mkdir(parents=True, exist_ok=True)
        tmp_link = vt_base / f".active.tmp.{os.getpid()}"
        tmp_link.unlink(missing_ok=True)
        os.symlink(new_hash, tmp_link)
        os.replace(tmp_link, vt_base / "active")
        tar_p, vj_p = vt_dir / "valhalla_tiles.tar", vt_dir / "valhalla.json"
        self._atomic_write_json(vt_dir / "valhalla_tiles_manifest.json", {"schema_version": "infra_v2", "graph_hash": new_hash, "legacy_fingerprint": legacy_fp, "osm_release": osm_rel, "gtfs_release": gtfs_rel, "transit_reference_date": ref_date, "transit_reference_time": ref_time, "valhalla_tiles_tar_size_bytes": int(tar_p.stat().st_size) if tar_p.is_file() else 0, "valhalla_json_sha256": self._sha256_file(vj_p) if vj_p.is_file() else "missing", "workarounds_applied": ["vbt_sigsegv_-4789", "clear_kBicycleAccess_0x4004"]})
        if legacy_fp and (legacy_vc_root / legacy_fp).is_dir():
            self._move_dir_contents(legacy_vc_root / legacy_fp, vc_dir)
            if legacy_vc_root.is_dir() and not any(legacy_vc_root.iterdir()):
                legacy_vc_root.rmdir()
        vc_dir.mkdir(parents=True, exist_ok=True)
        cm_p = vc_dir / "cache_manifest.json"
        cm_doc: Dict[str, Any] = json.loads(cm_p.read_text(encoding="utf-8")) if cm_p.is_file() else {"tables": {}}
        cm_doc.update({"schema_version": "infra_v2", "graph_fingerprint": new_hash, "legacy_fingerprint": legacy_fp, "fingerprint_inputs": fp_manifest, "updated_at_utc": now_utc})
        self._atomic_write_json(cm_p, cm_doc)
        if raw_gtfs.is_dir() and not (patched_dir / "gtfs_patched_manifest.json").is_file():
            shutil.copytree(raw_gtfs, patched_dir, dirs_exist_ok=True)
        patched_dir.mkdir(parents=True, exist_ok=True)
        self._atomic_write_json(patched_dir / "gtfs_patched_manifest.json", {"schema_version": "infra_v2", "gtfs_release": gtfs_rel, "transit_reference_date": ref_date, "producer_run_id": "MIGRATION_OM91", "created_at_utc": now_utc, "source_dir": raw_gtfs.as_posix()})
        iso_toi = cm_doc.get("tables", {}).get("valhalla_isochrones_res9", {}).get("toi")
        self._atomic_write_json(infra_manifest_p, {"schema_version": "infra_v2", "updated_at_utc": now_utc, "producer_run_id": "MIGRATION_OM91", "osm_release": osm_rel, "gtfs_release": gtfs_rel, "transit_reference_date": ref_date, "transit_reference_time": ref_time, "graph_hash": new_hash, "legacy_fingerprint": legacy_fp, "active_artifacts": {"transit_baseline": tb_dir.as_posix(), "valhalla_tiles": vt_dir.as_posix(), "valhalla_tiles_active": (vt_base / "active").as_posix(), "valhalla_tiles_tar": vt_tar_active.as_posix(), "valhalla_cache": vc_dir.as_posix(), "gtfs_patched": patched_dir.as_posix()}, "isochrones_coverage_tois": [iso_toi] if isinstance(iso_toi, str) and iso_toi else []})
        if legacy_tmp.exists():
            shutil.rmtree(legacy_tmp)
        for lf in root_logs:
            lf.unlink(missing_ok=True)
        return {"mode": "migrate", "graph_hash": new_hash, "legacy_fingerprint": legacy_fp, "operations": ops}


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="[REG-VAL-11] Lossless infra_v2 disk layout migration tool.")
    parser.add_argument("--dry-run", action="store_true", help="Print planned migration operations without writing.")
    parser.add_argument("--rollback", action="store_true", help="Rollback infra_v2 migration to legacy paths.")
    args = parser.parse_args(argv)
    print(json.dumps(MigrateInfraLayoutTool().execute(dry_run=bool(args.dry_run), rollback=bool(args.rollback)), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
