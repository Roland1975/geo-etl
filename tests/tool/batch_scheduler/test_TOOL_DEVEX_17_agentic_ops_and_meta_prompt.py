# tests/tool/batch_scheduler/test_TOOL_DEVEX_17_agentic_ops_and_meta_prompt.py
"""[TOOL-DEVEX-17] Validates conservative meta_prompt.yaml deflation, TOOL_DEVEX_17 SSOT spec, KV-cache prefix invariance, and YAML_SPEC <= 24 KB watch."""

import ast
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch
import pytest
import yaml

from config.settings import CONFIG
from core.utils.config.toi_ring_resolver import resolve_toi_ring_spec
from tests.base_test import BaseGeoETLTest
from tools.agy_run import build_consolidated_prompt
from tools.batch_scheduler import BatchSchedulerTool
from tools.mixins.batch_scheduler import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER
from tools.mixins.batch_scheduler.mixin_batch_kv_telemetry import BatchKvTelemetryMixin

_YAML_SPEC_MAX_BYTES = 24_576
_EXPECTED_PFX_HASHES = {
    "inv_read": "7a0a61de",
    "run_read": "9d472eeb",
    "inv_plan": "ac7c1dad",
    "run_plan": "d4953fde",
    "inv_write": "1b68d1b4",
    "run_write": "64e76614",
}


