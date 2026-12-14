# core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_flat_catalog.py

import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import pyarrow.parquet as pq

DATARADE_EXPOSURE_CATEGORY_MAP: Dict[str, str] = {
    "PUBLIC_LISTING": "public",
    "PRIVATE_OFFER": "private",
    "FREE_SAMPLE": "free_sample",
}

DATARADE_SKU_FILE_PREFIX: Dict[str, str] = {
    "PRO_FULL": "pro_full",
    "FREE_SAMPLE": "sample",
    "V1_PROPTECH_RESIDENTIAL": "v1_proptech",
    "V2_RETAIL_FRANCHISE": "v2_retail",
    "V3_MOBILITY_GTFS": "v3_mobility",
    "V4_INSURANCE_CLIMATE_ENV": "v4_insurance",
    "V5_INDUSTRY_LOGISTICS": "v5_logistics",
    "V6_CROSSBORDER_BENELUX": "v6_crossborder",
}

DATARADE_PACK_THEME_MAP: Dict[str, str] = {
    "pack_spine_res12": "01_address_grid_res12",
    "pack_local_res12": "02_buildings_street_res12",
    "pack_magnets_res12_pro": "03_commerce_poi_res12",
    "pack_poles_hierarchy_res12": "04_urban_poles_res12",
    "poles_hierarchy_ref": "04_urban_poles_ref",
    "pack_gtfs_tt_res12_full": "05_transit_travel_times_res12",
    "pack_gtfs_tt_res12_mob": "05_transit_mobility_res12",
}

DATARADE_SKU_FLAT_PACKS: Dict[str, Tuple[str, ...]] = {
    "PRO_FULL": ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "poles_hierarchy_ref", "pack_gtfs_tt_res12_full"),
    "FREE_SAMPLE": ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "poles_hierarchy_ref", "pack_gtfs_tt_res12_mob"),
    "V1_PROPTECH_RESIDENTIAL": ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "pack_gtfs_tt_res12_full"),
    "V2_RETAIL_FRANCHISE": ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "poles_hierarchy_ref"),
    "V3_MOBILITY_GTFS": ("pack_spine_res12", "pack_local_res12", "pack_poles_hierarchy_res12", "pack_gtfs_tt_res12_mob"),
    "V4_INSURANCE_CLIMATE_ENV": ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_pro"),
    "V5_INDUSTRY_LOGISTICS": ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "pack_gtfs_tt_res12_mob"),
    "V6_CROSSBORDER_BENELUX": ("pack_spine_res12", "pack_poles_hierarchy_res12", "pack_gtfs_tt_res12_mob"),
}


