# tests/tool/agent_governance/test_TOOL_DEVEX_17_meta_prompt_ground_truth_parity.py
"""[TOOL-DEVEX-17] [GLOBAL-ARC-42] [TOOL-DEVEX-04] [TOOL-DEVEX-07] Dynamic AST/SSOT parity lock between meta_prompt.yaml, docs/prompts/run.txt and runtime ground-truth configs."""

import configparser
from pathlib import Path
import re
import shutil
from typing import Dict, List
import yaml

from tests.base_test import BaseGeoETLTest

_MEM_LIMIT_RE = re.compile(r"\$\{VALHALLA_MEM_LIMIT:-([^}]+)\}")
_CONC_RE = re.compile(r"\$\{VALHALLA_CONCURRENCY:-(\d+)\}")
_STALE_TOKENS = ("31.3 GiB", "2x12", "pillars_memory_limit_gb=32", "wave=128", "tile=6")
_PARITY_REL_FILES = (
    "meta_prompt.yaml", "docs/prompts/run.txt", "docker-compose.yml",
    "config/ini/infra_build_routing_pillars.ini", "config/ini/global_routing_cube.ini",
    "config/ini/global_dags.ini", "config/contracts/contract_telemetry.yaml",
)


class TestToolDevex17MetaPromptGroundTruthParity(BaseGeoETLTest):
    """[TOOL-DEVEX-17] [GLOBAL-ARC-42] [TOOL-DEVEX-04] [TOOL-DEVEX-07] Locks meta_prompt.yaml & run.txt dynamically against docker-compose.yml, config/ini/*.ini and contract_telemetry.yaml."""

    def test_TOOL_DEVEX_17_meta_prompt_ground_truth_parity(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]

        def _read_ini(path: Path) -> configparser.ConfigParser:
            parser = configparser.ConfigParser(interpolation=None)
            parser.read(path, encoding="utf-8")
            return parser

        def _collect_ground_truth_parity_issues(root_dir: Path) -> List[str]:
            issues: List[str] = []
            mp_raw = (root_dir / "meta_prompt.yaml").read_text(encoding="utf-8")
            mp_lines, mp_bytes = len(mp_raw.splitlines()), len(mp_raw.encode("utf-8"))
            if mp_lines > 135:
                issues.append(f"meta_prompt.yaml line budget exceeded: {mp_lines} > 135")
            if mp_bytes > 14_000:
                issues.append(f"meta_prompt.yaml byte budget exceeded: {mp_bytes} > 14000")
            mp_doc = yaml.safe_load(mp_raw)
            run_txt = (root_dir / "docs/prompts/run.txt").read_text(encoding="utf-8")
            abs_map: Dict[str, str] = {str(e["id"]): str(e["rule"]) for e in mp_doc["ai_directives"]["absolute_rules"]}
            meth_map: Dict[str, str] = {str(e["id"]): str(e["rule"]) for e in mp_doc["ai_directives"]["methodology_and_memory_limits"]}
            pit_map: Dict[str, str] = {str(e["id"]): str(e["rule"]) for e in mp_doc["known_pitfalls"]}

            # 1. docker-compose.yml: Dual-Valhalla mem_limit & VALHALLA_CONCURRENCY symmetry and parity
            dc_services = yaml.safe_load((root_dir / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
            mems: Dict[str, str] = {}
            concs: Dict[str, str] = {}
            for svc_name in ("valhalla", "valhalla-2"):
                svc = dc_services[svc_name]
                m_mem = _MEM_LIMIT_RE.search(str(svc["mem_limit"]))
                if m_mem is None:
                    issues.append(f"docker-compose.yml:{svc_name} missing VALHALLA_MEM_LIMIT default")
                else:
                    mems[svc_name] = m_mem.group(1)
                ep_str = " ".join(str(x) for x in svc["entrypoint"]) if isinstance(svc["entrypoint"], list) else str(svc["entrypoint"])
                m_ep, m_env = _CONC_RE.search(ep_str), _CONC_RE.search("\n".join(str(x) for x in svc["environment"]))
                if m_ep is None or m_env is None or m_ep.group(1) != m_env.group(1):
                    issues.append(f"docker-compose.yml:{svc_name} VALHALLA_CONCURRENCY mismatch between entrypoint and environment")
                else:
                    concs[svc_name] = m_ep.group(1)
            if len(mems) == 2:
                if mems["valhalla"] != mems["valhalla-2"]:
                    issues.append(f"docker-compose.yml VALHALLA_MEM_LIMIT asymmetry: {mems}")
                exp_mem_tok = f"Dual-Valhalla (2x{mems['valhalla']})"
                if exp_mem_tok not in meth_map["OPS_VALHALLA_MEM"]:
                    issues.append(f"OPS_VALHALLA_MEM missing '{exp_mem_tok}'")
            if len(concs) == 2:
                if concs["valhalla"] != concs["valhalla-2"]:
                    issues.append(f"docker-compose.yml VALHALLA_CONCURRENCY asymmetry: {concs}")
                c_val = concs["valhalla"]
                for label, hay, tok in (
                    ("OPS_CONCURRENCY_GUARD", meth_map["OPS_CONCURRENCY_GUARD"], f"Dual-Valhalla 2x{c_val}"),
                    ("OPS_CONCURRENCY_GUARD", meth_map["OPS_CONCURRENCY_GUARD"], f"VALHALLA_CONCURRENCY={c_val}"),
                    ("VALHALLA_DUAL_COLD_WARM_TUNING", pit_map["VALHALLA_DUAL_COLD_WARM_TUNING"], f"Dual-Valhalla 2x{c_val}+"),
                    ("docs/prompts/run.txt", run_txt, f"`2x{c_val}`"),
                ):
                    if tok not in hay:
                        issues.append(f"{label} missing '{tok}'")

            # 2. config/ini/infra_build_routing_pillars.ini & global_routing_cube.ini
            pil_sec = _read_ini(root_dir / "config/ini/infra_build_routing_pillars.ini")["infra_build_routing_pillars"]
            pillars_mem, wave_sz = int(pil_sec["pillars_memory_limit_gb"]), int(pil_sec["h3_res6_wave_size"])
            tile_pipe = int(_read_ini(root_dir / "config/ini/global_routing_cube.ini")["global"]["valhalla_isochrone_tile_pipeline"])
            for label, hay, tok in (
                ("OPS_CONCURRENCY_GUARD", meth_map["OPS_CONCURRENCY_GUARD"], f"pillars_memory_limit_gb={pillars_mem}"),
                ("docs/prompts/run.txt", run_txt, f"pillars_memory_limit_gb={pillars_mem}"),
                ("VALHALLA_DUAL_COLD_WARM_TUNING", pit_map["VALHALLA_DUAL_COLD_WARM_TUNING"], f"wave={wave_sz}"),
                ("VALHALLA_DUAL_COLD_WARM_TUNING", pit_map["VALHALLA_DUAL_COLD_WARM_TUNING"], f"tile={tile_pipe}"),
            ):
                if tok not in hay:
                    issues.append(f"{label} missing '{tok}'")

            # 3. config/ini/global_dags.ini: fractal ceilings & [batch] budgets
            dags_ini = _read_ini(root_dir / "config/ini/global_dags.ini")
            g_sec, f_sec, b_sec = dags_ini["global"], dags_ini["fractal_limits"], dags_ini["batch"]
            prod_l, sql_l = int(g_sec["fractal_max_lines_prod"]), int(g_sec["fractal_max_lines_sql_and_helpers"])
            tool_l, test_l, ini_l = int(g_sec["fractal_max_lines_tools"]), int(g_sec["fractal_max_lines_test"]), int(g_sec["fractal_max_lines_ini"])
            yaml_l, conf_l = int(f_sec["max_lines_yaml_spec"]), int(f_sec["max_lines_conftest"])
            max_to, max_heal = int(float(b_sec["max_timeout_sec"])), int(b_sec["max_self_heal_attempts"])
            heal_to, max_ar = int(float(b_sec["self_heal_timeout_sec"])), int(b_sec["max_auto_resume"])
            for label, hay, toks in (
                ("FRACTAL_ARCHITECTURE", meth_map["FRACTAL_ARCHITECTURE"], (f"PROD<={prod_l}L", f"SQL<={sql_l}L", f"TOOL<={tool_l}L", f"TEST<={test_l}L", f"INI<={ini_l}L", f"YAML_SPEC<={yaml_l}L", f"conftest<={conf_l}L")),
                ("ORGANIC_IN_PLACE_GROWTH_NO_MERGE", abs_map["ORGANIC_IN_PLACE_GROWTH_NO_MERGE"], (f"PROD<={prod_l}L", f"SQL<={sql_l}L", f"TOOL<={tool_l}L", f"TEST<={test_l}L")),
                ("OPS_TIMEOUT_GUARD", meth_map["OPS_TIMEOUT_GUARD"], (f"{max_to}s", f"{int(max_to * 0.60)}s")),
                ("BATCH_HARNESS_TWO_TIER_SELF_HEALING", pit_map["BATCH_HARNESS_TWO_TIER_SELF_HEALING"], (f"max={max_heal}", f"{heal_to}s", f"max_auto_resume={max_ar}")),
            ):
                issues.extend(f"{label} missing '{tok}'" for tok in toks if tok not in hay)

            # 4. config/contracts/contract_telemetry.yaml & stale token ban
            tel_doc = yaml.safe_load((root_dir / "config/contracts/contract_telemetry.yaml").read_text(encoding="utf-8"))
            tel_counts: Dict[str, int] = {str(c["contract_id"]): len(c["columns"]) for c in tel_doc["contracts"]}
            mp_tables = mp_doc["telemetry_parquet_contracts"]["tables"]
            for tid in ("telemetry_heartbeats", "telemetry_events"):
                if f"({tel_counts[tid]}c" not in str(mp_tables[tid]["role"]):
                    issues.append(f"telemetry_parquet_contracts.{tid} missing '({tel_counts[tid]}c'")
            for rel_t, raw_t in (("meta_prompt.yaml", mp_raw), ("docs/prompts/run.txt", run_txt)):
                issues.extend(f"{rel_t} contains stale token '{s}'" for s in _STALE_TOKENS if s in raw_t)
            return issues

        # Positive check on live repository + negative mutation checks in isolated self.tmp_path
        assert _collect_ground_truth_parity_issues(repo_root) == []

        def _spawn_sim(tag: str) -> Path:
            sim_dir = self.tmp_path / f"sim_parity_{tag}"
            for rel_f in _PARITY_REL_FILES:
                dst = sim_dir / rel_f
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(repo_root / rel_f, dst)
            return sim_dir

        def _patch(path: Path, old: str, new: str) -> None:
            txt = path.read_text(encoding="utf-8")
            assert old in txt, f"Expected '{old}' in {path}"
            path.write_text(txt.replace(old, new), encoding="utf-8")

        assert _collect_ground_truth_parity_issues(_spawn_sim("clean")) == []
        s1 = _spawn_sim("mem_limit")
        _patch(s1 / "docker-compose.yml", "VALHALLA_MEM_LIMIT:-20g", "VALHALLA_MEM_LIMIT:-16g")
        assert any("Dual-Valhalla (2x16g)" in e for e in _collect_ground_truth_parity_issues(s1))
        s2 = _spawn_sim("concurrency")
        _patch(s2 / "docker-compose.yml", "VALHALLA_CONCURRENCY:-14", "VALHALLA_CONCURRENCY:-12")
        errs_s2 = _collect_ground_truth_parity_issues(s2)
        assert any("VALHALLA_CONCURRENCY=12" in e for e in errs_s2) and any("`2x12`" in e for e in errs_s2)
        s3 = _spawn_sim("pillars_mem")
        _patch(s3 / "config/ini/infra_build_routing_pillars.ini", "pillars_memory_limit_gb = 44", "pillars_memory_limit_gb = 32")
        errs_s3 = _collect_ground_truth_parity_issues(s3)
        assert any("OPS_CONCURRENCY_GUARD" in e and "pillars_memory_limit_gb=32" in e for e in errs_s3) and any("docs/prompts/run.txt" in e and "pillars_memory_limit_gb=32" in e for e in errs_s3)
        s4 = _spawn_sim("wave_tile")
        _patch(s4 / "config/ini/infra_build_routing_pillars.ini", "h3_res6_wave_size = 64", "h3_res6_wave_size = 128")
        _patch(s4 / "config/ini/global_routing_cube.ini", "valhalla_isochrone_tile_pipeline = 10", "valhalla_isochrone_tile_pipeline = 6")
        errs_s4 = _collect_ground_truth_parity_issues(s4)
        assert any("wave=128" in e for e in errs_s4) and any("tile=6" in e for e in errs_s4)
        s5 = _spawn_sim("fractal")
        _patch(s5 / "config/ini/global_dags.ini", "fractal_max_lines_prod = 350", "fractal_max_lines_prod = 300")
        errs_s5 = _collect_ground_truth_parity_issues(s5)
        assert any("FRACTAL_ARCHITECTURE" in e and "PROD<=300L" in e for e in errs_s5) and any("ORGANIC_IN_PLACE_GROWTH_NO_MERGE" in e and "PROD<=300L" in e for e in errs_s5)
        s6 = _spawn_sim("batch_budgets")
        for old_b, new_b in (("max_timeout_sec = 43200.0", "max_timeout_sec = 36000.0"), ("max_self_heal_attempts = 2", "max_self_heal_attempts = 3"), ("max_auto_resume = 1", "max_auto_resume = 2")):
            _patch(s6 / "config/ini/global_dags.ini", old_b, new_b)
        assert all(any(tok in e for e in _collect_ground_truth_parity_issues(s6)) for tok in ("36000s", "21600s", "max=3", "max_auto_resume=2"))
        s7 = _spawn_sim("telemetry_cols")
        tel_p = s7 / "config/contracts/contract_telemetry.yaml"
        tel_mut = yaml.safe_load(tel_p.read_text(encoding="utf-8"))
        tel_mut["contracts"][0]["columns"].pop()
        tel_p.write_text(yaml.safe_dump(tel_mut, sort_keys=False), encoding="utf-8")
        assert any("telemetry_heartbeats" in e and "(32c" in e for e in _collect_ground_truth_parity_issues(s7))
        s8 = _spawn_sim("run_txt_drift")
        _patch(s8 / "docs/prompts/run.txt", "pillars_memory_limit_gb=44", "pillars_memory_limit_gb=32")
        assert any("docs/prompts/run.txt" in e and "stale token 'pillars_memory_limit_gb=32'" in e for e in _collect_ground_truth_parity_issues(s8))