class TestToolDevex17AgenticOpsAndMetaPrompt(BaseGeoETLTest):
    """[TOOL-DEVEX-17] Agentic Ops SSOT spec, conservative meta_prompt.yaml deflation, KV prefix invariance, and YAML_SPEC byte watch."""

    def test_TOOL_DEVEX_17_agentic_ops_and_meta_prompt(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]

        # 1. TOOL_DEVEX_17.yaml canonical structure, <= 45 L, <= 24 KB, perimeters & 24 KB watch mention
        spec_path = repo_root / "docs/ssot/yaml/specs/tool/TOOL_DEVEX_17.yaml"
        assert spec_path.is_file(), "[TOOL-DEVEX-17] Missing TOOL_DEVEX_17.yaml"
        spec_raw = spec_path.read_text(encoding="utf-8")
        assert spec_raw.startswith("# docs/ssot/yaml/specs/tool/TOOL_DEVEX_17.yaml\n")
        assert len(spec_raw.splitlines()) <= 45 and spec_path.stat().st_size <= _YAML_SPEC_MAX_BYTES
        spec_doc = yaml.safe_load(spec_raw)
        assert isinstance(spec_doc, dict) and len(spec_doc.get("specifications", [])) == 1
        entry = spec_doc["specifications"][0]
        assert entry["id"] == "TOOL-DEVEX-17"
        assert entry["perimeters"] == ["DEVEX", "GLOBAL"]
        assert entry["title"] == "Agentic Ops, KV-Cache FinOps & Runtime Guardrails"
        bindings = [b.strip() for b in entry["test_binding"].split(",") if b.strip()]
        assert bindings == ["test_TOOL_DEVEX_17_agentic_ops_and_meta_prompt.py", "test_TOOL_DEVEX_17_meta_prompt_ground_truth_parity.py", "test_TOOL_DEVEX_17_publish_ssot.py", "test_TOOL_DEVEX_17_batch_auto_publish_ssot.py"]
        assert all(tok in entry["description"] for tok in ("24 KB", "meta_prompt.yaml", "pfx_hash", "[OPS-TIMEOUT-GUARD]", "[OPS-VALHALLA-MEM]", "[OPS-CONCURRENCY-GUARD]", "[OPS-SENTINEL-ISO]"))

        # 2. Option 1 decoupling: deflated meta_prompt.yaml & AGENTS.md + externalized config/agent_harness_contract.yaml
        mp_path = repo_root / "meta_prompt.yaml"
        mp_raw = mp_path.read_text(encoding="utf-8")
        mp_bytes = mp_path.stat().st_size
        assert len(mp_raw.splitlines()) <= 135, f"[TOOL-DEVEX-17] meta_prompt.yaml exceeds 135 L ({len(mp_raw.splitlines())} L)"
        assert mp_bytes <= 14_000, f"[TOOL-DEVEX-17] meta_prompt.yaml exceeds 14,000 B ({mp_bytes} B)"
        mp_doc = yaml.safe_load(mp_raw)
        assert "auto_spawn_read_only_contract" not in mp_doc
        assert mp_doc["agent_harness_contract"]["contract_file"] == "config/agent_harness_contract.yaml"
        assert (repo_root / "AGENTS.md").stat().st_size <= 8_000

        pitfalls = mp_doc["known_pitfalls"]
        assert 10 <= len(pitfalls) <= 14, f"[TOOL-DEVEX-17] Expected 10..14 transverse pitfalls, got {len(pitfalls)}"
        t_contracts = mp_doc["telemetry_parquet_contracts"]
        assert t_contracts["contract_file"] == "config/contracts/contract_telemetry.yaml"
        for tid in ("telemetry_heartbeats", "telemetry_events"):
            assert tid in t_contracts["tables"] and "columns" not in t_contracts["tables"][tid]

        cli_spec_entry = mp_doc["spec_routing_index"]["add_or_update_cli_tool_or_test"]
        assert "TOOL-DEVEX-17" in cli_spec_entry["specs"]
        assert "docs/prompts/*.txt" in cli_spec_entry["transverse_files"]
        assert "config/agent_harness_contract.yaml" in cli_spec_entry["transverse_files"]

        ahc_path = repo_root / "config/agent_harness_contract.yaml"
        ahc_raw = ahc_path.read_text(encoding="utf-8")
        assert ahc_raw.startswith("# config/agent_harness_contract.yaml\n")
        auto_cfg = yaml.safe_load(ahc_raw)["auto_spawn_read_only_contract"]
        for req_k in ("max_spawn_depth", "max_non_doc_files_normative", "max_non_doc_files_fail_fast", "manifest_markers", "yaml_template"):
            assert req_k in auto_cfg, f"[TOOL-DEVEX-17] Missing machine-read key {req_k}"
        assert auto_cfg["max_spawn_depth"] == 1
        assert auto_cfg["max_non_doc_files_normative"] == 12 and auto_cfg["max_non_doc_files_fail_fast"] == 15
        assert auto_cfg["manifest_markers"]["start"] == AUTO_PLAN_START_MARKER
        assert auto_cfg["manifest_markers"]["end"] == AUTO_PLAN_END_MARKER
        contract_loader_src = (repo_root / "tools/mixins/batch_scheduler/mixin_agy_prompt_contract.py").read_text(encoding="utf-8")
        assert "loaded_meta.get(" not in contract_loader_src and "loaded_c.get(" not in contract_loader_src

        # 3. KV-cache prefix fingerprint invariance on all 6 specialized prompts + identical AUTO_PLAN_BLOCK render & Fail-Fast missing contract key
        for name, exp_hash in _EXPECTED_PFX_HASHES.items():
            p_txt = (repo_root / f"docs/prompts/{name}.txt").read_text(encoding="utf-8")
            pfx_hash, pfx_ratio = BatchKvTelemetryMixin.compute_prefix_fingerprint(p_txt)
            assert pfx_hash == exp_hash, f"[TOOL-DEVEX-17] KV prefix hash drift on {name}.txt: {pfx_hash} != {exp_hash}"
            assert pfx_ratio > 85.0, f"[TOOL-DEVEX-17] KV static ratio <= 85% on {name}.txt ({pfx_ratio}%)"

        draft_p = self.tmp_path / "draft.md"
        draft_p.write_text("# Mission 999 [READ_ONLY_PLAN] — Probe\n<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\nBody.\n", encoding="utf-8")
        rendered_inv_plan = build_consolidated_prompt(
            "inv",
            "ssot",
            "kv_probe",
            "data/batches/ISO_20261219_000000_lot999.0/01__999_kv_probe/inv_thinking.log",
            draft_file=draft_p,
            prompts_dir=repo_root / "docs/prompts",
            prompt_file_rel="data/batches/ISO_20261219_000000_lot999.0/01__999_kv_probe/prompt_initio.txt",
            build_id="b999-lot999.0",
        )
        assert AUTO_PLAN_START_MARKER in rendered_inv_plan and AUTO_PLAN_END_MARKER in rendered_inv_plan
        assert "depth=1" in rendered_inv_plan and "<= 12" in rendered_inv_plan and ">15" in rendered_inv_plan
        assert str(auto_cfg["yaml_template"]).strip() in rendered_inv_plan
        assert all(tok in rendered_inv_plan for tok in ("DEVEX_ONLY", "brussels_ring2_res6", "westhoek_rural_ring1_res6", "TOOL-DEVEX-17"))

        sim_bad = self.tmp_path / "sim_bad_contract"
        (sim_bad / "docs/prompts").mkdir(parents=True)
        (sim_bad / "config").mkdir(parents=True)
        (sim_bad / "docs/prompts/inv_plan.txt").write_text((repo_root / "docs/prompts/inv_plan.txt").read_text(encoding="utf-8"), encoding="utf-8")
        (sim_bad / "config/agent_harness_contract.yaml").write_text("# config/agent_harness_contract.yaml\nincomplete: true\n", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*auto_spawn_read_only_contract"):
            build_consolidated_prompt(
                "inv",
                "ssot",
                "kv_probe_bad",
                "data/batches/ISO_20261219_000000_lot999.0/01__999_kv_probe/inv_thinking.log",
                draft_file=draft_p,
                prompts_dir=sim_bad / "docs/prompts",
                prompt_file_rel="data/batches/ISO_20261219_000000_lot999.0/01__999_kv_probe/prompt_initio.txt",
                build_id="b999-lot999.0",
            )

        # 4. Informative anti-Goodhart byte watch: every YAML_SPEC under docs/ssot/yaml/specs/ <= 24 KB (24,576 B)
        all_specs = sorted((repo_root / "docs/ssot/yaml/specs").rglob("*.yaml"))
        assert len(all_specs) >= 90
        oversized = [(p.relative_to(repo_root).as_posix(), p.stat().st_size) for p in all_specs if p.stat().st_size > _YAML_SPEC_MAX_BYTES]
        assert oversized == [], f"[TOOL-DEVEX-17] YAML_SPEC > 24 KB detected: {oversized}"

        # 5. Isolated root_dir & contract_path portability, Fail-Fast contract guards, budgets & telemetry freeze
        with tempfile.TemporaryDirectory(prefix="agy_contract_ext_") as ext_tmp:
            ext_root = Path(ext_tmp)
            assert not ext_root.resolve().is_relative_to(repo_root.resolve())
            custom_tpls = ext_root / "custom_tpls"
            custom_tpls.mkdir(parents=True)
            (custom_tpls / "inv_plan.txt").write_text("INV_EXT|B={BUILD_ID}|S={OM_SLUG}|L={LOG_FILE}|P={PROMPT_FILE}\n{AUTO_PLAN_BLOCK}\n{DRAFT_CONTENT}", encoding="utf-8")
            (custom_tpls / "run_plan.txt").write_text("RUN_EXT|B={BUILD_ID}|S={OM_SLUG}|L={LOG_FILE}|P={PROMPT_FILE}|R={REPORT_FILE}\n{AUTO_PLAN_BLOCK}", encoding="utf-8")
            ext_batch = ext_root / "data/batches/ISO_20261220_100000_lot77.0"
            ext_step = ext_batch / "01__777_ext_plan"
            ext_step.mkdir(parents=True)
            (ext_batch / "batch_plan.yaml").write_text("build_id: b777-lot77.0\n", encoding="utf-8")
            ext_draft = ext_step / "draft.md"
            ext_draft.write_text("<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN -->\nExternal draft.\n", encoding="utf-8")
            ext_prompt_rel = f"data/batches/{ext_batch.name}/{ext_step.name}/prompt_initio.txt"
            ext_log_rel = f"data/batches/{ext_batch.name}/{ext_step.name}/run_thinking.log"
            custom_contract_yaml = (
                "auto_spawn_read_only_contract:\n"
                "  max_spawn_depth: 2\n"
                "  max_non_doc_files_normative: 9\n"
                "  max_non_doc_files_fail_fast: 11\n"
                "  manifest_markers:\n"
                f"    start: '{AUTO_PLAN_START_MARKER}'\n"
                f"    end: '{AUTO_PLAN_END_MARKER}'\n"
                "  yaml_template: |\n"
                "    mode: WRITE_COMMIT\n"
                "    sentinel_tpl: ext_contract_v1\n"
            )
            custom_c_abs = ext_root / "contracts/custom_harness.yaml"
            custom_c_abs.parent.mkdir(parents=True)
            custom_c_abs.write_text(custom_contract_yaml, encoding="utf-8")

            with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": ""}, clear=False):
                # 5a. Explicit root_dir + contract_path (absolute & relative) in inv and run modes with build_id=None
                for c_arg in (custom_c_abs, Path("contracts/custom_harness.yaml")):
                    inv_ext = build_consolidated_prompt("inv", "ssot", "ext_plan", ext_log_rel, draft_file=ext_draft, prompts_dir=custom_tpls, prompt_file_rel=ext_prompt_rel, root_dir=ext_root, contract_path=c_arg)
                    run_ext = build_consolidated_prompt("run", "ssot", "ext_plan", ext_log_rel, prompts_dir=custom_tpls, prompt_file_rel=ext_prompt_rel, root_dir=ext_root, contract_path=c_arg)
                    for rendered_ext in (inv_ext, run_ext):
                        assert all(tok in rendered_ext for tok in ("B=b777-lot77.0", "depth=2", "<= 9", ">11", "sentinel_tpl: ext_contract_v1"))

                # 5b. root_dir + contract_path=None: local ext_root/config/agent_harness_contract.yaml priority then /app fallback + byte parity
                local_c = ext_root / "config/agent_harness_contract.yaml"
                local_c.parent.mkdir(parents=True)
                local_c.write_text(custom_contract_yaml.replace("ext_contract_v1", "local_ext_priority"), encoding="utf-8")
                run_local = build_consolidated_prompt("run", "ssot", "ext_plan", ext_log_rel, prompts_dir=custom_tpls, prompt_file_rel=ext_prompt_rel, root_dir=ext_root)
                assert "sentinel_tpl: local_ext_priority" in run_local and "B=b777-lot77.0" in run_local
                local_c.unlink()
                run_fb = build_consolidated_prompt("run", "ssot", "ext_plan", ext_log_rel, prompts_dir=custom_tpls, prompt_file_rel=ext_prompt_rel, root_dir=ext_root)
                assert all(tok in run_fb for tok in ("B=b777-lot77.0", "depth=1", "<= 12", ">15", str(auto_cfg["yaml_template"]).strip()))

            parity_inv = build_consolidated_prompt(
                "inv", "ssot", "kv_probe", "data/batches/ISO_20261219_000000_lot999.0/01__999_kv_probe/inv_thinking.log",
                draft_file=draft_p, prompts_dir=repo_root / "docs/prompts",
                prompt_file_rel="data/batches/ISO_20261219_000000_lot999.0/01__999_kv_probe/prompt_initio.txt",
                build_id="b999-lot999.0", root_dir=repo_root, contract_path=repo_root / "config/agent_harness_contract.yaml",
            )
            assert parity_inv == rendered_inv_plan

            # 5c. Fail-Fast explicit missing contract_path (absolute & relative -> 0 silent fallback to /app)
            for missing_c in (ext_root / "missing_abs.yaml", Path("config/missing_rel.yaml")):
                with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-07\].*Missing harness contract file"):
                    build_consolidated_prompt("inv", "ssot", "ext_plan", ext_log_rel, draft_file=ext_draft, prompts_dir=custom_tpls, prompt_file_rel=ext_prompt_rel, build_id="b777-lot77.0", root_dir=ext_root, contract_path=missing_c)

            # 5d. Fail-Fast explicit invalid contract_path (missing auto_spawn_read_only_contract)
            bad_c = ext_root / "contracts/invalid_harness.yaml"
            bad_c.write_text("incomplete: true\n", encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*auto_spawn_read_only_contract"):
                build_consolidated_prompt("inv", "ssot", "ext_plan", ext_log_rel, draft_file=ext_draft, prompts_dir=custom_tpls, prompt_file_rel=ext_prompt_rel, build_id="b777-lot77.0", root_dir=ext_root, contract_path=bad_c)

            # 5e. Budget & freeze locks (AST def=4/4, line ceilings, 0 .get(), 0 /app) + TemporaryDirectory telemetry smoke
            c_src = (repo_root / "tools/mixins/batch_scheduler/mixin_agy_prompt_contract.py").read_text(encoding="utf-8")
            c_defs = [n.name for n in ast.walk(ast.parse(c_src)) if isinstance(n, ast.FunctionDef)]
            assert len(c_src.splitlines()) <= 208 and len(c_defs) == 4 and "loaded_c.get(" not in c_src and "auto_cfg.get(" not in c_src
            for rel_m, exp_lines in (("tools/mixins/batch_scheduler/mixin_batch_telemetry.py", 111), ("tools/mixins/batch_scheduler/mixin_batch_kv_telemetry.py", 198)):
                m_src = (repo_root / rel_m).read_text(encoding="utf-8")
                m_defs = [n.name for n in ast.walk(ast.parse(m_src)) if isinstance(n, ast.FunctionDef)]
                assert len(m_src.splitlines()) == exp_lines and len(m_defs) == 4 and "/app" not in m_src
            (ext_step / "run_thinking.log").write_text("hdr\n=================================\n● Ran echo ok\n--- [USAGE FIN] ---\n", encoding="utf-8")
            assert BatchSchedulerTool(root_dir=ext_root).summarize_batch_telemetry(ext_batch)[0] == "1"
            ext_brain = ext_root / "brain"
            conv_logs = ext_brain / "conv-ext-1/.system_generated/logs"
            conv_logs.mkdir(parents=True)
            t_rows = [
                json.dumps({"type": "USER_INPUT", "content": f"BUILD=b777-lot77.0 | LOG_FILE={ext_log_rel}"}),
                json.dumps({"type": "PLANNER_RESPONSE", "input_tokens": 200, "cache_read_tokens": 800, "output_tokens": 50, "model": "gemini-4-neon-high"}),
            ]
            (conv_logs / "transcript_full.jsonl").write_text("\n".join(t_rows) + "\n", encoding="utf-8")
            (conv_logs / "transcript.jsonl").write_text("\n".join(t_rows) + "\n", encoding="utf-8")
            kv_out = BatchKvTelemetryMixin.capture_phase_kv_telemetry(ext_step, "run", "STATIC\n- BUILD=b777-lot77.0\n", ext_log_rel, build_id="b777-lot77.0", brain_dir=ext_brain)
            assert kv_out is not None and kv_out.is_file()
            kv_line = BatchKvTelemetryMixin().summarize_batch_kv_telemetry(ext_batch, detail=True)
            assert kv_line is not None and "KV%=80%" in kv_line and "src=agy_transcript" in kv_line

        # 6. SSOT dag_replay_matrix contract, live dual-sentinel H3 Res 6 cross-check & specs/meta_prompt token locks
        drm = yaml.safe_load(ahc_raw)["dag_replay_matrix"]
        sentinels, excluded_nanos, scopes = drm["dual_sentinels"], drm["excluded_nano_sentinels"], drm["scopes"]
        assert drm["spec_id"] == "TOOL-DEVEX-17" and drm["combined_tiles_res6"] == 142 and drm["overlap_tiles_res6"] == 0
        assert list(sentinels.keys()) == ["brussels_ring2_res6", "westhoek_rural_ring1_res6"]
        assert sentinels["brussels_ring2_res6"]["tiles_res6"] == 82 and sentinels["brussels_ring2_res6"]["dataset"] == "benelux_border_corridor"
        assert sentinels["westhoek_rural_ring1_res6"]["tiles_res6"] == 60 and sentinels["westhoek_rural_ring1_res6"]["dataset"] == "benelux_border_corridor"
        assert excluded_nanos == ["uccle_churchill", "uccle_commune", "colfontaine_commune"] and set(excluded_nanos).isdisjoint(sentinels.keys())
        assert drm["corridor_full"]["toi"] == "benelux_fr_de" and drm["corridor_full"]["tiles_res6"] == 2682
        assert set(scopes.keys()) == {"DEVEX_ONLY", "MODULE_ONLY", "EXPORTS_ONLY", "INFRA_ONLY", "ISO_ONLY", "OVERTURE_ONLY", "CORRIDOR_FULL"}
        assert scopes["DEVEX_ONLY"]["requires_etl_replay"] is False and scopes["MODULE_ONLY"]["requires_etl_replay"] is False and scopes["CORRIDOR_FULL"]["explicit_operator_request_required"] is True
        assert all(scopes[s]["requires_etl_replay"] is True for s in ("EXPORTS_ONLY", "INFRA_ONLY", "ISO_ONLY", "OVERTURE_ONLY", "CORRIDOR_FULL"))
        assert all(scopes[s]["cross_dag_replay"] is False for s in ("DEVEX_ONLY", "MODULE_ONLY", "EXPORTS_ONLY", "INFRA_ONLY", "ISO_ONLY", "OVERTURE_ONLY"))
        spec_b, spec_w = resolve_toi_ring_spec(CONFIG, "brussels_ring2_res6"), resolve_toi_ring_spec(CONFIG, "westhoek_rural_ring1_res6")
        assert spec_b is not None and spec_w is not None and spec_b["ring_overture_dataset"] == spec_w["ring_overture_dataset"] == "benelux_border_corridor"
        tiles_b, tiles_w = set(spec_b["h3_res6_tiles"]), set(spec_w["h3_res6_tiles"])
        assert len(tiles_b) == 82 and len(tiles_w) == 60 and len(tiles_b & tiles_w) == 0 and len(tiles_b | tiles_w) == 142
        assert all(t in entry["description"] for t in ("dag_replay_matrix", "brussels_ring2_res6", "westhoek_rural_ring1_res6", "DEVEX_ONLY", "CORRIDOR_FULL")) and "4+1" not in entry["description"]
        ga50_p, td07_p = repo_root / "docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_50.yaml", repo_root / "docs/ssot/yaml/specs/tool/TOOL_DEVEX_07.yaml"
        ga50_raw, td07_raw = ga50_p.read_text(encoding="utf-8"), td07_p.read_text(encoding="utf-8")
        assert len(ga50_raw.splitlines()) <= 45 and ga50_p.stat().st_size <= _YAML_SPEC_MAX_BYTES and len(td07_raw.splitlines()) <= 45 and td07_p.stat().st_size <= _YAML_SPEC_MAX_BYTES
        assert all(t in ga50_raw for t in ("[OPS-SENTINEL-ISO]", "TOOL-DEVEX-17", "brussels_ring2_res6", "westhoek_rural_ring1_res6", "benelux_fr_de")) and all(b not in ga50_raw for b in ("4+1", "sentinel_arlon_luxembourg", "uccle_commune"))
        assert all(t in td07_raw for t in ("dag_replay_matrix", "TOOL-DEVEX-17", "brussels_ring2_res6", "westhoek_rural_ring1_res6"))
        mp_ops_rule = {e["id"]: e["rule"] for e in mp_doc["ai_directives"]["methodology_and_memory_limits"]}["OPS_SENTINEL_ISO_DRYRUN"]
        assert all(t in mp_ops_rule for t in ("[OPS-SENTINEL-ISO]", "TOOL-DEVEX-17", "brussels_ring2_res6", "westhoek_rural_ring1_res6", "benelux_fr_de")) and all(b not in mp_ops_rule for b in ("4+1", "uccle_commune"))
