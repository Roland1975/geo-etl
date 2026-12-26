# tests/tool/agent_governance/test_TOOL_DEVEX_04_ssot_and_fractal_limits.py

from pathlib import Path
import subprocess
import yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_batch_env_helpers import _isolated_batch_env
from tools.mixins.audit_workspace.mixin_doc_coherence_auditor import DocCoherenceAuditorMixin, _AGENTS_MD_MAX_BYTES, _META_PROMPT_MAX_BYTES


class TestToolDevex04SsotAndFractalLimits(BaseGeoETLTest):
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Validates SSOT meta_prompt, AGENTS.md, active tool fractal limits, prompts, and obsolete DevEx purge."""

    def test_TOOL_DEVEX_04_ssot_contract_and_fractal_limits(self) -> None:
        prod_cfg = self.get_prod_config()
        max_tools_lines = int(prod_cfg["global.fractal_max_lines_tools"])
        for obsolete_rel in ("config/night_missions.yaml", "config/nights_missions", "tools/utils_night_auditor.py", "tools/night_auditor.py", "tools/run_om_agy.py", "tools/run_patches.py", "tools/watch_patches_tuxedo1.sh", "tools/mixins/night_auditor", "tools/mixins/run_patches"):
            assert not Path(obsolete_rel).exists(), f"Obsolete DevEx artifact still present: {obsolete_rel}"

        meta_raw = Path("meta_prompt.yaml").read_text(encoding="utf-8")
        assert len(meta_raw.splitlines()) <= 135 and _META_PROMPT_MAX_BYTES == 20000 and _AGENTS_MD_MAX_BYTES == 7000 and len(meta_raw.encode("utf-8")) <= _META_PROMPT_MAX_BYTES and len(Path("AGENTS.md").read_bytes()) <= _AGENTS_MD_MAX_BYTES
        sim_mp = self.tmp_path / "sim_meta_bytes"; sim_mp.mkdir(parents=True, exist_ok=True)
        (sim_mp / "meta_prompt.yaml").write_bytes(b"# meta_prompt.yaml\n" + b"a" * (_META_PROMPT_MAX_BYTES - 19))
        (sim_mp / "AGENTS.md").write_bytes(b"# AGENTS.md\n" + b"a" * (_AGENTS_MD_MAX_BYTES - 12))
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(sim_mp) == []
        (sim_mp / "meta_prompt.yaml").write_bytes(b"# meta_prompt.yaml\n" + b"a" * (_META_PROMPT_MAX_BYTES - 18))
        (sim_mp / "AGENTS.md").write_bytes(b"# AGENTS.md\n" + b"a" * (_AGENTS_MD_MAX_BYTES - 11))
        sim_issues = DocCoherenceAuditorMixin.collect_doc_coherence_issues(sim_mp)
        assert any("meta_prompt.yaml" in e and f"_META_PROMPT_MAX_BYTES={_META_PROMPT_MAX_BYTES}" in e for e in sim_issues)
        assert any("AGENTS.md" in e and f"_AGENTS_MD_MAX_BYTES={_AGENTS_MD_MAX_BYTES}" in e for e in sim_issues)

        meta_doc = yaml.safe_load(meta_raw)
        assert all(k in meta_doc for k in ("ast_symbol_tree_guide", "spec_routing_index", "run_audit_protocol", "known_pitfalls")) and len(meta_doc["known_pitfalls"]) >= 10
        meth_map = {e["id"]: e["rule"] for e in meta_doc["ai_directives"]["methodology_and_memory_limits"]}
        assert all(t in meth_map["OPS_TIMEOUT_GUARD"] for t in ("[OPS-TIMEOUT-GUARD]", "metrics-forecast", "43200", "25920", "+35%", "60%")) and all(t in meth_map["OPS_VALHALLA_MEM"] for t in ("[OPS-VALHALLA-MEM]", "make valhalla-restart", "make valhalla-stop", "make valhalla-start"))
        assert all(t in meth_map["OPS_CONCURRENCY_GUARD"] for t in ("[OPS-CONCURRENCY-GUARD]", "2x14", "VALHALLA_CONCURRENCY=14", "OPENBLAS_NUM_THREADS=1", "OMP_NUM_THREADS=1", "DROP TABLE", "pillars_memory_limit_gb=44")) and all(t in str(meta_doc["cli_investigation_routing"]) for t in ("valhalla-restart", "valhalla-stop", "valhalla-start"))
        assert all(t in meth_map["OPS_SENTINEL_ISO_DRYRUN"] for t in ("[OPS-SENTINEL-ISO]", "TOOL-DEVEX-17", "brussels_ring2_res6", "westhoek_rural_ring1_res6", "benelux_fr_de", "GLOBAL-ARC-50", "0 ETL")) and all(bad not in meth_map["OPS_SENTINEL_ISO_DRYRUN"] for bad in ("4+1", "uccle_commune"))

        assert float(prod_cfg["batch.idle_timeout_sec"]) == 1800.0 and float(prod_cfg["batch.max_timeout_sec"]) == 43200.0
        for mod_path in (Path("tools/check_qa.py"), Path("tools/export_codebase.py"), Path("tools/audit_workspace.py"), Path("tools/audit_fractal.py")):
            assert mod_path.exists() and len(mod_path.read_text(encoding="utf-8").splitlines()) <= max_tools_lines

        inv_s, run_s = Path("docs/prompts/inv.txt").read_text(encoding="utf-8"), Path("docs/prompts/run.txt").read_text(encoding="utf-8")
        assert len(inv_s.encode()) < 3500 and len(run_s.encode()) < 5500 and all(t in inv_s for t in ("[OPS-TIMEOUT-GUARD]", "make metrics-forecast", "batch.max_timeout_sec", "25920")) and all(t in run_s for t in ("[OPS-VALHALLA-MEM]", "[OPS-CONCURRENCY-GUARD]", "make valhalla-restart", "make valhalla-stop", "make valhalla-start", "2x14", "pillars_memory_limit_gb=44"))
        assert all(bad not in run_s for bad in ("Consigne toutes les sorties", "annexe `tmp/last_error_report.txt` dans `{LOG_FILE}`", "Écris obligatoirement dans `{LOG_FILE}`"))
        assert "Single-Writer" in run_s and "formellement interdit" in run_s
        run_w = Path("docs/prompts/run_write.txt").read_text(encoding="utf-8")
        assert len(run_w.encode()) < 5500 and all(all(t in s for t in ("[OPS-SENTINEL-ISO]", "TOOL-DEVEX-17", "brussels_ring2_res6", "westhoek_rural_ring1_res6", "benelux_fr_de", "GLOBAL-ARC-50")) and all(b not in s for b in ("4+1", "sentinel_arlon_luxembourg", "uccle_churchill")) for s in (run_w, run_s))

        pi_raw = Path("docs/ssot/prompt_initio.txt").read_text(encoding="utf-8")
        assert len(pi_raw.splitlines()) <= 35 and len(pi_raw.encode("utf-8")) < 3500
        assert ">>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]" in pi_raw and "<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]" in pi_raw

        assert all(len((t := Path(p).read_text(encoding="utf-8")).splitlines()) <= 45 and all(g in t for g in ("[OPS-TIMEOUT-GUARD]", "[OPS-VALHALLA-MEM]", "[OPS-CONCURRENCY-GUARD]")) for p in ("docs/ssot/yaml/specs/tool/TOOL_DEVEX_04.yaml", "docs/ssot/yaml/specs/tool/TOOL_DEVEX_07.yaml"))
        ga50_t = Path("docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_50.yaml").read_text(encoding="utf-8")
        assert len(ga50_t.splitlines()) <= 45 and all(g in ga50_t for g in ("[OPS-SENTINEL-ISO]", "brussels_ring2_res6", "westhoek_rural_ring1_res6", "benelux_fr_de", "TOOL-DEVEX-17")) and all(bad not in ga50_t for bad in ("4+1", "uccle_commune"))
        td08_t = Path("docs/ssot/yaml/specs/tool/TOOL_DEVEX_08.yaml").read_text(encoding="utf-8")
        assert len(td08_t.splitlines()) <= 45 and all(g in td08_t for g in ("[OPS-SENTINEL-ISO]", "TOOL-DEVEX-17", "brussels_ring2_res6", "westhoek_rural_ring1_res6", "benelux_fr_de")) and all(b not in td08_t for b in ("4+1", "sentinel_arlon_luxembourg", "sentinel_uccle_commune"))
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(Path(".")) == []

        mk_all = "\n" + "\n".join(p.read_text(encoding="utf-8") for p in sorted(Path("makefiles").glob("*.mk")))
        root_mk = Path("Makefile").read_text(encoding="utf-8")
        assert all(t not in mk_all for t in ("agy-inv:", "agy-run:", "agy-tail:", "agy-stop:", "make agy-inv", "make agy-run", "make agy-tail", "make agy-stop"))
        assert all(f"\n{t}" not in mk_all for t in ("night-audit:", "om-agy:", "session:", "patch:", "rollback:"))
        assert "agy-inv:" not in root_mk and "agy-run:" not in root_mk and "DEFAULT_AGY_INV_MODEL ?= gemini-4-neon-high" in root_mk and "DEFAULT_AGY_RUN_MODEL ?= gemini-4-neon-medium" in root_mk
        for dead_t in ("agy-inv", "agy-run", "agy-tail", "agy-stop"):
            assert subprocess.run(["make", "-n", dead_t], capture_output=True, text=True).returncode != 0
        assert subprocess.run(["make", "-n", "batch-status"], env=_isolated_batch_env(self.tmp_path), capture_output=True, text=True, check=True).returncode == 0
