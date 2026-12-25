# tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_generic_missions_coherence.py

from pathlib import Path
import re

from tests.base_test import BaseGeoETLTest
from tools.mixins.audit_workspace.mixin_doc_coherence_auditor import DocCoherenceAuditorMixin
from tools.mixins.audit_workspace.mixin_generic_om_linter import GenericOmLinterMixin, OM_CANONICAL_SECTIONS, OM_TEMPLATE_MARKER_RE


class TestGlobalArc30GenericMissionsCoherence(BaseGeoETLTest):
    """[GLOBAL-ARC-30] Verifies DocCoherenceAuditorMixin mechanical guardrail on generic missions 001..049 and exemptions."""

    def test_GLOBAL_ARC_30_generic_missions_coherence(self) -> None:
        # 1) Real repository check: dynamic tracked generic catalog (001..049) with unique IDs and zero coherence/om-lint issues
        root = Path(".")
        generic_missions = sorted((root / "docs/missions").glob("0[0-4][0-9]_*.md"))
        assert len(generic_missions) >= 24, f"Expected >=24 generic missions in 001..049, found {len(generic_missions)}"
        ids = [mf.name[:3] for mf in generic_missions]
        assert len(ids) == len(set(ids)) and all(1 <= int(mid) <= 49 for mid in ids), f"Duplicate or out-of-range 001..049 IDs: {ids}"
        pat_001_049 = re.compile(r"^0(?:0[1-9]|[1-4][0-9])_(read|plan|write)_(high|medium)_[a-z0-9_]+\.md$")
        assert all(pat_001_049.match(mf.name) for mf in generic_missions), f"Non-canonical 001..049 names: {[mf.name for mf in generic_missions]}"
        by_id = {mf.name[:3]: mf.name for mf in generic_missions}
        assert by_id["001"] == "001_plan_high_synchronisation_missions_generiques.md" and by_id["002"] == "002_plan_medium_outillage_telemetrie_metriques_et_sondes.md" and by_id["006"] == "006_plan_medium_surface_cli_makefile_et_contrat_cqrs.md" and "014" not in by_id and by_id["018"] == "018_plan_medium_hygiene_dette_technique_et_fractales.md" and not any("_write_" in mf.name for mf in generic_missions)
        assert by_id["024"].startswith("024_read_") and by_id["025"] == "025_plan_high_quasi_e2e_cold_release_cycle.md"
        assert not any((root / p).exists() for p in ("docs/missions/018_plan_" + "medium_synchronisation_missions_generiques.md", "docs/missions/018_plan_" + "high_synchronisation_missions_generiques.md", "docs/missions/001_plan_" + "medium_hygiene_dette_technique_et_fractales.md", "docs/missions/006_write_" + "medium_surface_cli_makefile_et_contrat_cqrs.md", "docs/missions/014_" + "plan_high_resilience_memoire_duckdb_et_concurrence.md", "docs/missions/002_" + "plan_medium_performance_run_et_telemetrie.md"))
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(root) == []
        m001_txt = (root / "docs/missions/001_plan_high_synchronisation_missions_generiques.md").read_text(encoding="utf-8")
        m002_txt = (root / "docs/missions/002_plan_medium_outillage_telemetrie_metriques_et_sondes.md").read_text(encoding="utf-8")
        m003_txt = (root / "docs/missions/003_plan_medium_alignement_ssot_ast_et_cfg.md").read_text(encoding="utf-8")
        m006_txt = (root / "docs/missions/006_plan_medium_surface_cli_makefile_et_contrat_cqrs.md").read_text(encoding="utf-8")
        m016_txt = (root / "docs/missions/016_plan_medium_ergonomie_agents_outils_et_empreinte_tokens.md").read_text(encoding="utf-8")
        m017_txt = (root / "docs/missions/017_plan_medium_sante_infra_et_frontieres_multi_dag.md").read_text(encoding="utf-8")
        m018_txt = (root / "docs/missions/018_plan_medium_hygiene_dette_technique_et_fractales.md").read_text(encoding="utf-8")
        m025_txt = (root / "docs/missions/025_plan_high_quasi_e2e_cold_release_cycle.md").read_text(encoding="utf-8")
        assert all(tok in m018_txt for tok in ("hebdomadaire", "bilan net négatif", "audit-dead-refs", "HANDS_OFF_INI", "collect_ini_hygiene_issues"))
        assert all(tok in m006_txt for tok in ("READ_ONLY_PLAN", "om_plan", "auto_spawn_read_only_contract", "target=orchestrator")) and "Strangler Fig" not in m006_txt
        assert all(tok in m003_txt for tok in ("HANDS_OFF_INI", "collect_ini_hygiene_issues", "VALHALLA_CONCURRENCY", "mem_limit", "max_memory_global"))
        assert all(tok in m002_txt for tok in ("tools/live_status.py", "make metrics-summary", "make metrics-matrix", "make metrics-forecast", "make cockpit", "make capsule-inspect", "make sql-probe", "contract_telemetry.yaml", "contract_metrics_registry.yaml", "025_plan_high_quasi_e2e_cold_release_cycle.md", "Phase 5", "core/sql/", "GLOBAL-ARC-31", "DEVEX_ONLY"))
        assert all(tok in m017_txt for tok in ("HANDS_OFF_INI", "make cockpit", "mixin_cockpit_e2e_indexer.py", "VALHALLA_CONCURRENCY", "mem_limit", "max_memory_global"))
        for m_txt_chk in (m016_txt, m001_txt):
            assert all(tok in m_txt_chk for tok in ("AGENTS.md", "config/agent_harness_contract.yaml"))
        assert all(tok in m001_txt for tok in ("om_targets=", 'om_targets="all"', "1 lot = 1 cible", "0[0-4][0-9]_*.md", "025", "timeout=50400", "NO-GO", "14 000 B", "HANDS_OFF_INI", "make cockpit", "data/pins/v*/release.json", "modules/isfyou-builder/docs/missions/001..006_*.md", "orchestrator/docs/missions/001..006_*.md", "018_plan_medium_hygiene_dette_technique_et_fractales.md"))
        assert "25/25" not in m001_txt and "001..025" not in m001_txt and "`001`..`025`" not in m001_txt and "non câblé" not in m001_txt
        assert all(tok in m001_txt for tok in (
            "GLOBAL-ARC-31", "workspace_targets", "forbidden_git_prefixes", "050..999", "vX.XX.YY", "origin_dag", "change_reason",
            "catalog_version=", "make common-export", "make ssot-publish", "make status", "tools/live_status.py", "mission_path_drift_at_dequeue", "(e)", "Phase 5",
        ))
        assert all(tok in m025_txt for tok in (
            "0..5", "infra_0_30_run_id", "Phase 5", "DEVEX_ONLY", "requires_etl_replay: false", "COMMIT_SHA=NO_CHANGES", "Pareto", "make metrics-summary", "make metrics-matrix", "telemetry_heartbeats.parquet",
            "telemetry_events.parquet", "etl_ram_mb", "valhalla1_ram_mb", "valhalla2_ram_mb", "V_Imb", "rate_req_s", "[WARN-TMP-DIR-GROWTH]", "make sql-probe", "h3_res6_v3",
        ))
        assert len(OM_CANONICAL_SECTIONS) == 6
        for mf in generic_missions:
            m_txt = mf.read_text(encoding="utf-8")
            m_lines = m_txt.splitlines()
            assert "docs/v${VERSION}/" not in m_txt and "docs/v1." not in m_txt, f"Legacy docs path in {mf.name}"
            assert len(m_lines) >= 4 and OM_TEMPLATE_MARKER_RE.match(m_lines[3].strip()) is not None, f"Missing L4 OM_TEMPLATE in {mf.name}"
            assert GenericOmLinterMixin.lint_generic_mission_text(root, mf.relative_to(root).as_posix(), m_txt) == [], f"Strict generic OM lint failed on {mf.name}"

        # 2) Isolated positive fixture (READ_ONLY_PLAN + WRITE_COMMIT + valid guide layout)
        sim_ok = self.tmp_path / "sim_ok"
        for d in ("docs/missions", "docs/guides/infra", "docs/guides/devex_batch", "core"):
            (sim_ok / d).mkdir(parents=True)
        (sim_ok / "Makefile").write_text("check-q:\n\techo ok\netl:\n\techo etl\niso-activate:\n\techo ok\netl-activate: iso-activate\n", encoding="utf-8")
        (sim_ok / "core/engine.py").write_text("# core/engine.py\n", encoding="utf-8")
        (sim_ok / "docs/guides/infra/valid_guide.md").write_text(
            "# docs/guides/infra/valid_guide.md\nValid guide (exempt from generic-mission-only stale regex: 001..024, 24/24).\n",
            encoding="utf-8",
        )
        (sim_ok / "docs/guides/devex_batch/valid_guide.md").write_text(
            "# docs/guides/devex_batch/valid_guide.md\nValid devex_batch guide (2x14, pillars_memory_limit_gb=44, telemetry_heartbeats.parquet 33).\n",
            encoding="utf-8",
        )
        (sim_ok / "docs/missions/001_plan_medium_valid.md").write_text(
            "# docs/missions/001_plan_medium_valid.md\n# Mission 001 [READ_ONLY_PLAN] — Valid Read-Only Plan Mission\n"
            "<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: om_plan -->\n\n"
            "## Contexte\n- Use `docs/ssot/`, `overture_v3`, `EPSG:3035`, `core/engine.py`, `max_stored_tt_sec = 32000`, `42x1200` and `docs/guides/infra/valid_guide.md`.\n\n"
            "## Faits & Mesures\n- Baseline checks verified.\n\n## Rapports Sources\n- N/A\n\n"
            "## Objectif & Invariants\n- Keep SSOT coherent.\n\n## Pistes d'Exploration\n- Inspect `core/engine.py`.\n\n"
            "## Validation\n- Run `make check-q`.\n\n## Runs Cibles\n<!-- >>> [TARGET_RUNS_START] -->\n<!-- <<< [TARGET_RUNS_END] -->\n",
            encoding="utf-8",
        )
        (sim_ok / "docs/missions/006_write_medium_valid.md").write_text(
            "# docs/missions/006_write_medium_valid.md\n# Mission 006 [WRITE_COMMIT] — Valid Write Mission\n"
            "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: om_write -->\n\n"
            "## Contexte\n- Use `docs/ssot/`, `overture_v3`, `EPSG:3035` and `core/engine.py`.\n\n"
            "## Faits & Mesures\n- Baseline write checks verified.\n\n## Rapports Sources\n- N/A\n\n"
            "## Objectif & Invariants\n- Keep CLI surface aligned.\n\n"
            "## Pistes d'Exploration\n- Use `make iso-activate` (alias silencieux: `make etl-activate`) and `core/engine.py`.\n\n"
            "## Validation\n- Run `make etl`.\n\n## Runs Cibles\n<!-- >>> [TARGET_RUNS_START] -->\n<!-- <<< [TARGET_RUNS_END] -->\n",
            encoding="utf-8",
        )
        min_sec = "## Contexte\n- Ctx.\n\n## Faits & Mesures\n- Facts.\n\n## Rapports Sources\n- N/A\n\n## Objectif & Invariants\n- Obj.\n\n## Pistes d'Exploration\n- Explore.\n\n## Validation\n- Check.\n<!-- >>> [TARGET_RUNS_START] -->\n<!-- <<< [TARGET_RUNS_END] -->\n"
        for fn, mid, mode, mut, tpl in (("002_read_medium_valid.md", "002", "READ_ONLY", "FORBIDDEN", "om_read"), ("003_plan_high_valid.md", "003", "READ_ONLY_PLAN", "FORBIDDEN", "om_plan")):
            (sim_ok / f"docs/missions/{fn}").write_text(f"# docs/missions/{fn}\n# Mission {mid} [{mode}] — Valid Structured\n<!-- MODE: {mode} | MUTATIONS: {mut} | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: {tpl} -->\n\n{min_sec}", encoding="utf-8")
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(sim_ok) == []

        # 3) Isolated negative fixture covering every Fail-Fast rejection category
        sim_bad = self.tmp_path / "sim_bad"
        (sim_bad / "docs/missions").mkdir(parents=True)
        (sim_bad / "Makefile").write_text("check-q:\n\techo ok\niso-activate:\n\techo ok\netl-activate: iso-activate\n", encoding="utf-8")
        (sim_bad / "docs/missions/001_bad_l1_l2_l3.md").write_text(
            "# wrong/path/001_bad_l1_l2_l3.md\n"
            "# Mission 002 [READ_ONLY_PLAN] — Wrong Mission ID\n"
            "<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: CODE_SPECS_TESTS_AND_REPORT -->\n"
            "Body without target runs markers.\n",
            encoding="utf-8",
        )
        (sim_bad / "docs/missions/002_bad_mode_mismatch.md").write_text(
            "# docs/missions/002_bad_mode_mismatch.md\n"
            "# Mission 002 [READ_ONLY_PLAN] — Mode vs Mutations Mismatch\n"
            "<!-- MODE: READ_ONLY_PLAN | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n"
            "<!-- >>> [TARGET_RUNS_START] -->\n"
            "<!-- <<< [TARGET_RUNS_END] -->\n",
            encoding="utf-8",
        )
        (sim_bad / "docs/missions/003_bad_mode_cross.md").write_text(
            "# docs/missions/003_bad_mode_cross.md\n"
            "# Mission 003 [WRITE_COMMIT] — Cross Mode Mismatch\n"
            "<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n"
            "<!-- >>> [TARGET_RUNS_START] -->\n"
            "<!-- <<< [TARGET_RUNS_END] -->\n",
            encoding="utf-8",
        )
        banned_crs_be, banned_crs_wgs = "EPSG:" + "3812", "EPSG:" + "4326"
        banned_rb1, banned_rb2 = "GEO_SANDBOX_" + "TEST_GUIDE.md", "AGY_BATCH_" + "DEBUGGING_AND_RECOVERY.md"
        (sim_bad / "docs/missions/004_bad_content.md").write_text(
            "# docs/missions/004_bad_content.md\n# Mission 004 [READ_ONLY_PLAN] — Forbidden Content Violations\n"
            "<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n"
            "<!-- >>> [TARGET_RUNS_START] -->\n<!-- <<< [TARGET_RUNS_END] -->\n"
            "Paths: docs/v1.62/yaml/ and v1.61.\nLegacy INIs: 00_global.ini, 01_global_routing_cube.ini.\n"
            f"Purged refs: tools/build_datalake.py, `make datalake-status`, data/datalake/, datalake_v1, `make update-paths`, data/exports/active, docs/business_sql/, docs/portal/routes/, {banned_rb1}, {banned_rb2}.\n"
            f"Banned CRS: {banned_crs_be} and {banned_crs_wgs}.\nGhost target: `make ghost-target`.\n"
            "Legacy CLI: `make activate aliases=0-100`.\nDangling paths: core/ghost_missing_module.py, docs/guides/infra/ghost_guide.md.\n"
            "Obsolete mission counters: 0 NEAR, TEST<=212L, `90` specs, `17` specs `TOOL_*.yaml`, 28 500 B, 32 000 B, `238` fichiers `test_*.py`.\n"
            "Stale generic constants: 2x12, pillars_memory_limit_gb=32, 001..024, 24/24, `telemetry_heartbeats.parquet` (`29` col.).\n",
            encoding="utf-8",
        )
        (sim_bad / "docs/missions/005_bad_etl_activate.md").write_text(
            "# docs/missions/005_bad_etl_activate.md\n"
            "# Mission 005 [READ_ONLY_PLAN] — Legacy etl-activate Violation\n"
            "<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n"
            "<!-- >>> [TARGET_RUNS_START] -->\n"
            "<!-- <<< [TARGET_RUNS_END] -->\n"
            'Legacy CLI: `make etl-activate stages="0-100"`.\n',
            encoding="utf-8",
        )
        (sim_bad / "docs/missions/006_bad_sections_and_l4.md").write_text(
            "# docs/missions/006_bad_sections_and_l4.md\n"
            "# Mission 006 [READ_ONLY_PLAN] — Missing L4 And Sections\n"
            "<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n"
            "## Contexte\n- TODO complete missing sections.\n"
            "<!-- >>> [TARGET_RUNS_START] -->\n"
            "<!-- <<< [TARGET_RUNS_END] -->\n",
            encoding="utf-8",
        )
        (sim_bad / "docs/missions/007_bad_tpl_mismatch.md").write_text(
            "# docs/missions/007_bad_tpl_mismatch.md\n"
            "# Mission 007 [READ_ONLY_PLAN] — Template Mismatch\n"
            "<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n"
            "<!-- OM_TEMPLATE: om_write -->\n\n"
            "## Contexte\n- Ctx.\n\n## Faits & Mesures\n- Facts.\n\n## Rapports Sources\n- N/A\n\n"
            "## Objectif & Invariants\n- Obj.\n\n## Pistes d'Exploration\n- Explore.\n\n## Validation\n- Check.\n"
            "<!-- >>> [TARGET_RUNS_START] -->\n<!-- <<< [TARGET_RUNS_END] -->\n",
            encoding="utf-8",
        )
        for fn, mid, mode, tpl in (
            ("008_plan_ultra_bad_tier.md", "008", "READ_ONLY_PLAN", "om_plan"),
            ("009_read_medium_mode_mismatch.md", "009", "READ_ONLY_PLAN", "om_plan"),
            ("010_plan_medium_dup_a.md", "010", "READ_ONLY_PLAN", "om_plan"),
            ("010_plan_high_dup_b.md", "010", "READ_ONLY_PLAN", "om_plan"),
        ):
            (sim_bad / f"docs/missions/{fn}").write_text(f"# docs/missions/{fn}\n# Mission {mid} [{mode}] — Bad Structured\n<!-- MODE: {mode} | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: {tpl} -->\n\n{min_sec}", encoding="utf-8")
        for d in ("docs/guides/bad_cat", "docs/guides/infra/sub"):
            (sim_bad / d).mkdir(parents=True)
        (sim_bad / "docs/guides/01_bad_counts.md").write_text(
            "# docs/guides/01_bad_counts.md\nObsolete counts: 14 étapes ISO, 14 stages ISO, 19 stages ISO, 19 étapes ISO, 21 dossiers SQL, `14` étapes ISO, `19` stages ISO, `21` dossiers SQL, 0 NEAR, TEST<=212L, `90` specs, `17` specs `TOOL_*.yaml`, 28 500 B, 32 000 B, `238` fichiers `test_*.py`.\n",
            encoding="utf-8",
        )
        for gp in ("docs/guides/bad_cat/foo.md", "docs/guides/infra/BadCase.md", "docs/guides/infra/01_prefixed.md", "docs/guides/infra/sub/deep.md"):
            (sim_bad / gp).write_text(f"# {gp}\n", encoding="utf-8")
        errs = DocCoherenceAuditorMixin.collect_doc_coherence_issues(sim_bad)
        expected_fragments = (
            "001_bad_l1_l2_l3.md: invalid L1 fractal header",
            "001_bad_l1_l2_l3.md: invalid L2 mission header",
            "001_bad_l1_l2_l3.md: invalid L3 mode comment",
            "001_bad_l1_l2_l3.md: invalid structured generic mission filename",
            "001_bad_l1_l2_l3.md: missing or malformed TARGET_RUNS markers",
            "002_bad_mode_mismatch.md: inconsistent header mode/mutations",
            "003_bad_mode_cross.md: inconsistent header mode/mutations",
            "004_bad_content.md: hardcoded version 'docs/v1.62/'",
            "004_bad_content.md: hardcoded version 'v1.61'",
            "004_bad_content.md: legacy INI filename '00_global.ini'",
            "004_bad_content.md: legacy INI filename '01_global_routing_cube.ini'",
            *(f"004_bad_content.md: purged tool/reference '{r}'" for r in ("tools/build_datalake.py", "make datalake-status", "data/datalake/", "datalake_v1", "make update-paths", "data/exports/active", "docs/business_sql/", "docs/portal/routes/", banned_rb1, banned_rb2)),
            f"004_bad_content.md: banned CRS '{banned_crs_be}'",
            f"004_bad_content.md: banned CRS '{banned_crs_wgs}'",
            "004_bad_content.md: legacy 'make activate'/'make etl-activate' or 'aliases=' CLI syntax",
            "004_bad_content.md: unknown Makefile target 'make ghost-target'",
            "004_bad_content.md: dangling file path 'core/ghost_missing_module.py'",
            "004_bad_content.md: dangling file path 'docs/guides/infra/ghost_guide.md'",
            *(f"004_bad_content.md: obsolete counter '{c}'" for c in ("0 NEAR", "TEST<=212L", "`90` specs", "`17` specs `TOOL", "28 500 B", "32 000 B", "`238` fichiers `test_*.py")),
            *(f"004_bad_content.md: stale generic mission constant '{c}'" for c in ("2x12", "pillars_memory_limit_gb=32", "001..024", "24/24", "telemetry_heartbeats.parquet` (`29")),
            "005_bad_etl_activate.md: legacy 'make activate'/'make etl-activate' or 'aliases=' CLI syntax",
            "006_bad_sections_and_l4.md: missing or invalid L4 OM_TEMPLATE marker",
            "006_bad_sections_and_l4.md: missing required section(s):",
            "006_bad_sections_and_l4.md: unresolved placeholder keyword(s): ['TODO']",
            "007_bad_tpl_mismatch.md: inconsistent OM_TEMPLATE 'om_write' for mode 'READ_ONLY_PLAN'",
            "008_plan_ultra_bad_tier.md: invalid structured generic mission filename",
            "009_read_medium_mode_mismatch.md: inconsistent filename mode prefix 'read' vs L3 MODE 'READ_ONLY_PLAN'",
            "010_plan_medium_dup_a.md: duplicate generic mission ID '010'",
            *(f"01_bad_counts.md: obsolete counter '{c}'" for c in ("14 étapes ISO", "14 stages ISO", "19 stages ISO", "19 étapes ISO", "21 dossiers SQL", "`14` étapes ISO", "`19` stages ISO", "`21` dossiers SQL", "0 NEAR", "TEST<=212L", "`90` specs", "`17` specs `TOOL", "28 500 B", "32 000 B", "`238` fichiers `test_*.py")),
            "docs/guides/01_bad_counts.md: flat file forbidden in docs/guides/",
            "docs/guides/bad_cat: invalid guide category 'bad_cat'",
            "docs/guides/infra/BadCase.md: invalid guide filename 'BadCase.md'",
            "docs/guides/infra/01_prefixed.md: invalid guide filename '01_prefixed.md'",
            "docs/guides/infra/sub: nested subdirectory forbidden under docs/guides/infra/",
        )
        for frag in expected_fragments:
            assert any(frag in e for e in errs), f"Expected '{frag}' in {errs}"

        # 4) Strict exemption for one-shot missions (050..999) and docs/missions/_archive/
        sim_exempt = self.tmp_path / "sim_exempt"
        (sim_exempt / "docs/missions/_archive").mkdir(parents=True)
        (sim_exempt / "Makefile").write_text("check-q:\n\techo ok\n", encoding="utf-8")
        dirty_payload = (
            "# invalid header\n"
            f"v1.62 00_global.ini tools/build_datalake.py {banned_crs_be} `make datalake-status` data/exports/active docs/business_sql/ docs/portal/routes/\n"
        )
        (sim_exempt / "docs/missions/050_oneshot_exempt.md").write_text(dirty_payload, encoding="utf-8")
        (sim_exempt / "docs/missions/237_oneshot_exempt.md").write_text(dirty_payload, encoding="utf-8")
        (sim_exempt / "docs/missions/_archive/001_archived_exempt.md").write_text(dirty_payload, encoding="utf-8")
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(sim_exempt) == []

        # 5) Direct negative unit assertions on GenericOmLinterMixin.lint_generic_mission_text
        bad_lint_txt = (
            "# docs/missions/011_plan_medium_lint_neg.md\n# Mission 011 [READ_ONLY_PLAN] — Direct Linter Negatives\n"
            "<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: om_plan -->\n\n"
            "## Faits & Mesures\n- Out of order.\n\n## Contexte\n- See <bad_placeholder> and <new_run_id>.\n- ...\n\n"
            "## Contexte\n- Duplicate section.\n\n## Rapports Sources\n- `data/batches/missing/final_report.md`\n\n"
            "## Objectif & Invariants\n<!-- comment only -->\n\n## Pistes d'Exploration\n- Probe.\n\n"
            "## Validation\n- Run on uccle_churchill.\n"
        )
        lint_errs = GenericOmLinterMixin.lint_generic_mission_text(sim_bad, "docs/missions/011_plan_medium_lint_neg.md", bad_lint_txt)
        for frag in (
            "duplicate section(s): ['Contexte']", "canonical sections out of order", "empty section '## Objectif & Invariants'",
            "unresolved ellipsis placeholder line ('...')", "unresolved angle placeholder(s): ['<bad_placeholder>']",
            "missing source report on disk: 'data/batches/missing/final_report.md'", "excluded nano-sentinel(s) in '## Validation': ['uccle_churchill']",
        ):
            assert any(frag in e for e in lint_errs), f"Expected '{frag}' in {lint_errs}"
