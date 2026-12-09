# tools/mixins/prepare_infra_sources/mixin_infra_config_sync.py

import csv
from datetime import datetime
import io
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Set, Tuple

logger = logging.getLogger(__name__)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class InfraConfigSyncMixin:
    """[GLOBAL-ARC-32] [REG-GTFS-01] [GLOBAL-ARC-25] [GLOBAL-ARC-27] Atomic 4-file INFRA config synchronizer."""

    @staticmethod
    def _write_text_atomic(target: Path, content: str) -> None:
        tmp_path = target.parent / f".{target.name}.tmp.{os.getpid()}"
        try:
            tmp_path.write_text(content, encoding="utf-8", newline="\n")
            os.replace(tmp_path, target)
        except OSError as exc:
            tmp_path.unlink(missing_ok=True)
            logger.error(f"[GLOBAL-ARC-32] [GLOBAL-ARC-27] Atomic config write failed for '{target.as_posix()}': {exc}")
            raise OSError(f"[GLOBAL-ARC-32] [GLOBAL-ARC-27] Atomic config write failed for '{target.as_posix()}': {exc}") from exc

    @staticmethod
    def _prepare_ini_sync_text(ini_path: Path, updates: Mapping[str, str]) -> str:
        raw = ini_path.read_text(encoding="utf-8")
        found: Set[str] = set()
        out_lines: List[str] = []
        for ln in raw.splitlines():
            stripped = ln.lstrip()
            if stripped and not stripped.startswith((";", "#", "[")) and "=" in ln and ln.split("=", 1)[0].strip() in updates:
                key_part = ln.split("=", 1)[0].strip()
                out_lines.append(f'{ln[: len(ln) - len(stripped)]}{key_part} = "{updates[key_part]}"')
                found.add(key_part)
            else:
                out_lines.append(ln)
        missing_keys = [k for k in updates if k not in found]
        if missing_keys:
            logger.error(f"[GLOBAL-ARC-32] [GLOBAL-ARC-27] Missing INI key(s) {missing_keys} in '{ini_path.as_posix()}'.")
            raise ValueError(f"[GLOBAL-ARC-32] [GLOBAL-ARC-27] Missing INI key(s) {missing_keys} in '{ini_path.as_posix()}'.")
        return "\n".join(out_lines) + ("\n" if raw.endswith("\n") else "")

    @staticmethod
    def _prepare_gtfs_csvs_sync_text(
        sources_csv: Path,
        profiles_csv: Path,
        drop_id: str,
        elected_date: str,
        normalized_sources: Mapping[str, Mapping[str, Any]],
        active_osm_bundle: str,
    ) -> Tuple[str, str, List[str], List[str]]:
        for label, val in (("drop_id", drop_id), ("elected_reference_date", elected_date)):
            if not _ISO_DATE_RE.fullmatch(val):
                logger.error(f"[GLOBAL-ARC-32] [REG-GTFS-01] Invalid ISO date for {label}: '{val}'.")
                raise ValueError(f"[GLOBAL-ARC-32] [REG-GTFS-01] Invalid ISO date for {label}: '{val}'.")
            try:
                datetime.strptime(val, "%Y-%m-%d")
            except ValueError as exc:
                logger.error(f"[GLOBAL-ARC-32] [REG-GTFS-01] Invalid calendar date for {label}: '{val}'.")
                raise ValueError(f"[GLOBAL-ARC-32] [REG-GTFS-01] Invalid calendar date for {label}: '{val}'.") from exc

        norm_ci: Dict[str, Mapping[str, Any]] = {str(k).strip().lower(): v for k, v in normalized_sources.items()}

        # 1) Validate and render gtfs_sources_cfg.csv in memory
        raw_src = sources_csv.read_text(encoding="utf-8")
        src_lines = raw_src.splitlines()
        src_idx = next((i for i, ln in enumerate(src_lines) if not ln.lstrip().startswith("#")), len(src_lines))
        src_comments, src_reader = src_lines[:src_idx], csv.DictReader(io.StringIO("\n".join(src_lines[src_idx:])))
        src_fields = list(src_reader.fieldnames or [])
        if any(c not in src_fields for c in ("folder_name", "enabled", "operator_release_tag", "valid_from", "valid_to")):
            logger.error(f"[GLOBAL-ARC-32] [REG-GTFS-01] Missing required columns in '{sources_csv.as_posix()}'.")
            raise ValueError(f"[GLOBAL-ARC-32] [REG-GTFS-01] Missing required columns in '{sources_csv.as_posix()}'.")

        src_rows: List[Dict[str, str]] = []
        updated_ops: List[str] = []
        for row in src_reader:
            if str(row["enabled"]).strip().lower() == "true":
                folder_raw = str(row["folder_name"]).strip()
                folder_ci = folder_raw.lower()
                if folder_ci not in norm_ci:
                    logger.error(f"[GLOBAL-ARC-32] [REG-GTFS-01] Enabled GTFS source '{folder_raw}' missing from normalized_gtfs_sources.")
                    raise ValueError(f"[GLOBAL-ARC-32] [REG-GTFS-01] Enabled GTFS source '{folder_raw}' missing from normalized_gtfs_sources.")
                meta = norm_ci[folder_ci]
                if "valid_from" not in meta or "valid_to" not in meta:
                    logger.error(f"[GLOBAL-ARC-32] [REG-GTFS-01] Missing valid_from/valid_to for GTFS source '{folder_raw}'.")
                    raise ValueError(f"[GLOBAL-ARC-32] [REG-GTFS-01] Missing valid_from/valid_to for GTFS source '{folder_raw}'.")
                v_from, v_to = str(meta["valid_from"]).strip(), str(meta["valid_to"]).strip()
                if not (_ISO_DATE_RE.fullmatch(v_from) and _ISO_DATE_RE.fullmatch(v_to)):
                    logger.error(f"[GLOBAL-ARC-32] [REG-GTFS-01] Malformed validity window '{v_from}..{v_to}' for '{folder_raw}'.")
                    raise ValueError(f"[GLOBAL-ARC-32] [REG-GTFS-01] Malformed validity window '{v_from}..{v_to}' for '{folder_raw}'.")
                try:
                    datetime.strptime(v_from, "%Y-%m-%d")
                    datetime.strptime(v_to, "%Y-%m-%d")
                except ValueError as exc:
                    logger.error(f"[GLOBAL-ARC-32] [REG-GTFS-01] Invalid validity calendar dates '{v_from}..{v_to}' for '{folder_raw}'.")
                    raise ValueError(f"[GLOBAL-ARC-32] [REG-GTFS-01] Invalid validity calendar dates '{v_from}..{v_to}' for '{folder_raw}'.") from exc
                if not (v_from <= elected_date <= v_to):
                    logger.error(f"[GLOBAL-ARC-32] [REG-GTFS-01] Elected date '{elected_date}' outside '{folder_raw}' [{v_from}..{v_to}].")
                    raise ValueError(f"[GLOBAL-ARC-32] [REG-GTFS-01] Elected date '{elected_date}' outside '{folder_raw}' [{v_from}..{v_to}].")
                row["operator_release_tag"], row["valid_from"], row["valid_to"] = drop_id, v_from, v_to
                updated_ops.append(folder_raw)
            src_rows.append(row)

        src_buf = io.StringIO()
        src_writer = csv.DictWriter(src_buf, fieldnames=src_fields, lineterminator="\n")
        src_writer.writeheader()
        src_writer.writerows(src_rows)
        src_text = "\n".join([*src_comments, src_buf.getvalue().rstrip("\n")]) + ("\n" if raw_src.endswith("\n") else "")

        # 2) Validate and render gtfs_profiles_cfg.csv in memory
        raw_prof = profiles_csv.read_text(encoding="utf-8")
        prof_lines = raw_prof.splitlines()
        prof_idx = next((i for i, ln in enumerate(prof_lines) if not ln.lstrip().startswith("#")), len(prof_lines))
        prof_comments, prof_reader = prof_lines[:prof_idx], csv.DictReader(io.StringIO("\n".join(prof_lines[prof_idx:])))
        prof_fields = list(prof_reader.fieldnames or [])
        if any(c not in prof_fields for c in ("profile_id", "enabled", "osm_bundle_id", "transit_reference_date")):
            logger.error(f"[GLOBAL-ARC-32] [REG-GTFS-01] Missing required columns in '{profiles_csv.as_posix()}'.")
            raise ValueError(f"[GLOBAL-ARC-32] [REG-GTFS-01] Missing required columns in '{profiles_csv.as_posix()}'.")

        prof_rows: List[Dict[str, str]] = []
        updated_profs: List[str] = []
        for row in prof_reader:
            if str(row["enabled"]).strip().lower() == "true" and str(row["osm_bundle_id"]).strip() == active_osm_bundle:
                row["transit_reference_date"] = elected_date
                updated_profs.append(str(row["profile_id"]).strip())
            prof_rows.append(row)
        if not updated_profs:
            logger.error(f"[GLOBAL-ARC-32] [REG-GTFS-01] No enabled GTFS profile for active_osm_bundle='{active_osm_bundle}'.")
            raise ValueError(f"[GLOBAL-ARC-32] [REG-GTFS-01] No enabled GTFS profile for active_osm_bundle='{active_osm_bundle}'.")

        prof_buf = io.StringIO()
        prof_writer = csv.DictWriter(prof_buf, fieldnames=prof_fields, lineterminator="\n")
        prof_writer.writeheader()
        prof_writer.writerows(prof_rows)
        prof_text = "\n".join([*prof_comments, prof_buf.getvalue().rstrip("\n")]) + ("\n" if raw_prof.endswith("\n") else "")
        return src_text, prof_text, updated_ops, updated_profs

    @classmethod
    def sync_infra_configs_from_manifest(
        cls: Any,
        root_dir: Path,
        config: Mapping[str, Any],
        payload: Mapping[str, Any],
        allow_missing_config_tree: bool = False,
    ) -> Dict[str, Any]:
        raw_src = str(config["global.gtfs_sources_cfg_csv"]).strip().strip('"').strip("'")
        raw_prof = str(config["global.gtfs_profiles_cfg_csv"]).strip().strip('"').strip("'")
        active_bundle = str(config["global.active_osm_bundle"]).strip().strip('"').strip("'")
        if not raw_src or not raw_prof or not active_bundle:
            logger.error("[GLOBAL-ARC-32] [GLOBAL-ARC-25] Empty mandatory INFRA sync config key(s).")
            raise ValueError("[GLOBAL-ARC-32] [GLOBAL-ARC-25] Empty mandatory INFRA sync config key(s).")

        abs_root = Path(os.path.abspath(str(root_dir)))
        repo_root = Path(os.path.abspath(str(Path(__file__).resolve().parents[3])))
        p_perim, p_cube = abs_root / "config/ini/global_crossborder_perimeters.ini", abs_root / "config/ini/global_routing_cube.ini"
        csv_paths: List[Path] = []
        for raw_csv in (raw_src, raw_prof):
            cand = Path(raw_csv)
            if cand.is_absolute():
                abs_c = Path(os.path.abspath(str(cand)))
                csv_paths.append(abs_root / abs_c.relative_to(repo_root) if (abs_root != repo_root and abs_c.is_relative_to(repo_root)) else abs_c)
            else:
                csv_paths.append(abs_root / cand)
        p_src, p_prof = csv_paths[0], csv_paths[1]
        targets = (p_perim, p_cube, p_src, p_prof)

        if not any(p.is_file() for p in targets) and allow_missing_config_tree:
            logger.info(f"[GLOBAL-ARC-32] Skipping 4-config INFRA sync: no config tree under '{abs_root.as_posix()}'.")
            return {"status": "skipped_no_config_tree", "files": []}
        missing = [p.as_posix() for p in targets if not p.is_file()]
        if missing:
            logger.error(f"[GLOBAL-ARC-32] [GLOBAL-ARC-27] Missing INFRA config file(s) for atomic sync: {missing}")
            raise FileNotFoundError(f"[GLOBAL-ARC-32] [GLOBAL-ARC-27] Missing INFRA config file(s) for atomic sync: {missing}")

        drop_id, elected_date, norm_sources = str(payload["drop_id"]).strip(), str(payload["elected_reference_date"]).strip(), payload["normalized_gtfs_sources"]
        perim_txt = cls._prepare_ini_sync_text(p_perim, {"active_infra_drop": drop_id})
        cube_txt = cls._prepare_ini_sync_text(p_cube, {"osm_release": drop_id, "gtfs_release": drop_id})
        src_txt, prof_txt, updated_ops, updated_profs = cls._prepare_gtfs_csvs_sync_text(p_src, p_prof, drop_id, elected_date, norm_sources, active_bundle)
        for target_path, rendered in ((p_perim, perim_txt), (p_cube, cube_txt), (p_src, src_txt), (p_prof, prof_txt)):
            cls._write_text_atomic(target_path, rendered)

        logger.info(f"[GLOBAL-ARC-32] Atomically synced 4 INFRA configs for drop='{drop_id}' (date='{elected_date}', bundle='{active_bundle}', operators={len(updated_ops)}, profiles={len(updated_profs)}).")
        return {
            "status": "synced", "drop_id": drop_id, "elected_reference_date": elected_date, "active_osm_bundle": active_bundle,
            "updated_operators": updated_ops, "updated_profiles": updated_profs, "files": [p.as_posix() for p in targets],
        }
