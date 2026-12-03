# tests/tool/overture_fetch/test_TOOL_DEVEX_10_overture_remote_schema_check.py

import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tests.base_test import BaseGeoETLTest
from tools.discover_sources import DiscoverSourcesTool
from tools.mixins.prepare_infra_sources.mixin_infra_sources_osm import InfraSourcesOsmMixin


class TestToolDevex10OvertureRemoteSchemaCheck(BaseGeoETLTest):
    """[TOOL-DEVEX-10] [REG-DL-03] [GLOBAL-ARC-32] Hermetic test for remote Overture STAC + Arrow O(1) pre-flight."""

    def test_TOOL_DEVEX_10_overture_remote_schema_check(self) -> None:
        """[TOOL-DEVEX-10] [REG-DL-03] [GLOBAL-ARC-32] Validate COMPATIBLE, WARN, BREAKING, --discover & CLI exit codes."""
        repo_root = Path(".").resolve()
        ov_root = self.tmp_path / "overture"
        base_rel = "2026-10-21.0"
        cand_rel = "2026-11-18.0"
        ds_dir = ov_root / base_rel / "brussels"
        ds_dir.mkdir(parents=True, exist_ok=True)
        (ov_root / "manifests").mkdir(parents=True, exist_ok=True)
        (ov_root / "manifests" / "overture_manifest.json").write_text(
            json.dumps({"schema_version": "overture_v2", "active_release": base_rel}), encoding="utf-8",
        )

        names_t = pa.struct([pa.field("primary", pa.string()), pa.field("common", pa.map_(pa.string(), pa.string()))])
        names_no_common_t = pa.struct([pa.field("primary", pa.string())])
        src_t = pa.list_(pa.struct([pa.field("dataset", pa.string()), pa.field("confidence", pa.float64())]))
        addr_lvl_t = pa.list_(pa.struct([pa.field("value", pa.string())]))
        place_addr_t = pa.list_(pa.struct([pa.field("freeform", pa.string()), pa.field("locality", pa.string()), pa.field("postcode", pa.string()), pa.field("region", pa.string())]))
        brand_t = pa.struct([pa.field("wikidata", pa.string()), pa.field("names", pa.struct([pa.field("primary", pa.string())]))])
        tax_ok_t = pa.struct([pa.field("primary", pa.string()), pa.field("hierarchy", pa.list_(pa.string()))])
        tax_bad_t = pa.struct([pa.field("main", pa.string()), pa.field("hierarchy", pa.list_(pa.string()))])
        passive_t = pa.schema([pa.field("id", pa.string()), pa.field("geometry", pa.binary())])

        base_schemas: Dict[str, pa.Schema] = {
            "addresses_address": pa.schema([pa.field("id", pa.string()), pa.field("geometry", pa.binary()), pa.field("version", pa.int32()), pa.field("street", pa.string()), pa.field("number", pa.string()), pa.field("unit", pa.string()), pa.field("postcode", pa.string()), pa.field("country", pa.string()), pa.field("address_levels", addr_lvl_t), pa.field("sources", src_t)]),
            "base_land_use": pa.schema([pa.field("id", pa.string()), pa.field("geometry", pa.binary()), pa.field("version", pa.int32()), pa.field("names", names_t), pa.field("subtype", pa.string()), pa.field("class", pa.string()), pa.field("sources", src_t)]),
            "base_water": pa.schema([pa.field("id", pa.string()), pa.field("geometry", pa.binary()), pa.field("version", pa.int32()), pa.field("names", names_t), pa.field("class", pa.string()), pa.field("subtype", pa.string()), pa.field("is_intermittent", pa.bool_()), pa.field("is_salt", pa.bool_()), pa.field("sources", src_t)]),
            "buildings_building": pa.schema([pa.field("id", pa.string()), pa.field("geometry", pa.binary()), pa.field("version", pa.int32()), pa.field("names", names_t), pa.field("class", pa.string()), pa.field("subtype", pa.string()), pa.field("is_underground", pa.bool_()), pa.field("has_parts", pa.bool_()), pa.field("height", pa.float64()), pa.field("num_floors", pa.int32()), pa.field("sources", src_t)]),
            "places_place": pa.schema([pa.field("id", pa.string()), pa.field("geometry", pa.binary()), pa.field("version", pa.int32()), pa.field("names", names_t), pa.field("brand", brand_t), pa.field("taxonomy", tax_ok_t), pa.field("basic_category", pa.string()), pa.field("operating_status", pa.string()), pa.field("addresses", place_addr_t), pa.field("websites", pa.list_(pa.string())), pa.field("emails", pa.list_(pa.string())), pa.field("socials", pa.list_(pa.string())), pa.field("phones", pa.list_(pa.string())), pa.field("confidence", pa.float64())]),
            "transportation_segment": pa.schema([pa.field("id", pa.string()), pa.field("geometry", pa.binary()), pa.field("version", pa.int32()), pa.field("names", names_t), pa.field("class", pa.string()), pa.field("subclass", pa.string()), pa.field("subclass_rules", pa.list_(pa.string())), pa.field("connectors", pa.list_(pa.string())), pa.field("road_surface", pa.list_(pa.string())), pa.field("access_restrictions", pa.list_(pa.string())), pa.field("speed_limits", pa.list_(pa.string())), pa.field("sources", src_t)]),
            "divisions_division": pa.schema([pa.field("id", pa.string()), pa.field("subtype", pa.string()), pa.field("class", pa.string()), pa.field("country", pa.string()), pa.field("region", pa.string()), pa.field("names", names_t), pa.field("hierarchies", pa.list_(pa.string())), pa.field("geometry", pa.binary())]),
            "divisions_division_area": pa.schema([pa.field("id", pa.string()), pa.field("subtype", pa.string()), pa.field("class", pa.string()), pa.field("country", pa.string()), pa.field("region", pa.string()), pa.field("names", names_t), pa.field("geometry", pa.binary()), pa.field("is_land", pa.bool_())]),
            "buildings_building_part": pa.schema([pa.field("id", pa.string()), pa.field("building_id", pa.string()), pa.field("height", pa.float64()), pa.field("num_floors", pa.int32()), pa.field("geometry", pa.binary())]),
            "base_bathymetry": passive_t,
            "base_infrastructure": passive_t,
            "base_land": passive_t,
            "base_land_cover": passive_t,
            "divisions_division_boundary": passive_t,
            "transportation_connector": passive_t,
        }
        for s_key, sc in list(base_schemas.items()):
            pq_p = ds_dir / f"raw_{s_key}_brussels.parquet"
            pq.write_table(pa.Table.from_batches([], schema=sc), pq_p)
            base_schemas[s_key] = pq.read_schema(pq_p)

        drops_root = self.tmp_path / "drops"
        cfg = dict(self.config)
        cfg["global.overture_base_dir"] = ov_root.as_posix()
        cfg["global.overture_manifest_path"] = (ov_root / "manifests" / "overture_manifest.json").as_posix()
        cfg["ingest_overture_transit.overture_release"] = "active"
        cfg["global.infra_raw_drops_dir"] = drops_root.as_posix()
        cfg["global.active_infra_drop"] = "2026-11-26"
        tool = DiscoverSourcesTool(root_dir=repo_root, config=cfg)
        catalog = tool.load_sources_catalog(cfg, root_dir=repo_root)

        stac_releases = lambda: ([base_rel, cand_rel], cand_rel)
        stac_files_ok = lambda th, tp, bb, rel: [f"s3://overturemaps-us-west-2/release/{rel}/theme={th}/type={tp}/part-0.parquet"]
        key_to_schema = lambda schemas: (lambda s3_k, _reg: schemas[f"{s3_k.split('theme=')[1].split('/')[0]}_{s3_k.split('type=')[1].split('/')[0]}"])

        # 1. COMPATIBLE (EXIT 0) across all 15 schemas (6 Stage 00 + 3 Stage 30/40 + 6 passive)
        rep_ok = tool.run_overture_preflight_schema_check(
            cfg, catalog, release_spec="latest", dataset="brussels", baseline="active",
            stac_releases_fn=stac_releases, stac_files_fn=stac_files_ok, remote_schema_fn=key_to_schema(base_schemas),
        )
        assert rep_ok["verdict"] == "COMPATIBLE" and rep_ok["exit_code"] == 0
        assert rep_ok["target_release"] == cand_rel and rep_ok["baseline_release"] == base_rel
        assert len(rep_ok["schemas"]) == 15 and rep_ok["critical_breaking_count"] == 0 and rep_ok["warn_count"] == 0

        # 2. WARN_SCHEMA_DRIFT (EXIT 0): added column + names.common absent (fallback valid) + passive schema drift
        warn_schemas = dict(base_schemas)
        warn_schemas["base_land_use"] = pa.schema([
            pa.field("id", pa.string()), pa.field("geometry", pa.binary()), pa.field("version", pa.int32()),
            pa.field("names", names_no_common_t), pa.field("subtype", pa.string()), pa.field("class", pa.string()),
            pa.field("sources", src_t), pa.field("new_optional_col", pa.string()),
        ])
        warn_schemas["base_land"] = pa.schema([pa.field("id", pa.string()), pa.field("geometry", pa.binary()), pa.field("extra_passive", pa.int32())])
        rep_warn = tool.run_overture_preflight_schema_check(
            cfg, catalog, release_spec=cand_rel, dataset="brussels", baseline="active",
            stac_releases_fn=stac_releases, stac_files_fn=stac_files_ok, remote_schema_fn=key_to_schema(warn_schemas),
        )
        assert rep_warn["verdict"] == "WARN_SCHEMA_DRIFT" and rep_warn["exit_code"] == 0 and rep_warn["critical_breaking_count"] == 0
        lu_rec = next(r for r in rep_warn["schemas"] if r["schema_key"] == "base_land_use")
        assert "new_optional_col" in lu_rec["added_columns"] and any(f["severity"] == "WARN" and "names.common" in f["detail"] for f in lu_rec["findings"])
        assert next(r for r in rep_warn["schemas"] if r["schema_key"] == "base_land")["status"] == "WARN"

        # 3. BREAKING_SCHEMA_CHANGE (EXIT 2): nested rename taxonomy.primary->main, removed building_id, critical STAC error
        brk_schemas = dict(base_schemas)
        brk_schemas["places_place"] = pa.schema([f if f.name != "taxonomy" else pa.field("taxonomy", tax_bad_t) for f in base_schemas["places_place"]])
        brk_schemas["buildings_building_part"] = pa.schema([f for f in base_schemas["buildings_building_part"] if f.name != "building_id"])
        stac_files_miss = lambda th, tp, bb, rel: None if (th == "addresses" and tp == "address") else stac_files_ok(th, tp, bb, rel)
        rep_brk = tool.run_overture_preflight_schema_check(
            cfg, catalog, release_spec=cand_rel, dataset="brussels", baseline="active",
            stac_releases_fn=stac_releases, stac_files_fn=stac_files_miss, remote_schema_fn=key_to_schema(brk_schemas),
        )
        assert rep_brk["verdict"] == "BREAKING_SCHEMA_CHANGE" and rep_brk["exit_code"] == 2 and rep_brk["critical_breaking_count"] == 3
        by_sk = {r["schema_key"]: r for r in rep_brk["schemas"]}
        assert by_sk["places_place"]["status"] == "BREAKING" and "taxonomy.primary" in by_sk["places_place"]["removed_columns"]
        assert by_sk["buildings_building_part"]["status"] == "BREAKING" and "building_id" in by_sk["buildings_building_part"]["removed_columns"]
        assert by_sk["addresses_address"]["status"] == "BREAKING"

        # 4. Integration with discover_sources(offline=False) + atomic overture_preflight_schema_report.json + validate_drop_naming()
        be_feat = {"type": "Feature", "properties": {"id": "belgium", "parent": "europe", "urls": {"pbf": "https://download.geofabrik.de/europe/belgium-latest.osm.pbf"}}, "geometry": {"type": "Polygon", "coordinates": [[[2.5, 49.5], [6.4, 49.5], [6.4, 51.5], [2.5, 51.5], [2.5, 49.5]]]}}
        fake_get = lambda url, _t: SimpleNamespace(status_code=200, json=(lambda: {"type": "FeatureCollection", "features": [be_feat]}) if "index-v1.json" in url else (lambda: {"resources": []}), text="")
        fake_head = lambda url, _t: SimpleNamespace(status_code=200, url=url, headers={"Content-Length": "100"})
        disc = tool.discover_sources(
            toi_override="benelux_fr_de", ref_drop="2026-11-26", target_drop="2026-12-02", offline=False,
            http_get=fake_get, http_head=fake_head,
            stac_releases_fn=stac_releases, stac_files_fn=stac_files_ok, remote_schema_fn=key_to_schema(base_schemas),
        )
        ov_rep_path = drops_root / "2026-12-02" / "overture" / "overture_preflight_schema_report.json"
        assert ov_rep_path.is_file() and json.loads(ov_rep_path.read_text(encoding="utf-8"))["verdict"] == "COMPATIBLE"
        assert disc["overture_preflight"]["verdict"] == "COMPATIBLE" and disc["overture_preflight"]["report_rel_path"] == "overture/overture_preflight_schema_report.json"
        (drops_root / "2026-12-02" / "osm").mkdir(parents=True, exist_ok=True)
        (drops_root / "2026-12-02" / "gtfs" / "be").mkdir(parents=True, exist_ok=True)
        (drops_root / "2026-12-02" / "osm" / "be_national__belgium-261202.osm.pbf").write_bytes(b"pbf")
        (drops_root / "2026-12-02" / "gtfs" / "be" / "be_gtfs__be-gtfs.zip").write_bytes(b"zip")
        validated = InfraSourcesOsmMixin.validate_drop_naming(drops_root / "2026-12-02")
        assert [k for k, _ in validated["osm"]] == ["be_national"] and [k for k, _ in validated["gtfs"]] == ["be_gtfs"]

        # 5. execute(overture_schema_check=True) EXIT 0 vs EXIT 2, --help without PYTHONPATH & make -n overture-schema-check
        with patch.object(DiscoverSourcesTool, "run_overture_preflight_schema_check", return_value=rep_ok):
            assert tool.execute(overture_schema_check=True, release="latest", dataset="brussels") == 0
        with patch.object(DiscoverSourcesTool, "run_overture_preflight_schema_check", return_value=rep_brk):
            assert tool.execute(overture_schema_check=True, release="latest", dataset="brussels") == 2
        no_pypath = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        cli_help = subprocess.run([sys.executable, "tools/discover_sources.py", "--help"], cwd=str(repo_root), env=no_pypath, capture_output=True, text=True)
        assert cli_help.returncode == 0 and "--overture-schema-check" in cli_help.stdout and "--baseline" in cli_help.stdout
        dry_mk = subprocess.run(["make", "-n", "overture-schema-check", "release=latest", "dataset=brussels"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "tools/discover_sources.py --overture-schema-check" in dry_mk and "--release" in dry_mk

        # 6. dataset='datalake' & 'regional_datalake' via global.overture_datalake_bbox + Fail-Fast unknown dataset
        expected_dl_bbox = [float(v) for v in cfg["global.overture_datalake_bbox"]]
        for dl_ds in ("datalake", "regional_datalake"):
            seen_bboxes: List[Any] = []
            stac_files_cap = lambda th, tp, bb, rel, _acc=seen_bboxes: (_acc.append([bb.xmin, bb.ymin, bb.xmax, bb.ymax]) or stac_files_ok(th, tp, bb, rel))
            rep_dl = tool.run_overture_preflight_schema_check(
                cfg, catalog, release_spec=cand_rel, dataset=dl_ds, baseline="active",
                stac_releases_fn=stac_releases, stac_files_fn=stac_files_cap, remote_schema_fn=key_to_schema(base_schemas),
            )
            assert rep_dl["verdict"] == "COMPATIBLE" and rep_dl["exit_code"] == 0 and rep_dl["dataset"] == dl_ds
            assert rep_dl["target_bbox"] == expected_dl_bbox and len(seen_bboxes) == 15 and all(b == expected_dl_bbox for b in seen_bboxes)
        with pytest.raises(KeyError, match=r"\[TOOL-DEVEX-10\].*global\.toi_unknown_dataset_xyz"):
            tool.run_overture_preflight_schema_check(
                cfg, catalog, release_spec=cand_rel, dataset="unknown_dataset_xyz", baseline="active",
                stac_releases_fn=stac_releases, stac_files_fn=stac_files_ok, remote_schema_fn=key_to_schema(base_schemas),
            )

        # 7. make overture-activate pre-flight coupling (dry-run, strict skip_schema_check boolean & hermetic EXIT 2 guard)
        dry_act = subprocess.run(["make", "-n", "overture-activate", "stages=0-20", f"release={cand_rel}", "dataset=datalake", "baseline=active"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        for tok in ("tools/discover_sources.py --overture-schema-check", f'--release \\"{cand_rel}\\"', '--dataset \\"datalake\\"', '--baseline \\"active\\"', "|| exit $?", "tools/toggle_aliases.py --dag overture"):
            assert tok in dry_act
        assert dry_act.index("--overture-schema-check") < dry_act.index("tools/toggle_aliases.py")
        dry_skip0 = subprocess.run(["make", "-n", "overture-activate", "stages=0-20", f"release={cand_rel}", "dataset=brussels", "skip_schema_check=0"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "tools/discover_sources.py --overture-schema-check" in dry_skip0
        dry_skip1 = subprocess.run(["make", "-n", "overture-activate", "stages=0-20", f"release={cand_rel}", "dataset=brussels", "skip_schema_check=1"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "tools/discover_sources.py --overture-schema-check" not in dry_skip1 and "tools/toggle_aliases.py --dag overture" in dry_skip1
        calls_log = self.tmp_path / "exec_sh_calls.log"
        fake_sh = self.tmp_path / "fake_exec_sh.sh"
        fake_sh.write_text(f'#!/usr/bin/env bash\nprintf "%s\\n" "$1" >> "{calls_log.as_posix()}"\ncase "$1" in *--overture-schema-check*) exit 2 ;; esac\nexit 0\n', encoding="utf-8")
        fake_sh.chmod(0o755)
        res_brk = subprocess.run(["make", "overture-activate", "stages=0-20", f"release={cand_rel}", "dataset=datalake", f"EXEC_SH={fake_sh.as_posix()}"], cwd=str(repo_root), capture_output=True, text=True)
        brk_calls = [ln for ln in calls_log.read_text(encoding="utf-8").splitlines() if ln.strip()]
        assert res_brk.returncode == 2 and len(brk_calls) == 1 and "--overture-schema-check" in brk_calls[0] and "toggle_aliases.py" not in calls_log.read_text(encoding="utf-8")
        calls_log.write_text("", encoding="utf-8")
        res_skip = subprocess.run(["make", "overture-activate", "stages=0-20", f"release={cand_rel}", "dataset=datalake", "skip_schema_check=1", f"EXEC_SH={fake_sh.as_posix()}"], cwd=str(repo_root), capture_output=True, text=True)
        skip_calls = [ln for ln in calls_log.read_text(encoding="utf-8").splitlines() if ln.strip()]
        assert res_skip.returncode == 0 and len(skip_calls) == 1 and "tools/toggle_aliases.py --dag overture" in skip_calls[0] and "--overture-schema-check" not in calls_log.read_text(encoding="utf-8")
