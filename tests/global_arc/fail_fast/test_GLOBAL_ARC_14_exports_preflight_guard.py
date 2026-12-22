# tests/global_arc/fail_fast/test_GLOBAL_ARC_14_exports_preflight_guard.py

import ast
import json
import os
from pathlib import Path
import re
import subprocess
from typing import Any, Dict, Tuple
from unittest.mock import patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from core.audit.utils_contract_validator import is_flat_1nf_contract
from core.parquet_contracts import ParquetContractValidator
from core.utils.config.exports_catalog_loader import FORBIDDEN_INTERNAL_COL_PATTERNS, VALID_COMMERCIAL_DTYPES
from core.utils.utils_dag_routing import (
    get_stage_run_dir,
    load_parent_iso_lineage_and_overture,
    resolve_exports_source_tables,
    resolve_parent_iso_run_dir,
    verify_exports_preflight,
)
from core.utils.utils_time_capsule import build_lineage_manifest
import main as main_mod
from tests.base_test import BaseGeoETLTest

_ISO_SPECS: Tuple[Tuple[str, str, str], ...] = (
    ("super_magnet_index", "build_daas_index_res12", "super_magnet_index.parquet"),
    ("magnet_pyramid_scores_res12", "build_pyramid_poles_nms", "magnet_pyramid_scores_res12.parquet"),
    ("elected_nms_poles_res11", "build_pyramid_poles_nms", "elected_nms_poles_res11.parquet"),
    ("targets_0d_point_res11", "prep_targets_0d_point", "targets_0d_point_res11.parquet"),
    ("res12_tt_matrix", "compute_tt_matrix_res12", "res12_tt_matrix.parquet"),
    ("wide_feature_bool_res12", "build_wide_feature_table_res12", "wide_feature_bool_res12.parquet"),
    ("wide_feature_count_res12", "build_wide_feature_table_res12", "wide_feature_count_res12.parquet"),
)
_OV_SPECS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("ov_division_lookup", ("derived", "morphology", "ov_division_lookup.parquet")),
    ("division_h3_res9_bridge", ("derived", "divisions", "division_h3_res9_bridge.parquet")),
    ("ov_origin_res12_to_res11_map", ("derived", "routing", "ov_origin_res12_to_res11_map.parquet")),
    ("ov_targets_1d_line_res11", ("derived", "routing", "ov_targets_1d_line_res11.parquet")),
    ("ov_targets_2d_single_street", ("derived", "routing", "ov_targets_2d_single_street.parquet")),
    ("ov_targets_2d_multi_street", ("derived", "routing", "ov_targets_2d_multi_street.parquet")),
)
_EXP_CONTRACT_IDS: Tuple[str, ...] = (
    "pack_spine_res12", "pack_local_res12", "pack_magnets_res12_bool", "pack_magnets_res12_pro",
    "pack_magnets_res12_ent", "pack_poles_hierarchy_res12", "poles_hierarchy_ref",
    "pack_gtfs_tt_res12_bool", "pack_gtfs_tt_res12_mob", "pack_gtfs_tt_res12_full",
    "rollup_res9", "rollup_res8", "rollup_geo_res9", "rollup_geo_res8",
)


