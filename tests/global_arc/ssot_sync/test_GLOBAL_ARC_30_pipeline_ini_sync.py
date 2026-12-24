# tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_pipeline_ini_sync.py

import csv
from pathlib import Path
import re
from typing import Dict, List, Set
import pytest
import yaml

from config.settings import load_config, resolve_ini_file_path
from core.utils.utils_dag_routing import get_all_dag_stage_ids, get_dag_spec, list_registered_dags, resolve_stage_ini_path
from tests.base_test import BaseGeoETLTest
from tests.global_arc.ssot_sync.mixin_ssot_sync import SsotSyncSuiteMixin
from tools.mixins.audit_workspace.mixin_stem_ast_auditor import StemAstAuditorMixin


class TestGlobalArc30PipelineIniSync(SsotSyncSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-30], [GLOBAL-ARC-35] & [GLOBAL-ARC-52] Bidirectional Pipeline YAML <-> INI, Multi-DAG Topology & CSV Synchronization."""

    def test_GLOBAL_ARC_30_pipeline_yaml_and_ini_sync(self) -> None:
        cfg = self.get_prod_config()
        pipeline_yaml_dir = self.latest_pipeline_dir()
        ini_dir = Path("config/ini")
        assert pipeline_yaml_dir.exists() and ini_dir.exists()

        all_dag_ids = sorted(get_all_dag_stage_ids(cfg))
        all_dag_set = set(all_dag_ids)
        missing_stage_files: List[str] = []
        topo_and_routing_errors: List[str] = []

        pq_producers: Dict[str, Set[str]] = {}
        contract_ids: Set[str] = set()
        for cf in sorted(Path("config/contracts").rglob("*.yaml")):
            c_data = yaml.safe_load(cf.read_text(encoding="utf-8")) or {}
            for c_blk in c_data.get("contracts", []):
                if "contract_id" in c_blk:
                    cid = str(c_blk["contract_id"])
                    if cid in contract_ids:
                        topo_and_routing_errors.append(f"{cf.name}: duplicate contract_id '{cid}'")
                    contract_ids.add(cid)
                ex = str(c_blk.get("executor", "")).removeprefix("exec_")
                fp = str(c_blk.get("file_pattern", "")).split("/")[-1]
                if fp and "*" not in fp and "{" not in fp:
                    pq_producers.setdefault(fp, set()).add(ex)
        for fp, prods in sorted(pq_producers.items()):
            if len(prods) != 1:
                topo_and_routing_errors.append(f"Parquet '{fp}' has non-unique producers: {sorted(prods)}")

        for d_name in list_registered_dags(cfg):
            dag_ids = [str(e["id"]) if isinstance(e, dict) else str(e) for e in get_dag_spec(cfg, d_name)["execution_order"]]
            dag_pos = {sid: idx for idx, sid in enumerate(dag_ids)}
            for dag_id in dag_ids:
                stage_ini = resolve_stage_ini_path(cfg, dag_id, ini_dir)
                if not stage_ini.exists():
                    missing_stage_files.append(stage_ini.name)
                if not (pipeline_yaml_dir / f"{dag_id}.yaml").exists():
                    missing_stage_files.append(f"{dag_id}.yaml")
                deps = [str(d) for d in cfg[f"{dag_id}.depends_on"]]
                for dep in deps:
                    if dep not in dag_pos or dag_pos[dep] >= dag_pos[dag_id]:
                        topo_and_routing_errors.append(f"Topological/cross-DAG violation in '{d_name}': {dag_id} -> {dep}")
                    if f"{dag_id}.load_{dep}_current_run" not in cfg:
                        topo_and_routing_errors.append(f"Missing load_{dep}_current_run for {dag_id}")
                for k in cfg.keys():
                    if k.startswith(f"{dag_id}.load_") and k.endswith("_current_run"):
                        dep_k = k[len(f"{dag_id}.load_") : -len("_current_run")]
                        if dep_k not in deps:
                            topo_and_routing_errors.append(f"Orphan routing switch: {k}")
                exec_txt = Path(f"executors/exec_{dag_id}.py").read_text(encoding="utf-8")
                consumed: Set[str] = {d for d in deps if f'"{d}"' in exec_txt or f"'{d}'" in exec_txt}
                for pq_name in re.findall(r"(?:find_upstream_file|_pq|_resolve_pq)\([^)\n]*[\"']([a-z0-9_]+\.parquet)[\"']", exec_txt):
                    prods = pq_producers.get(pq_name, set())
                    if prods:
                        if not (prods & set(deps)):
                            topo_and_routing_errors.append(f"{dag_id} reads '{pq_name}' from {prods} not in depends_on={deps}")
                        consumed.update(prods & set(deps))
                for dep in deps:
                    if dep not in consumed:
                        topo_and_routing_errors.append(f"{dag_id} declares unconsumed dependency '{dep}' in depends_on")

        for csv_f in sorted(Path("config/csv").glob("*.csv")):
            rows = [ln for ln in csv_f.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
            for row in csv.DictReader(rows):
                ep = (row.get("code_entrypoint") or "").strip()
                if ep and not Path(ep).exists():
                    topo_and_routing_errors.append(f"{csv_f.name}: missing code_entrypoint '{ep}'")
                cref = (row.get("contract_ref") or "").strip()
                if cref and cref.upper() != "NONE":
                    c_clean = cref.split(":")[0].strip()
                    if not Path(c_clean).exists() and not (Path("config/contracts") / c_clean).exists() and c_clean not in contract_ids and cref not in contract_ids:
                        topo_and_routing_errors.append(f"{csv_f.name}: invalid contract_ref '{cref}'")
                s_stg = (row.get("source_stage") or "").strip()
                if s_stg and s_stg not in all_dag_set:
                    topo_and_routing_errors.append(f"{csv_f.name}: unknown source_stage '{s_stg}'")

        missing_ini_keys: List[str] = []
        yaml_keys_by_stage: Dict[str, Set[str]] = {}
        for yf in sorted(pipeline_yaml_dir.glob("*.yaml")):
            data = yaml.safe_load(yf.read_text(encoding="utf-8")) or {}
            for step in data.get("steps", []):
                step_id = str(step.get("id", yf.stem))
                y_set = yaml_keys_by_stage.setdefault(step_id, set())
                for k_obj in step.get("ini_keys", []):
                    if not isinstance(k_obj, dict) or "key" not in k_obj:
                        continue
                    key_name = str(k_obj["key"]).strip()
                    y_set.add(key_name)
                    if "[" in key_name or "]" in key_name:
                        continue
                    if key_name not in cfg and not any(k.startswith(f"{key_name}.") for k in cfg.keys()):
                        missing_ini_keys.append(f"{yf.name} [{step_id}] -> '{key_name}'")

        for dag_id in all_dag_ids:
            y_keys = yaml_keys_by_stage.get(dag_id, set())
            if bool(cfg[f"{dag_id}.depends_on"]) and f"{dag_id}.load_[dep]_current_run" not in y_keys:
                missing_ini_keys.append(f"{dag_id}.ini -> '{dag_id}.load_[dep]_current_run' missing from {dag_id}.yaml ini_keys")
            for k in cfg.keys():
                if not k.startswith(f"{dag_id}.") or k == f"{dag_id}.executor" or (k.startswith(f"{dag_id}.load_") and k.endswith("_current_run")):
                    continue
                if k not in y_keys:
                    missing_ini_keys.append(f"{dag_id}.ini -> '{k}' missing from {dag_id}.yaml ini_keys")

        code_blob = "\n".join(
            re.sub(r"require_config_keys\s*\([^)]*\)", "", p.read_text(encoding="utf-8", errors="replace"), flags=re.DOTALL)
            for p in ([Path("main.py")] + [f for b in ("config", "core", "executors", "tools") for f in Path(b).rglob("*") if f.is_file() and f.suffix in (".py", ".sql")])
        )
        for dag_id in all_dag_ids:
            for k in cfg.keys():
                if not k.startswith(f"{dag_id}."): continue
                short_k = k.split(".", 1)[1]
                if short_k in ("enabled", "executor", "depends_on") or (short_k.startswith("load_") and short_k.endswith("_current_run")): continue
                if short_k not in code_blob: topo_and_routing_errors.append(f"Orphan INI key never read in code: '{k}'")

        pf_keys = yaml_keys_by_stage.get("pre_flight", set())
        for d_name in list_registered_dags(cfg):
            if (order_key := str(get_dag_spec(cfg, d_name)["order_key"])) not in pf_keys:
                missing_ini_keys.append(f"dags.{d_name} -> '{order_key}' missing from pre_flight.yaml")
        cur_sec, global_dags_ini = "", ini_dir / ("global_dags.ini" if (ini_dir / "global_dags.ini").is_file() else "00_global.ini")
        for ln in global_dags_ini.read_text(encoding="utf-8").splitlines():
            s = ln.strip()
            if s.startswith("[") and s.endswith("]"): cur_sec = s[1:-1].strip()
            elif "=" in s and not s.startswith((";", "#")):
                k0 = s.split("=", 1)[0].strip()
                fk = f"{cur_sec}.{k0}"
                pf_cand = f"dags.[name].{k0}" if cur_sec.startswith("dags.") else ("engine.profiles.[name]" if cur_sec == "engine.profiles" else fk)
                if pf_cand not in pf_keys: missing_ini_keys.append(f"{global_dags_ini.name} -> '{fk}' missing from pre_flight.yaml")
                if not cur_sec.startswith(("dags.", "engine.profiles")) and k0 not in code_blob: topo_and_routing_errors.append(f"Orphan {global_dags_ini.name} key never read in code: '{fk}'")
        for g_cands in (("global_routing_cube.ini", "01_global_routing_cube.ini"), ("global_crossborder_perimeters.ini", "02_crossborder_perimeters.ini")):
            global_ini_name = next((n for n in g_cands if (ini_dir / n).is_file()), g_cands[0])
            cube_keys = [f"global.{ln.split('=', 1)[0].strip()}" for ln in (ini_dir / global_ini_name).read_text(encoding="utf-8").splitlines() if "=" in ln and not ln.lstrip().startswith((";", "#", "["))]
            for gk in cube_keys:
                short_g = gk.split(".", 1)[1]
                if short_g.startswith("toi_"): topo_and_routing_errors.append(f"Static TOI BBOX key forbidden in {global_ini_name}: '{gk}' (SSOT is perimeters_toi_cfg.csv)"); continue
                if isinstance(cfg[gk], bool): continue
                if gk not in pf_keys: missing_ini_keys.append(f"{global_ini_name} -> '{gk}' missing from pre_flight.yaml")
                if short_g not in code_blob: topo_and_routing_errors.append(f"Orphan global INI key never read in code: '{gk}'")

        perim_rows = list(csv.DictReader([ln for ln in Path("config/csv/perimeters_toi_cfg.csv").read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]))
        assert len(perim_rows) >= 29
        perim_slugs, p_sec = {pr["toi_slug"].strip() for pr in perim_rows}, ""
        for ln in (ini_dir / "perimeters_toi.ini").read_text(encoding="utf-8").splitlines():
            s = ln.strip()
            if s.startswith("[") and s.endswith("]"): p_sec = s[1:-1].strip()
            elif "=" in s and not s.startswith((";", "#")):
                pk0 = s.split("=", 1)[0].strip()
                pf_p = "perimeters_toi.typologies.[toi_slug]" if p_sec == "perimeters_toi.typologies" else f"{p_sec}.{pk0}"
                if pf_p not in pf_keys: missing_ini_keys.append(f"perimeters_toi.ini -> '{p_sec}.{pk0}' missing from pre_flight.yaml")
                if p_sec == "perimeters_toi" and pk0 not in code_blob: topo_and_routing_errors.append(f"Orphan perimeters_toi.ini key never read in code: '{p_sec}.{pk0}'")
                if p_sec == "perimeters_toi.typologies" and pk0 not in perim_slugs: topo_and_routing_errors.append(f"Typology slug '{pk0}' missing from perimeters_toi_cfg.csv")
        for pr in perim_rows:
            t_key = f"global.toi_{pr['toi_slug'].strip()}"
            exp_box = [float(pr["min_lon"]), float(pr["min_lat"]), float(pr["max_lon"]), float(pr["max_lat"])]
            if t_key not in cfg or cfg[t_key] != exp_box:
                topo_and_routing_errors.append(f"Hydrated TOI BBOX mismatch for '{t_key}': got={cfg[t_key] if t_key in cfg else None}, expected={exp_box}")
        for k, v in cfg.items():
            if k.endswith("_cfg_csv") and isinstance(v, str):
                clean_v = v.strip().strip('"').strip("'")
                short_k, exp_k = k.split(".", 1)[1], f"{Path(clean_v).stem}_csv"
                if short_k != exp_k:
                    topo_and_routing_errors.append(f"INI CSV key naming drift: '{k}' points to '{v}' (expected short key '{exp_k}')")

        sql_kw = {"WHERE", "ON", "JOIN", "LEFT", "RIGHT", "INNER", "OUTER", "CROSS", "GROUP", "ORDER", "QUALIFY", "UNION"}
        for p in sorted(Path("core/sql").rglob("*.sql")):
            clean_sql = "\n".join(re.sub(r"--.*$", "", ln) for ln in p.read_text(encoding="utf-8", errors="replace").splitlines())
            aliases = {a for a in re.findall(r"\b(?:FROM|JOIN)\s+tmp_cfg_[a-zA-Z0-9_]+(?:\s+AS)?\s+([a-zA-Z_][a-zA-Z0-9_]*)\b", clean_sql, re.IGNORECASE) if a.upper() not in sql_kw}
            for al in sorted(aliases):
                if re.search(rf"\bTRY_CAST\s*\([^)]*\b{re.escape(al)}\.[a-zA-Z0-9_]+", clean_sql, re.IGNORECASE) or re.search(rf"\b(?:COALESCE|IFNULL)\s*\(\s*(?:TRIM\s*\(\s*)?\b{re.escape(al)}\.[a-zA-Z0-9_]+\s*\)?\s*,", clean_sql, re.IGNORECASE):
                    topo_and_routing_errors.append(f"Silent COALESCE/TRY_CAST on CSV alias '{al}' in {p.as_posix()}")

        pc_txt = Path("core/parquet_contracts.py").read_text(encoding="utf-8")
        for cid in sorted(contract_ids):
            if f'"{cid}"' not in pc_txt:
                topo_and_routing_errors.append(f"contract_id '{cid}' missing from core/parquet_contracts.py")

        if missing_stage_files or missing_ini_keys or topo_and_routing_errors:
            pytest.fail(f"[GLOBAL-ARC-30] Pipeline YAML <-> INI/DAG/CSV sync violation: files={missing_stage_files}, keys={missing_ini_keys}, graph={topo_and_routing_errors}")

        sim_ini = self.tmp_path / "sim_ini"
        sim_ini.mkdir()
        for fn, txt in (("global_dags.ini", "[probe]\nk1 = 'g'\nk2 = 'g'\nk3 = 'g'\n"), ("infra_dag.ini", "[probe]\nk1 = 'd'\nk2 = 'd'\n"), ("common_shared.ini", "[probe]\nk2 = 'c'\nk3 = 'c'\n"), ("iso_build_daas_index_res12.ini", "[probe]\nk3 = 's'\n"), ("infra_prep_gtfs.ini", "[infra_prep_gtfs]\nenabled = True\n"), ("legacy_stage.ini", "[legacy_stage]\nenabled = True\n")):
            (sim_ini / fn).write_text(txt, encoding="utf-8")
        sim_cfg = load_config(ini_dir_name=sim_ini.as_posix(), apply_override=False)
        assert (sim_cfg["probe.k1"], sim_cfg["probe.k2"], sim_cfg["probe.k3"]) == ("d", "c", "s")
        assert resolve_stage_ini_path(cfg, "build_daas_index_res12", sim_ini).name == "iso_build_daas_index_res12.ini"
        assert resolve_stage_ini_path(cfg, "infra_prep_gtfs", sim_ini).name == "infra_prep_gtfs.ini"
        assert resolve_ini_file_path(sim_ini, "shared", dag_name="iso").name == "common_shared.ini"
        assert resolve_ini_file_path(sim_ini, "legacy_stage", dag_name="iso").name == "legacy_stage.ini"
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-25\]"):
            resolve_ini_file_path(sim_ini, "  ")

        sim_7l = self.tmp_path / "sim_7layers"
        for sub in ("config/ini", "docs/ssot/yaml/pipeline", "docs/ssot/yaml/specs/global_arc"):
            (sim_7l / sub).mkdir(parents=True, exist_ok=True)
        (sim_7l / "Makefile").write_text("# Makefile\n", encoding="utf-8")
        (sim_7l / "config/ini/global_dags.ini").write_text(
            "; config/ini/global_dags.ini\n[dags]\nregistry = [\"iso\", \"exports\"]\ndefault_dag = iso\n"
            "[dags.iso]\nprefix = ISO\norder_key = dag.execution_order\nrun_id_fields = [\"toi\"]\nrequires_infra_preflight = false\nrequires_overture_preflight = false\nrequires_footprint_preflight = false\nrequires_iso_parent_preflight = false\n"
            "[dags.exports]\nprefix = EXP\norder_key = exports_dag.execution_order\nrun_id_fields = [\"toi\"]\nrequires_infra_preflight = false\nrequires_overture_preflight = false\nrequires_footprint_preflight = false\nrequires_iso_parent_preflight = false\n"
            "[dag]\nexecution_order = [{\"idx\": \"00\", \"id\": \"s_iso\"}]\n[exports_dag]\nexecution_order = [{\"idx\": \"00\", \"id\": \"s_exp\"}]\n",
            encoding="utf-8",
        )
        (sim_7l / "config/ini/iso_s_iso.ini").write_text("; config/ini/iso_s_iso.ini\n[s_iso]\nenabled = true\ndepends_on = []\nval = 1\n", encoding="utf-8")
        (sim_7l / "config/ini/s_exp.ini").write_text("; config/ini/s_exp.ini\n[s_exp]\nenabled = true\ndepends_on = [\"s_iso\"]\nload_s_iso_current_run = true\n", encoding="utf-8")
        (sim_7l / "docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_01.yaml").write_text("# sp\nspecifications:\n  - {id: 'GLOBAL-ARC-01', perimeters: ['GLOBAL'], title: 'T', description: 'D', implementation: 'I', test_binding: 't.py'}\n", encoding="utf-8")
        pf_y_path, iso_y, exp_y = sim_7l / "docs/ssot/yaml/pipeline/pre_flight.yaml", sim_7l / "docs/ssot/yaml/pipeline/s_iso.yaml", sim_7l / "docs/ssot/yaml/pipeline/s_exp.yaml"
        pf_y_path.write_text("# pf\nsteps:\n  - id: pre_flight\n    ini_keys:\n      - {key: 'dag.execution_order'}\n", encoding="utf-8")
        iso_y.write_text("# iso\nsteps:\n  - id: s_iso\n    ini_keys:\n      - {key: 's_iso.enabled'}\n      - {key: 's_iso.depends_on'}\n      - {key: 's_iso.val'}\n      - {key: 's_iso.ghost_key'}\n", encoding="utf-8")
        exp_y.write_text("# exp\nsteps:\n  - id: s_exp\n    ini_keys:\n      - {key: 's_exp.enabled'}\n      - {key: 's_exp.depends_on'}\n      - {key: 's_exp.load_[dep]_current_run'}\n", encoding="utf-8")
        errs_7l = StemAstAuditorMixin.collect_ssot_7layers_alignment_issues(sim_7l)
        assert any("exports_dag.execution_order" in e and "pre_flight.yaml" in e for e in errs_7l) and any("s_iso.yaml -> ghost key 's_iso.ghost_key' missing from INI" in e for e in errs_7l) and not any("load_[dep]_current_run" in e for e in errs_7l)
        pf_y_path.write_text("# pf\nsteps:\n  - id: pre_flight\n    ini_keys:\n      - {key: 'dag.execution_order'}\n      - {key: 'exports_dag.execution_order'}\n", encoding="utf-8")
        iso_y.write_text("# iso\nsteps:\n  - id: s_iso\n    ini_keys:\n      - {key: 's_iso.enabled'}\n      - {key: 's_iso.depends_on'}\n      - {key: 's_iso.val'}\n", encoding="utf-8")
        assert StemAstAuditorMixin.collect_ssot_7layers_alignment_issues(sim_7l) == []