class DataradeFlatCatalogMixin:
    """[REG-EXP-03] [GLOBAL-ARC-27] Buyer-facing flat 01..06 Datarade catalog materializer and S3 upload manifest writer."""

    def resolve_datarade_route_flat_specs(self: Any, route: Mapping[str, Any]) -> Dict[str, Any]:
        """1. Validates exposure_mode and sku_id Fail-Fast and returns buyer-facing flat directory and pack specs."""
        exp_mode = str(route["exposure_mode"]).strip()
        sku_id = str(route["sku_id"]).strip()
        t_slug = str(route["territory_slug"]).strip()
        route_id = str(route["route_id"]).strip()
        if exp_mode not in DATARADE_EXPOSURE_CATEGORY_MAP:
            raise ValueError(
                f"[REG-EXP-03] Unsupported Datarade exposure_mode '{exp_mode}' for route '{route_id}' "
                f"(expected one of {sorted(DATARADE_EXPOSURE_CATEGORY_MAP)})."
            )
        if sku_id not in DATARADE_SKU_FILE_PREFIX or sku_id not in DATARADE_SKU_FLAT_PACKS:
            raise ValueError(
                f"[REG-EXP-03] Unsupported Datarade SKU '{sku_id}' for route '{route_id}' "
                f"(expected one of {sorted(DATARADE_SKU_FLAT_PACKS)})."
            )
        category = DATARADE_EXPOSURE_CATEGORY_MAP[exp_mode]
        prefix = DATARADE_SKU_FILE_PREFIX[sku_id]
        return {
            "category": category,
            "territory_slug": t_slug,
            "sku_id": sku_id,
            "route_id": route_id,
            "prefix": prefix,
            "rel_dir": f"data/{category}/{t_slug}/{sku_id}",
            "flat_packs": DATARADE_SKU_FLAT_PACKS[sku_id],
        }

    def _link_or_copy_zero_copy(self: Any, src_file: Path, dst_file: Path) -> Path:
        """2. Creates a zero-copy hardlink from src_file to dst_file with EXDEV copy2 fallback and tagged Fail-Fast."""
        real_src = Path(src_file).resolve()
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        if dst_file.exists() or dst_file.is_symlink():
            if not dst_file.is_symlink() and dst_file.exists() and os.path.samefile(real_src, dst_file):
                return dst_file
            dst_file.unlink()
        try:
            os.link(real_src, dst_file)
        except OSError as exc:
            if exc.errno == errno.EXDEV:
                shutil.copy2(real_src, dst_file)
            else:
                raise OSError(
                    f"[REG-EXP-03] [GLOBAL-ARC-27] Failed to link '{real_src.as_posix()}' -> '{dst_file.as_posix()}': {exc}"
                ) from exc
        return dst_file

    def materialize_datarade_flat_catalog(
        self: Any,
        canonical_root: Path,
        rollups_root: Path,
        portal_dir: Path,
        scope: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """3. Materializes flat 01..06 Datarade deliverables per route via zero-copy hardlinks (0 canonical/, 0 rollups/, 0 res8)."""
        c_root, r_root = Path(canonical_root), Path(rollups_root)
        p_dir = Path(portal_dir)
        portal_data_dir = p_dir / "data"
        if portal_data_dir.exists():
            p_res, c_res, r_res = portal_data_dir.resolve(), c_root.resolve(), r_root.resolve()
            if p_res != c_res and p_res != r_res and p_res not in c_res.parents and p_res not in r_res.parents:
                shutil.rmtree(portal_data_dir)
        for legacy_sub in ("canonical", "rollups"):
            leg_dir = portal_data_dir / legacy_sub
            if leg_dir.exists():
                leg_res = leg_dir.resolve()
                if leg_res != c_root.resolve() and leg_res != r_root.resolve():
                    shutil.rmtree(leg_dir)

        deliverables: List[Dict[str, Any]] = []
        for route in scope["routes"]:
            spec = self.resolve_datarade_route_flat_specs(route)
            cat, t_slug, sku_id, route_id, pfx = (
                spec["category"],
                spec["territory_slug"],
                spec["sku_id"],
                spec["route_id"],
                spec["prefix"],
            )
            dst_dir = p_dir / spec["rel_dir"]
            for pack_id in spec["flat_packs"]:
                theme = DATARADE_PACK_THEME_MAP[pack_id]
                src_d = c_root / pack_id / f"territory={t_slug}"
                if not src_d.is_dir():
                    continue
                src_files = [p for p in sorted(src_d.glob("*.parquet")) if p.is_file()]
                if len(src_files) == 1:
                    dst_p = self._link_or_copy_zero_copy(src_files[0], dst_dir / f"{pfx}_{theme}.parquet")
                    deliverables.append({
                        "path": dst_p, "rel_path": dst_p.relative_to(p_dir).as_posix(), "category": cat,
                        "territory_slug": t_slug, "sku_id": sku_id, "route_id": route_id,
                        "pack_id": pack_id, "theme_slug": theme, "ext": ".parquet",
                    })
                elif len(src_files) > 1:
                    for idx, sf in enumerate(src_files, start=1):
                        dst_p = self._link_or_copy_zero_copy(sf, dst_dir / f"{pfx}_{theme}_part{idx:02d}.parquet")
                        deliverables.append({
                            "path": dst_p, "rel_path": dst_p.relative_to(p_dir).as_posix(), "category": cat,
                            "territory_slug": t_slug, "sku_id": sku_id, "route_id": route_id,
                            "pack_id": pack_id, "theme_slug": theme, "ext": ".parquet",
                        })
            rollup_specs = (
                (r_root / "geoparquet" / "rollup_geo_res9" / f"territory={t_slug}" / "rollup_geo_res9.geoparquet", "rollup_geo_res9", ".geoparquet"),
                (r_root / "gpkg" / f"territory={t_slug}" / "rollup_res9.gpkg", "rollup_res9_gpkg", ".gpkg"),
                (r_root / "csv_gz" / f"territory={t_slug}" / "rollup_res9.csv.gz", "rollup_res9_csv_gz", ".csv.gz"),
            )
            for src_r, r_pack_id, r_ext in rollup_specs:
                if not src_r.is_file():
                    continue
                dst_p = self._link_or_copy_zero_copy(src_r, dst_dir / f"{pfx}_06_neighborhood_res9{r_ext}")
                deliverables.append({
                    "path": dst_p, "rel_path": dst_p.relative_to(p_dir).as_posix(), "category": cat,
                    "territory_slug": t_slug, "sku_id": sku_id, "route_id": route_id,
                    "pack_id": r_pack_id, "theme_slug": "06_neighborhood_res9", "ext": r_ext,
                })

        if not deliverables:
            raise FileNotFoundError(
                f"[REG-EXP-03] No Datarade flat catalog deliverables were materialized from '{c_root.as_posix()}' / '{r_root.as_posix()}'."
            )
        return {"deliverables": deliverables, "files": [d["path"] for d in deliverables]}

    def write_datarade_s3_upload_manifest(
        self: Any,
        portal_dir: Path,
        deliverables: Sequence[Mapping[str, Any]],
        companions: Sequence[Mapping[str, Any]],
        catalog_version: str,
        release_mode: str,
        s3_bucket_uri: str,
        s3_region: str,
        file_hash_cache: Optional[Dict[Tuple[int, int], Dict[str, Any]]] = None,
    ) -> Path:
        """4. Atomically writes datarade/manifests/s3_upload_manifest.json segregating client S3 deliverables from QA .txt companions."""
        p_dir = Path(portal_dir)
        manifests_dir = p_dir / "manifests"
        manifests_dir.mkdir(parents=True, exist_ok=True)
        cache: Dict[Tuple[int, int], Dict[str, Any]] = file_hash_cache if file_hash_cache is not None else {}
        comp_by_target: Dict[str, str] = {str(c["target_deliverable_path"]): str(c["rel_path"]) for c in companions}
        s3_base = f"{s3_bucket_uri.rstrip('/')}/release_{catalog_version}/datarade"
        entries: List[Dict[str, Any]] = []
        deliv_bytes, comp_bytes = 0, 0

        for item, is_deliv in [*[(d, True) for d in deliverables], *[(c, False) for c in companions]]:
            fpath = Path(item["path"])
            rel_p = str(item["rel_path"])
            st = fpath.stat()
            ik = (int(st.st_dev), int(st.st_ino))
            if ik not in cache:
                h = hashlib.sha256()
                with fpath.open("rb") as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        h.update(chunk)
                cached: Dict[str, Any] = {"size_bytes": int(st.st_size), "sha256": h.hexdigest()}
                if fpath.suffix in (".parquet", ".geoparquet"):
                    cached["num_rows"] = int(pq.read_metadata(fpath.as_posix()).num_rows)
                cache[ik] = cached
            meta = cache[ik]
            if is_deliv:
                deliv_bytes += int(meta["size_bytes"])
                entry: Dict[str, Any] = {
                    "path": rel_p, "artifact_role": "deliverable", "upload_to_client_s3": True,
                    "s3_uri": f"{s3_base}/{rel_p}", "size_bytes": int(meta["size_bytes"]), "sha256": str(meta["sha256"]),
                    "companion_txt_path": comp_by_target[rel_p] if rel_p in comp_by_target else None,
                    "category": str(item["category"]), "territory_slug": str(item["territory_slug"]),
                    "sku_id": str(item["sku_id"]), "route_id": str(item["route_id"]),
                }
                if "num_rows" in meta:
                    entry["num_rows"] = int(meta["num_rows"])
                entries.append(entry)
            else:
                comp_bytes += int(meta["size_bytes"])
                entries.append({
                    "path": rel_p, "artifact_role": "qa_companion_txt", "upload_to_client_s3": False,
                    "s3_uri": None, "size_bytes": int(meta["size_bytes"]), "sha256": str(meta["sha256"]),
                    "category": str(item["category"]), "territory_slug": str(item["territory_slug"]),
                    "sku_id": str(item["sku_id"]), "route_id": str(item["route_id"]),
                    "target_deliverable_path": str(item["target_deliverable_path"]),
                })

        entries.sort(key=lambda e: str(e["path"]))
        payload = {
            "schema_version": "1.0.0", "portal": "datarade", "catalog_version": catalog_version,
            "release_mode": release_mode, "s3_bucket_uri": s3_bucket_uri, "s3_region": s3_region,
            "deliverables_count": len(deliverables), "qa_companions_count": len(companions),
            "deliverables_size_bytes": deliv_bytes, "qa_companions_size_bytes": comp_bytes,
            "files_count": len(entries), "files": entries,
        }
        out_path = manifests_dir / "s3_upload_manifest.json"
        tmp_path = out_path.with_suffix(f".tmp.{os.getpid()}.json")
        tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp_path, out_path)
        return out_path