class TestGlobalArc14ExportsPreflightGuard(BaseGeoETLTest):
    """[GLOBAL-ARC-14] [GLOBAL-ARC-4] [GLOBAL-ARC-36] [GLOBAL-ARC-52] [REG-EXP-01] ISO->EXPORTS preflight, lineage & commercial contracts."""

    def test_GLOBAL_ARC_14_exports_preflight_guard(self) -> None:
        data_root = self.tmp_path / "data"
        runs_base, ov_base = data_root / "runs", data_root / "in" / "overture"
        rel, ds = "2026-11-18.0", "benelux_border_corridor"
        iso_id = f"ISO_20261212T125842_{rel}_{ds}_benelux_fr_de"
        iso_dir, ov_ds_dir = runs_base / "iso" / iso_id, ov_base / rel / ds
        tbl_ok = pa.table({"id": [1, 2]})

        cfg: Dict[str, Any] = dict(self.config)
        cfg.update({
            "global.output_base_dir": runs_base.as_posix(),
            "global.overture_base_dir": ov_base.as_posix(),
            "global.overture_manifest_path": (ov_base / "manifests" / "overture_manifest.json").as_posix(),
            "global.overture_release": rel,
            "global.overture_source_dataset": ds,
            "global.active_toi": "benelux_fr_de",
            "exp_build_canonical_packs.parent_iso_run": iso_id,
            "exp_build_canonical_packs.catalog_version": "v1.0",
        })
        for _, stg, fn in _ISO_SPECS:
            p = get_stage_run_dir(cfg, iso_dir, stg, dag_name="iso") / fn
            p.parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(tbl_ok, p, compression="ZSTD")
        for _, rel_parts in _OV_SPECS:
            p = ov_ds_dir.joinpath(*rel_parts)
            p.parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(tbl_ok, p, compression="ZSTD")
        lin_doc = {
            "schema_version": "lineage_v1", "dag_name": "iso", "run_id": iso_id,
            "active_toi": "benelux_fr_de", "overture_release": rel, "overture_dataset": ds,
            "res6_scope": ["861fa4407ffffff", "861fa4417ffffff"],
        }
        (iso_dir / "lineage_manifest.json").write_text(json.dumps(lin_doc), encoding="utf-8")

        # 1. Parent resolution (run_id, pin:{release|latest}/iso, pin:latest) & Fail-Fast rejections
        pins_v103 = data_root / "pins" / "v1.03"
        pins_beta = data_root / "pins" / "v1.04_beta001"
        pins_v103.mkdir(parents=True, exist_ok=True)
        pins_beta.mkdir(parents=True, exist_ok=True)
        os.symlink(f"../../runs/iso/{iso_id}", pins_v103 / "iso")
        os.symlink("v1.03", data_root / "pins" / "latest")
        os.symlink("../../runs/iso/ISO_BROKEN_TARGET", pins_beta / "iso")
        assert resolve_parent_iso_run_dir(cfg).resolve() == iso_dir.resolve()
        assert resolve_parent_iso_run_dir(cfg, parent_ref_override="pin:latest/iso").resolve() == iso_dir.resolve()
        assert resolve_parent_iso_run_dir(cfg, parent_ref_override="pin:v1.03/iso").resolve() == iso_dir.resolve()
        assert resolve_parent_iso_run_dir(cfg, parent_ref_override="pin:latest").resolve() == iso_dir.resolve()
        cfg_no_ref = {k: v for k, v in cfg.items() if k not in ("exp_build_canonical_packs.parent_iso_run", "global.parent_iso_run")}
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-EXP-01\]"):
            resolve_parent_iso_run_dir(cfg_no_ref)
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-EXP-01\]"):
            resolve_parent_iso_run_dir(cfg, parent_ref_override="pin:v1.04_beta001/iso")
        for legacy_ref in ("pin:prod_v1", "pin:iso/prod_v1"):
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-EXP-01\]"):
                resolve_parent_iso_run_dir(cfg, parent_ref_override=legacy_ref)
        infra_dir = runs_base / "infra" / "INFRA_20261212T100000_fake"
        infra_dir.mkdir(parents=True, exist_ok=True)
        (infra_dir / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "dag_name": "infra"}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-EXP-01\]"):
            resolve_parent_iso_run_dir(cfg, parent_ref_override=infra_dir.as_posix())

        # 2. Lineage + Overture + 13 source tables O(1) validation & Fail-Fast rejections
        ctx = load_parent_iso_lineage_and_overture(iso_dir, cfg)
        assert ctx["parent_iso_run_id"] == iso_id and ctx["res6_scope_count"] == 2
        src_tables = resolve_exports_source_tables(iso_dir, ctx["overture_dataset_dir"], cfg)
        assert len(src_tables) == 13
        spine_pq = src_tables["super_magnet_index"]
        saved_spine = spine_pq.read_bytes()
        spine_pq.unlink()
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-EXP-01\]"):
            resolve_exports_source_tables(iso_dir, ov_ds_dir, cfg)
        for bad_bytes in (b"", b"not_a_parquet"):
            spine_pq.write_bytes(bad_bytes)
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-EXP-01\]"):
                resolve_exports_source_tables(iso_dir, ov_ds_dir, cfg)
        pq.write_table(pa.table({"id": pa.array([], type=pa.int64())}), spine_pq, compression="ZSTD")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-EXP-01\]"):
            resolve_exports_source_tables(iso_dir, ov_ds_dir, cfg)
        spine_pq.write_bytes(saved_spine)
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-EXP-01\]"):
            load_parent_iso_lineage_and_overture(self.tmp_path / "missing_iso", cfg)
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-EXP-01\]"):
            load_parent_iso_lineage_and_overture(iso_dir, dict(cfg, **{"global.overture_base_dir": (self.tmp_path / "missing_ov").as_posix()}))

        # 3. Baseline commercial guard (benelux_fr_de vs TEST_ONLY) & bypass on empty active_stages
        bypass = verify_exports_preflight(cfg, [])
        assert bypass["checked"] is False and bypass["tables_checked"] == 0 and bypass["commercial_promotion_allowed"] is False
        ok_comm = verify_exports_preflight(cfg, ["exp_build_canonical_packs"])
        assert ok_comm["checked"] is True and ok_comm["commercial_promotion_allowed"] is True and ok_comm["tables_checked"] == 13
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-EXP-01\]"):
            verify_exports_preflight(dict(cfg, **{"exp_build_canonical_packs.release_mode": "BOGUS"}), ["exp_build_canonical_packs"])
        for reduced_toi in ("uccle_churchill", "brussels"):
            (iso_dir / "lineage_manifest.json").write_text(json.dumps(dict(lin_doc, active_toi=reduced_toi)), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-EXP-01\].*TEST_ONLY"):
                verify_exports_preflight(cfg, ["exp_build_canonical_packs"])
        ok_test = verify_exports_preflight(dict(cfg, **{"exp_build_canonical_packs.release_mode": "TEST_ONLY"}), ["exp_build_canonical_packs"])
        assert ok_test["checked"] is True and ok_test["release_mode"] == "TEST_ONLY" and ok_test["commercial_promotion_allowed"] is False
        # Capsule-first overture_run_id resolution (data/runs/overture/OVERTURE_*/derived/) & Fail-Fast missing capsule
        ov_cap_id = f"OVERTURE_20261222T120000_{rel}_{ds}"
        ov_cap_der = runs_base / "overture" / ov_cap_id / "derived"
        for _, rel_parts in _OV_SPECS:
            cap_pq = ov_cap_der.joinpath(*rel_parts[1:])
            cap_pq.parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(tbl_ok, cap_pq, compression="ZSTD")
        (iso_dir / "lineage_manifest.json").write_text(json.dumps(dict(lin_doc, overture_run_id=ov_cap_id)), encoding="utf-8")
        cap_ctx = load_parent_iso_lineage_and_overture(iso_dir, cfg)
        assert cap_ctx["overture_run_id"] == ov_cap_id and cap_ctx["overture_derived_root"] == ov_cap_der
        cap_pf = verify_exports_preflight(cfg, ["exp_build_canonical_packs"])
        assert cap_pf["overture_run_id"] == ov_cap_id and cap_pf["overture_derived_root"] == ov_cap_der
        assert cap_pf["source_tables"]["ov_division_lookup"] == ov_cap_der / "morphology" / "ov_division_lookup.parquet"
        (iso_dir / "lineage_manifest.json").write_text(json.dumps(dict(lin_doc, overture_run_id="OVERTURE_MISSING_CAP")), encoding="utf-8")
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            load_parent_iso_lineage_and_overture(iso_dir, cfg)
        (iso_dir / "lineage_manifest.json").write_text(json.dumps(lin_doc), encoding="utf-8")

        # 4. Declarative wiring in main.py (exports invokes guard before execute_dag_stages; iso does not)
        cfg_main = dict(cfg, **{"global.active_toi": "test_toi", "exports_dag.execution_order": [{"idx": 10, "id": "exp_build_canonical_packs"}], "exp_build_canonical_packs.enabled": True, "exp_build_canonical_packs.depends_on": []})
        try:
            with patch("main.freeze_run_artifacts"), patch("main.verify_exports_preflight", side_effect=ValueError("[GLOBAL-ARC-14] [REG-EXP-01] blocked")) as m_exp_pf, patch("main.verify_lineage_pinning"), patch("main.execute_dag_stages") as m_exec:
                with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-EXP-01\]"):
                    main_mod.main(dag_name="exports", config=cfg_main)
                assert m_exp_pf.call_count == 1 and m_exec.call_count == 0
            with patch("main.freeze_run_artifacts"), patch("main.infra_read_lock"), patch("main.overture_read_lock"), patch("main.verify_infra_preflight"), patch("main.verify_overture_preflight"), patch("main.verify_exports_preflight") as m_iso_pf, patch("main.verify_lineage_pinning"), patch("main.execute_dag_stages"):
                main_mod.main(dag_name="iso", config=cfg_main)
                assert m_iso_pf.call_count == 0
        finally:
            self.reset_telemetry_singletons()

        # 5. Conditional +5 keys in capsule_lineage.py (28 on iso/infra/overture vs 33 on exports) & AST 4/4 def check
        exp_5_keys = {"parent_iso_run_id", "catalog_version", "commercial_catalog_sha256", "territories_cfg_sha256", "sandbox_image_digest"}
        for d_name, r_nm in (("iso", "ISO_LIN"), ("infra", "INFRA_LIN"), ("overture", "OVERTURE_LIN")):
            m = build_lineage_manifest(self.tmp_path / r_nm, cfg, dag_name=d_name)
            assert len(m) == 28 and exp_5_keys.isdisjoint(m.keys())
        cfg_exp_lin = dict(cfg, **{"exp_build_canonical_packs.parent_iso_run": "pin:latest/iso", "exp_validate_sandbox_and_publish.sandbox_image_digest": "sha256:abc123"})
        m_exp = build_lineage_manifest(self.tmp_path / "EXP_LIN", cfg_exp_lin, dag_name="exports")
        assert len(m_exp) == 33 and exp_5_keys.issubset(m_exp.keys())
        assert m_exp["parent_iso_run_id"] == iso_id and m_exp["catalog_version"] == "v1.0" and m_exp["sandbox_image_digest"] == "sha256:abc123"
        assert re.fullmatch(r"[0-9a-f]{64}", m_exp["territories_cfg_sha256"]) and re.fullmatch(r"[0-9a-f]{64}", m_exp["commercial_catalog_sha256"])
        for mod_p in (Path("core/utils/time_capsule/capsule_lineage.py"), Path("core/utils/dag/exports_preflight_guard.py")):
            tree = ast.parse(mod_p.read_text(encoding="utf-8"))
            assert len([n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]) == 4
            assert len([n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]) == 4

        # 6. Commercial Parquet contracts (14 IDs, strict types, 0 banned CRS/cols, DuckDB validation & negative guards)
        c_raw_txt = Path("config/contracts/contract_exp_commercial_packs.yaml").read_text(encoding="utf-8")
        assert not re.search(r"\bEPSG" + r":(?:4326|3812)\b", c_raw_txt, re.IGNORECASE)
        c_yaml = {c["contract_id"]: c for c in yaml.safe_load(c_raw_txt)["contracts"]}
        assert tuple(c_yaml.keys()) == _EXP_CONTRACT_IDS
        val = ParquetContractValidator()
        for cid in _EXP_CONTRACT_IDS:
            assert cid in ParquetContractValidator._V3_CONTRACT_IDS
            cols = val.get_contract(cid)
            assert is_flat_1nf_contract(cols)
            for col_n, col_t in cols.items():
                if cid in ("rollup_geo_res9", "rollup_geo_res8") and col_n == "geometry":
                    assert col_t == "GEOMETRY('OGC:CRS84')" and c_yaml[cid]["metadata"]["geoparquet_version"] == "1.1.0"
                else:
                    assert col_t in VALID_COMMERCIAL_DTYPES and not any(p.search(col_n) for p in FORBIDDEN_INTERNAL_COL_PATTERNS)
        c_spine, c_poles, c_r9, c_g9 = val.get_contract("pack_spine_res12"), val.get_contract("poles_hierarchy_ref"), val.get_contract("rollup_res9"), val.get_contract("rollup_geo_res9")
        poly_sql = "ST_GeomFromText('POLYGON((4.3 50.8, 4.4 50.8, 4.4 50.9, 4.3 50.9, 4.3 50.8))')::GEOMETRY('OGC:CRS84')"
        p_sp = self.given_parquet("exp_sp", c_spine, [{"h3_res12": 10}, {"h3_res12": 20}], filename="exp_sp.parquet")
        p_po = self.given_parquet("exp_po", c_poles, [{"pole_id": "'p1'"}, {"pole_id": "'p2'"}], filename="exp_po.parquet")
        p_r9 = self.given_parquet("exp_r9", c_r9, [{"h3_res9": 100}, {"h3_res9": 200}], filename="exp_r9.parquet")
        p_g9 = self.given_parquet("exp_g9", c_g9, [{"h3_res9": 100, "geometry": poly_sql}, {"h3_res9": 200, "geometry": poly_sql}], filename="exp_g9.geoparquet")
        for pp, cc in ((p_sp, c_spine), (p_po, c_poles), (p_r9, c_r9), (p_g9, c_g9)):
            assert ParquetContractValidator.validate_file(self.db, pp, cc, require_misc=False) is True
        p_wkb = self.given_parquet("exp_wkb", {**c_spine, "geometry": "GEOMETRY('OGC:CRS84')"}, [{"h3_res12": 10, "geometry": poly_sql}], filename="exp_wkb.parquet")
        with pytest.raises(TypeError, match=r"\[GLOBAL-ARC-36\]"):
            ParquetContractValidator.validate_file(self.db, p_wkb, c_spine, require_misc=False)
        p_arr = self.given_parquet("exp_arr", {**c_spine, "bad_arr": "VARCHAR[]"}, [{"h3_res12": 10, "bad_arr": "['x']"}], filename="exp_arr.parquet")
        with pytest.raises(TypeError, match=r"\[GLOBAL-ARC-45\]"):
            ParquetContractValidator.validate_file(self.db, p_arr, c_spine, require_misc=False)
        p_uns = self.given_parquet("exp_uns", c_spine, [{"h3_res12": 20}, {"h3_res12": 10}], filename="exp_uns.parquet")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\]"):
            ParquetContractValidator.validate_file(self.db, p_uns, c_spine, require_misc=False)

        # 7. Prod INI default pin:latest/iso & make exp-activate/exp-docs default/override symmetry
        repo_root = Path(__file__).resolve().parents[3]
        assert self.get_prod_config()["exp_build_canonical_packs.parent_iso_run"] == "pin:latest/iso"
        exp_ini_txt = (repo_root / "config/ini/exp_build_canonical_packs.ini").read_text(encoding="utf-8")
        exp_mk_txt = (repo_root / "makefiles/04_dag_exports.mk").read_text(encoding="utf-8")
        assert "parent_iso_run = pin:latest/iso" in exp_ini_txt
        assert "pin:baseline_benelux_fr_de" not in exp_ini_txt and "pin:baseline_benelux_fr_de" not in exp_mk_txt
        assert "ISO_20261212T125842" not in exp_ini_txt and "ISO_20261212T125842" not in exp_mk_txt
        mk_def = subprocess.run(["make", "-n", "exp-activate", "stages=10-40"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        mk_docs = subprocess.run(["make", "-n", "exp-docs"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        mk_ovr = subprocess.run(["make", "-n", "exp-activate", "stages=10-40", "parent_run=ISO_CUSTOM"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "--parent-run" in mk_def and "pin:latest/iso" in mk_def
        assert "--parent-run" in mk_docs and "pin:latest/iso" in mk_docs
        assert "--parent-run" in mk_ovr and "ISO_CUSTOM" in mk_ovr
