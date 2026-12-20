# tests/tool/batch_scheduler/test_TOOL_DEVEX_17_agentic_ops_and_meta_prompt.py
"""[TOOL-DEVEX-17] Validates conservative meta_prompt.yaml deflation, TOOL_DEVEX_17 SSOT spec, KV-cache prefix invariance, and YAML_SPEC <= 24 KB watch."""

from pathlib import Path
import pytest
import yaml

from tests.base_test import BaseGeoETLTest
from tools.agy_run import build_consolidated_prompt
from tools.mixins.batch_scheduler import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER
from tools.mixins.batch_scheduler.mixin_batch_kv_telemetry import BatchKvTelemetryMixin

_YAML_SPEC_MAX_BYTES = 24_576
_EXPECTED_PFX_HASHES = {
    "inv_read": "7a0a61de",
    "run_read": "9d472eeb",
    "inv_plan": "26327fdc",
    "run_plan": "a898f3e5",
    "inv_write": "2affd192",
    "run_write": "0be4c71c",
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
        assert entry["test_binding"] == "test_TOOL_DEVEX_17_agentic_ops_and_meta_prompt.py"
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
