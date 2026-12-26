# tests/tool/agent_governance/test_TOOL_DEVEX_17_agentic_ops_and_meta_prompt.py
"""[TOOL-DEVEX-17] Validates conservative meta_prompt.yaml deflation, TOOL_DEVEX_17 SSOT spec, KV-cache prompt prefix layout, and YAML_SPEC <= 24 KB watch."""

import hashlib
from pathlib import Path
import re
from typing import Set
import yaml

from core.utils.config.toi_ring_resolver import resolve_toi_ring_spec
from tests.base_test import BaseGeoETLTest

_YAML_SPEC_MAX_BYTES = 24_576
_AUTO_PLAN_START = "<!-- >>> [AUTO_PLAN_MANIFEST_START] -->"
_AUTO_PLAN_END = "<!-- <<< [AUTO_PLAN_MANIFEST_END] -->"


class TestToolDevex17AgenticOpsAndMetaPrompt(BaseGeoETLTest):
    """[TOOL-DEVEX-17] Agentic Ops SSOT spec, conservative meta_prompt.yaml deflation, static KV prefix layout, and YAML_SPEC byte watch."""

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
        assert entry["id"] == "TOOL-DEVEX-17" and entry["perimeters"] == ["DEVEX", "GLOBAL"]
        assert entry["title"] == "Agentic Ops, KV-Cache FinOps & Runtime Guardrails"
        bindings = {b.strip() for b in entry["test_binding"].split(",") if b.strip()}
        assert {
            "test_TOOL_DEVEX_17_agentic_ops_and_meta_prompt.py",
            "test_TOOL_DEVEX_17_meta_prompt_ground_truth_parity.py",
            "test_TOOL_DEVEX_17_publish_ssot.py",
        }.issubset(bindings)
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
        assert (repo_root / "AGENTS.md").stat().st_size <= 7_000
        pitfalls = mp_doc["known_pitfalls"]
        assert 10 <= len(pitfalls) <= 14, f"[TOOL-DEVEX-17] Expected 10..14 transverse pitfalls, got {len(pitfalls)}"
        t_contracts = mp_doc["telemetry_parquet_contracts"]
        assert t_contracts["contract_file"] == "config/contracts/contract_telemetry.yaml"
        for tid in ("telemetry_heartbeats", "telemetry_events"):
            assert tid in t_contracts["tables"] and "columns" not in t_contracts["tables"][tid]
        cli_spec_entry = mp_doc["spec_routing_index"]["add_or_update_cli_tool_or_test"]
        assert "TOOL-DEVEX-17" in cli_spec_entry["specs"]
        assert "docs/prompts/*.txt" in cli_spec_entry["transverse_files"] and "config/agent_harness_contract.yaml" in cli_spec_entry["transverse_files"]

        ahc_raw = (repo_root / "config/agent_harness_contract.yaml").read_text(encoding="utf-8")
        assert ahc_raw.startswith("# config/agent_harness_contract.yaml\n")
        auto_cfg = yaml.safe_load(ahc_raw)["auto_spawn_read_only_contract"]
        for req_k in ("max_spawn_depth", "max_non_doc_files_normative", "max_non_doc_files_fail_fast", "manifest_markers", "yaml_template"):
            assert req_k in auto_cfg, f"[TOOL-DEVEX-17] Missing machine-read key {req_k}"
        assert auto_cfg["max_spawn_depth"] == 1 and auto_cfg["max_non_doc_files_normative"] == 12 and auto_cfg["max_non_doc_files_fail_fast"] == 15
        assert auto_cfg["manifest_markers"]["start"] == _AUTO_PLAN_START and auto_cfg["manifest_markers"]["end"] == _AUTO_PLAN_END

        # 3. Static KV-cache layout & pfx_hash invariance guard on all 6 specialized prompts (0 orchestrator/ import)
        dyn_vars = ("{VERSION}", "{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}", "{DRAFT_CONTENT}")
        seen_fps: Set[str] = set()
        for p_name in ("inv_read", "inv_plan", "inv_write", "run_read", "run_plan", "run_write"):
            p_path = repo_root / f"docs/prompts/{p_name}.txt"
            assert p_path.is_file(), f"[TOOL-DEVEX-17] Missing specialized prompt: {p_path}"
            p_txt = p_path.read_text(encoding="utf-8")
            marker = "\n- BUILD={BUILD_ID}"
            assert marker in p_txt, f"[TOOL-DEVEX-17] Missing '{marker}' suffix in {p_name}.txt"
            static_prefix = p_txt.split("\n- BUILD=", 1)[0]
            static_ratio = (len(static_prefix) / len(p_txt)) * 100.0
            assert static_ratio > 85.0, f"[TOOL-DEVEX-17] KV static ratio <= 85% on {p_name}.txt ({static_ratio:.1f}%)"
            if p_name in ("inv_plan", "run_plan"):
                assert static_ratio > 92.0, f"[TOOL-DEVEX-17] KV static ratio <= 92% on {p_name}.txt ({static_ratio:.1f}%)"
                assert "\n- PROMPT_FILE={PROMPT_FILE} | REPORT_FILE={REPORT_FILE}\n{AUTO_PLAN_BLOCK}" in p_txt, f"[TOOL-DEVEX-17] {{AUTO_PLAN_BLOCK}} must follow PROMPT_FILE/REPORT_FILE in {p_name}.txt"
            assert "{AUTO_PLAN_BLOCK}" not in static_prefix, f"[TOOL-DEVEX-17] Dynamic var {{AUTO_PLAN_BLOCK}} leaked into static prefix of {p_name}.txt"
            for d_var in dyn_vars:
                assert d_var not in static_prefix, f"[TOOL-DEVEX-17] Dynamic var {d_var} leaked into static prefix of {p_name}.txt"
            render_a = p_txt.replace("{AUTO_PLAN_BLOCK}", "AUTO_PLAN_PAYLOAD_V1")
            render_b = p_txt.replace("{AUTO_PLAN_BLOCK}", "AUTO_PLAN_PAYLOAD_V2_DISTINCT")
            for idx, d_var in enumerate(dyn_vars):
                render_a = render_a.replace(d_var, f"VAL_A_{idx}")
                render_b = render_b.replace(d_var, f"VAL_B_{idx}_DIFFERENT")
            fp_a = hashlib.sha256(render_a.split("\n- BUILD=", 1)[0].encode("utf-8")).hexdigest()[:8]
            fp_b = hashlib.sha256(render_b.split("\n- BUILD=", 1)[0].encode("utf-8")).hexdigest()[:8]
            assert fp_a == fp_b and re.fullmatch(r"[0-9a-f]{8}", fp_a) is not None, f"[TOOL-DEVEX-17] Invalid/drifting pfx_hash on {p_name}.txt: {fp_a} vs {fp_b}"
            seen_fps.add(fp_a)
            assert re.search(r"(?<!orchestrator/)tools/agy_run\.py", p_txt) is None, f"[TOOL-DEVEX-17] Bare legacy tools/agy_run.py ref in {p_name}.txt"
        assert len(seen_fps) == 6, f"[TOOL-DEVEX-17] Expected 6 unique prompt pfx_hash values, got {len(seen_fps)}: {seen_fps}"

        # 4. Informative anti-Goodhart byte watch: every YAML_SPEC under docs/ssot/yaml/specs/ <= 24 KB (24,576 B)
        all_specs = sorted((repo_root / "docs/ssot/yaml/specs").rglob("*.yaml"))
        assert len(all_specs) >= 90
        oversized = [(p.relative_to(repo_root).as_posix(), p.stat().st_size) for p in all_specs if p.stat().st_size > _YAML_SPEC_MAX_BYTES]
        assert oversized == [], f"[TOOL-DEVEX-17] YAML_SPEC > 24 KB detected: {oversized}"

        # 5. SSOT dag_replay_matrix contract, live dual-sentinel H3 Res 6 cross-check & specs/meta_prompt token locks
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
        prod_cfg = self.get_prod_config()
        spec_b, spec_w = resolve_toi_ring_spec(prod_cfg, "brussels_ring2_res6"), resolve_toi_ring_spec(prod_cfg, "westhoek_rural_ring1_res6")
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

        # 6. Turn-1 composite probe syntax lock: forbid bare `make impact` without `target=` on L1 across docs/prompts/*.txt
        bare_impact_re = re.compile(r"\bmake\s+impact\b(?!\s+target=)")
        assert bare_impact_re.search("`make budget`, `make impact` ; `0` cascade `grep`") is not None
        assert bare_impact_re.search("`make budget`, `make impact target=...` ; `0` cascade `grep`") is None
        all_prompt_files = sorted((repo_root / "docs/prompts").glob("*.txt"))
        assert len(all_prompt_files) >= 8
        for prompt_path in all_prompt_files:
            first_line = prompt_path.read_text(encoding="utf-8").splitlines()[0]
            assert bare_impact_re.search(first_line) is None, f"[TOOL-DEVEX-17] Bare 'make impact' without 'target=' on L1 of {prompt_path.name}: {first_line}"
        for impact_prompt in ("inv_plan.txt", "inv_read.txt", "inv_write.txt", "run_write.txt", "inv.txt", "run.txt"):
            first_line = (repo_root / "docs/prompts" / impact_prompt).read_text(encoding="utf-8").splitlines()[0]
            assert "`make impact target=...`" in first_line, f"[TOOL-DEVEX-17] Missing '`make impact target=...`' on L1 of {impact_prompt}"
        assert "make impact target=..." in entry["description"]

        # 7. FinOps anti-double-read AGENTS.md lock on specialized/legacy prompts & immutable prompt_initio.txt
        agents_reread_re = re.compile(r"\b(?:lis|lire|relis|relire|read)\b[^\n]*AGENTS\.md", re.IGNORECASE)
        for pos_sample in ("lis meta_prompt.yaml et AGENTS.md", "relire AGENTS.md", "read AGENTS.md"):
            assert agents_reread_re.search(pos_sample) is not None, f"[TOOL-DEVEX-17] Positive regex probe failed: {pos_sample}"
        for neg_sample in ("lis meta_prompt.yaml", "AGENTS.md injecté nativement"):
            assert agents_reread_re.search(neg_sample) is None, f"[TOOL-DEVEX-17] Negative regex probe failed: {neg_sample}"
        no_agents_prompt_rels = (
            "docs/prompts/inv_read.txt", "docs/prompts/inv_plan.txt", "docs/prompts/inv_write.txt",
            "docs/prompts/run_read.txt", "docs/prompts/run_plan.txt", "docs/prompts/run_write.txt",
            "docs/prompts/inv.txt", "docs/prompts/run.txt", "docs/ssot/prompt_initio.txt",
        )
        for rel_p in no_agents_prompt_rels:
            txt = (repo_root / rel_p).read_text(encoding="utf-8")
            assert agents_reread_re.search(txt) is None, f"[TOOL-DEVEX-17] Explicit AGENTS.md re-read directive in {rel_p}"
            assert "AGENTS.md" not in txt, f"[TOOL-DEVEX-17] Residual AGENTS.md reference in {rel_p}"
        assert all(tok in entry["description"] for tok in ("AGENTS.md", "double lecture", "<user_rules>", "run_write.txt", "run.txt"))
