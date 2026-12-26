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
        assert len(generic_missions) >= 25, f"Expected >=25 generic missions in 001..049, found {len(generic_missions)}"
        ids = [mf.name[:3] for mf in generic_missions]
        assert len(ids) == len(set(ids)) and all(1 <= int(mid) <= 49 for mid in ids), f"Duplicate or out-of-range 001..049 IDs: {ids}"
        pat_001_049 = re.compile(r"^0(?:0[1-9]|[1-4][0-9])_(read|plan|write)_(high|medium)_[a-z0-9_]+\.md$")
        assert all(pat_001_049.match(mf.name) for mf in generic_missions), f"Non-canonical 001..049 names: {[mf.name for mf in generic_missions]}"
        by_id = {mf.name[:3]: mf.name for mf in generic_missions}
        assert by_id["001"] == "001_plan_high_synchronisation_missions_generiques.md" and by_id["002"] == "002_plan_medium_outillage_telemetrie_metriques_et_sondes.md" and by_id["006"] == "006_plan_medium_surface_cli_makefile_et_contrat_cqrs.md" and by_id["014"] == "014_plan_high_isolation_etancheite_monorepo.md" and by_id["018"] == "018_plan_medium_hygiene_dette_technique_et_fractales.md" and not any("_write_" in mf.name for mf in generic_missions)
        assert by_id["024"].startswith("024_read_") and by_id["025"] == "025_plan_high_quasi_e2e_cold_release_cycle.md"
        assert not any((root / p).exists() for p in ("docs/missions/018_plan_" + "medium_synchronisation_missions_generiques.md", "docs/missions/018_plan_" + "high_synchronisation_missions_generiques.md", "docs/missions/001_plan_" + "medium_hygiene_dette_technique_et_fractales.md", "docs/missions/006_write_" + "medium_surface_cli_makefile_et_contrat_cqrs.md", "docs/missions/014_" + "plan_high_resilience_memoire_duckdb_et_concurrence.md", "docs/missions/002_" + "plan_medium_performance_run_et_telemetrie.md"))
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(root) == []
        m_txts = {
            k: (root / "docs/missions" / fn).read_text(encoding="utf-8")
            for k, fn in (
                ("001", "001_plan_high_synchronisation_missions_generiques.md"), ("002", "002_plan_medium_outillage_telemetrie_metriques_et_sondes.md"),
                ("003", "003_plan_medium_alignement_ssot_ast_et_cfg.md"), ("006", "006_plan_medium_surface_cli_makefile_et_contrat_cqrs.md"),
                ("008", "008_plan_medium_regles_global_arc_socle_et_dags.md"), ("014", "014_plan_high_isolation_etancheite_monorepo.md"),
                ("016", "016_plan_medium_ergonomie_agents_outils_et_empreinte_tokens.md"), ("017", "017_plan_medium_sante_infra_et_frontieres_multi_dag.md"),
                ("018", "018_plan_medium_hygiene_dette_technique_et_fractales.md"), ("024", "024_read_medium_audit_couverture_et_fraicheur_guides.md"),
                ("025", "025_plan_high_quasi_e2e_cold_release_cycle.md"),
            )
        }
        assert all(tok in m_txts["018"] for tok in ("hebdomadaire", "bilan net négatif", "audit-dead-refs", "HANDS_OFF_INI", "collect_ini_hygiene_issues"))
        assert all(tok in m_txts["006"] for tok in ("READ_ONLY_PLAN", "om_plan", "auto_spawn_read_only_contract", "target=orchestrator")) and "Strangler Fig" not in m_txts["006"]
        assert all(tok in m_txts["003"] for tok in ("HANDS_OFF_INI", "collect_ini_hygiene_issues", "VALHALLA_CONCURRENCY", "mem_limit", "max_memory_global"))
        assert all(tok in m_txts["002"] for tok in ("tools/live_status.py", "make metrics-summary", "make metrics-matrix", "make metrics-forecast", "make cockpit", "make capsule-inspect", "make sql-probe", "contract_telemetry.yaml", "contract_metrics_registry.yaml", "025_plan_high_quasi_e2e_cold_release_cycle.md", "Phase 5", "core/sql/", "GLOBAL-ARC-31", "DEVEX_ONLY"))
        assert all(tok in m_txts["017"] for tok in ("HANDS_OFF_INI", "make cockpit", "mixin_cockpit_e2e_indexer.py", "VALHALLA_CONCURRENCY", "mem_limit", "max_memory_global"))
        for mid in ("016", "001"):
            assert all(tok in m_txts[mid] for tok in ("AGENTS.md", "config/agent_harness_contract.yaml"))
        assert all(tok in m_txts["014"] for tok in ("READ_ONLY_PLAN", "om_plan", "GLOBAL-ARC-31", "TOOL-DEVEX-07", "REG-EXP-04", "forbidden_git_prefixes", "test_GLOBAL_ARC_31_monorepo_modules_isolation.py", "test_GLOBAL_ARC_31_monorepo_orchestrator_isolation.py", "docker-compose.yml", "mixin_exp_sandbox_docker.py", "geo-sandbox", "makefiles/05_batch.mk", "025_plan_high_quasi_e2e_cold_release_cycle.md", "Phase 5", "002_plan_medium_outillage_telemetrie_metriques_et_sondes.md", "001..007_*.md", "DEVEX_ONLY"))
        assert all("014_plan_high_isolation_etancheite_monorepo.md" in m_txts[mid] for mid in ("002", "008", "017", "024")) and "001..007_*.md" in m_txts["024"]
        assert all(tok in m_txts["001"] for tok in ("om_targets=", 'om_targets="all"', 'om_targets="001"', "002..049", "002..007", "geo-etl", "orchestrator", "modules/isfyou-builder", "1 lot = 1 cible", "0[0-4][0-9]_*.md", "025", "timeout=50400", "NO-GO", "14 000 B", "HANDS_OFF_INI", "make cockpit", "data/pins/v*/release.json", "modules/isfyou-builder/docs/missions/001..007_*.md", "orchestrator/docs/missions/001..007_*.md", "014_plan_high_isolation_etancheite_monorepo.md", "018_plan_medium_hygiene_dette_technique_et_fractales.md", "GLOBAL-ARC-31", "workspace_targets", "forbidden_git_prefixes", "050..999", "vX.XX.YY", "origin_dag", "change_reason", "catalog_version=", "make common-export", "make ssot-publish", "make status", "tools/live_status.py", "mission_path_drift_at_dequeue", "(e)", "Phase 5"))
        om001_auto_exclude_re = re.compile(r"auto-exclu\w*[^\n]*001[^\n]*002\.\.049|001[^\n]*auto-exclu\w*[^\n]*002\.\.049", re.IGNORECASE)
        assert om001_auto_exclude_re.search("auto-exclut la mission appelante 001 pour auditer 002..049") is not None
        assert om001_auto_exclude_re.search("001 est auto-exclue par défaut sur 002..049") is not None
        assert om001_auto_exclude_re.search("audit complet 001..049 sans exclusion") is None
        assert om001_auto_exclude_re.search(m_txts["001"]) is not None, "[GLOBAL-ARC-30] OM 001 missing auto-exclusion rule for caller 001 -> 002..049"
        assert "25/25" not in m_txts["001"] and "001..025" not in m_txts["001"] and "`001`..`025`" not in m_txts["001"] and "non câblé" not in m_txts["001"]
        assert all(tok in m_txts["025"] for tok in ("0..5", "infra_0_30_run_id", "Phase 5", "DEVEX_ONLY", "requires_etl_replay: false", "COMMIT_SHA=NO_CHANGES", "Pareto", "make metrics-summary", "make metrics-matrix", "telemetry_heartbeats.parquet", "telemetry_events.parquet", "etl_ram_mb", "valhalla1_ram_mb", "valhalla2_ram_mb", "V_Imb", "rate_req_s", "[WARN-TMP-DIR-GROWTH]", "make sql-probe", "h3_res6_v3"))
        assert len(OM_CANONICAL_SECTIONS) == 6
        for mf in generic_missions:
            m_txt = mf.read_text(encoding="utf-8"); m_lines = m_txt.splitlines()
            assert "docs/v${VERSION}/" not in m_txt and "docs/v1." not in m_txt, f"Legacy docs path in {mf.name}"
            assert len(m_lines) >= 4 and OM_TEMPLATE_MARKER_RE.match(m_lines[3].strip()) is not None, f"Missing L4 OM_TEMPLATE in {mf.name}"
            assert GenericOmLinterMixin.lint_generic_mission_text(root, mf.relative_to(root).as_posix(), m_txt) == [], f"Strict generic OM lint failed on {mf.name}"

        # 2) Isolated positive fixture (READ_ONLY_PLAN + WRITE_COMMIT + valid guide layout)
        sim_ok = self.tmp_path / "sim_ok"
        for d in ("docs/missions", "docs/guides/infra", "docs/guides/devex_batch", "core"):
            (sim_ok / d).mkdir(parents=True)
        min_sec = "## Contexte\n- Ctx.\n\n## Faits & Mesures\n- Facts.\n\n## Rapports Sources\n- N/A\n\n## Objectif & Invariants\n- Obj.\n\n## Pistes d'Exploration\n- Explore.\n\n## Validation\n- Check.\n<!-- >>> [TARGET_RUNS_START] -->\n<!-- <<< [TARGET_RUNS_END] -->\n"
        for rel, body in (
            ("Makefile", "check-q:\n\techo ok\netl:\n\techo etl\niso-activate:\n\techo ok\netl-activate: iso-activate\n"),
            ("core/engine.py", "# core/engine.py\n"),
            ("docs/guides/infra/valid_guide.md", "# docs/guides/infra/valid_guide.md\nValid guide (exempt from generic-mission-only stale regex: 001..024, 24/24).\n"),
            ("docs/guides/devex_batch/valid_guide.md", "# docs/guides/devex_batch/valid_guide.md\nValid devex_batch guide (2x14, pillars_memory_limit_gb=44, telemetry_heartbeats.parquet 33).\n"),
            (
                "docs/missions/001_plan_medium_valid.md",
                "# docs/missions/001_plan_medium_valid.md\n# Mission 001 [READ_ONLY_PLAN] — Valid Read-Only Plan Mission\n"
                "<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: om_plan -->\n\n"
                "## Contexte\n- Use `docs/ssot/`, `overture_v3`, `EPSG:3035`, `core/engine.py`, `max_stored_tt_sec = 32000`, `42x1200` and `docs/guides/infra/valid_guide.md`.\n\n"
                "## Faits & Mesures\n- Baseline checks verified.\n\n## Rapports Sources\n- N/A\n\n"
                "## Objectif & Invariants\n- Keep SSOT coherent.\n\n## Pistes d'Exploration\n- Inspect `core/engine.py`.\n\n"
                "## Validation\n- Run `make check-q`.\n\n## Runs Cibles\n<!-- >>> [TARGET_RUNS_START] -->\n<!-- <<< [TARGET_RUNS_END] -->\n",
            ),
            (
                "docs/missions/006_write_medium_valid.md",
                "# docs/missions/006_write_medium_valid.md\n# Mission 006 [WRITE_COMMIT] — Valid Write Mission\n"
                "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: om_write -->\n\n"
                "## Contexte\n- Use `docs/ssot/`, `overture_v3`, `EPSG:3035` and `core/engine.py`.\n\n"
                "## Faits & Mesures\n- Baseline write checks verified.\n\n## Rapports Sources\n- N/A\n\n"
                "## Objectif & Invariants\n- Keep CLI surface aligned.\n\n"
                "## Pistes d'Exploration\n- Use `make iso-activate` (alias silencieux: `make etl-activate`) and `core/engine.py`.\n\n"
                "## Validation\n- Run `make etl`.\n\n## Runs Cibles\n<!-- >>> [TARGET_RUNS_START] -->\n<!-- <<< [TARGET_RUNS_END] -->\n",
            ),
        ):
            (sim_ok / rel).write_text(body, encoding="utf-8")
        for fn, mid, mode, mut, tpl in (("002_read_medium_valid.md", "002", "READ_ONLY", "FORBIDDEN", "om_read"), ("003_plan_high_valid.md", "003", "READ_ONLY_PLAN", "FORBIDDEN", "om_plan")):
            (sim_ok / f"docs/missions/{fn}").write_text(f"# docs/missions/{fn}\n# Mission {mid} [{mode}] — Valid Structured\n<!-- MODE: {mode} | MUTATIONS: {mut} | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: {tpl} -->\n\n{min_sec}", encoding="utf-8")
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(sim_ok) == []

        # 3) Isolated negative fixture covering every Fail-Fast rejection category
        sim_bad = self.tmp_path / "sim_bad"
        for d in ("docs/missions", "docs/guides/bad_cat", "docs/guides/infra/sub"):
            (sim_bad / d).mkdir(parents=True)
        banned_crs_be, banned_crs_wgs = "EPSG:" + "3812", "EPSG:" + "4326"
        banned_rb1, banned_rb2 = "GEO_SANDBOX_" + "TEST_GUIDE.md", "AGY_BATCH_" + "DEBUGGING_AND_RECOVERY.md"
        t_mark = "<!-- >>> [TARGET_RUNS_START] -->\n<!-- <<< [TARGET_RUNS_END] -->\n"
        for rel, body in (
            ("Makefile", "check-q:\n\techo ok\niso-activate:\n\techo ok\netl-activate: iso-activate\n"),
            ("docs/missions/001_bad_l1_l2_l3.md", "# wrong/path/001_bad_l1_l2_l3.md\n# Mission 002 [READ_ONLY_PLAN] — Wrong Mission ID\n<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: CODE_SPECS_TESTS_AND_REPORT -->\nBody without target runs markers.\n"),
            ("docs/missions/002_bad_mode_mismatch.md", f"# docs/missions/002_bad_mode_mismatch.md\n# Mission 002 [READ_ONLY_PLAN] — Mode vs Mutations Mismatch\n<!-- MODE: READ_ONLY_PLAN | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n{t_mark}"),
            ("docs/missions/003_bad_mode_cross.md", f"# docs/missions/003_bad_mode_cross.md\n# Mission 003 [WRITE_COMMIT] — Cross Mode Mismatch\n<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n{t_mark}"),
            (
                "docs/missions/004_bad_content.md",
                f"# docs/missions/004_bad_content.md\n# Mission 004 [READ_ONLY_PLAN] — Forbidden Content Violations\n<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n{t_mark}"
                "Paths: docs/v1.62/yaml/ and v1.61.\nLegacy INIs: 00_global.ini, 01_global_routing_cube.ini.\n"
                f"Purged refs: tools/build_datalake.py, `make datalake-status`, data/datalake/, datalake_v1, `make update-paths`, data/exports/active, docs/business_sql/, docs/portal/routes/, {banned_rb1}, {banned_rb2}.\n"
                f"Banned CRS: {banned_crs_be} and {banned_crs_wgs}.\nGhost target: `make ghost-target`.\n"
                "Legacy CLI: `make activate aliases=0-100`.\nDangling paths: core/ghost_missing_module.py, docs/guides/infra/ghost_guide.md.\n"
                "Obsolete mission counters: 0 NEAR, TEST<=212L, `90` specs, `17` specs `TOOL_*.yaml`, 28 500 B, 32 000 B, `238` fichiers `test_*.py`.\n"
                "Stale generic constants: 2x12, pillars_memory_limit_gb=32, 001..024, 24/24, `telemetry_heartbeats.parquet` (`29` col.).\n",
            ),
            ("docs/missions/005_bad_etl_activate.md", f'# docs/missions/005_bad_etl_activate.md\n# Mission 005 [READ_ONLY_PLAN] — Legacy etl-activate Violation\n<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n{t_mark}Legacy CLI: `make etl-activate stages="0-100"`.\n'),
            ("docs/missions/006_bad_sections_and_l4.md", f"# docs/missions/006_bad_sections_and_l4.md\n# Mission 006 [READ_ONLY_PLAN] — Missing L4 And Sections\n<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n## Contexte\n- TODO complete missing sections.\n{t_mark}"),
            ("docs/missions/007_bad_tpl_mismatch.md", f"# docs/missions/007_bad_tpl_mismatch.md\n# Mission 007 [READ_ONLY_PLAN] — Template Mismatch\n<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: om_write -->\n\n{min_sec}"),
            ("docs/guides/01_bad_counts.md", "# docs/guides/01_bad_counts.md\nObsolete counts: 14 étapes ISO, 14 stages ISO, 19 stages ISO, 19 étapes ISO, 21 dossiers SQL, `14` étapes ISO, `19` stages ISO, `21` dossiers SQL, 0 NEAR, TEST<=212L, `90` specs, `17` specs `TOOL_*.yaml`, 28 500 B, 32 000 B, `238` fichiers `test_*.py`.\n"),
        ):
            (sim_bad / rel).write_text(body, encoding="utf-8")
        for fn, mid, mode, tpl in (
            ("008_plan_ultra_bad_tier.md", "008", "READ_ONLY_PLAN", "om_plan"), ("009_read_medium_mode_mismatch.md", "009", "READ_ONLY_PLAN", "om_plan"),
            ("010_plan_medium_dup_a.md", "010", "READ_ONLY_PLAN", "om_plan"), ("010_plan_high_dup_b.md", "010", "READ_ONLY_PLAN", "om_plan"),
        ):
            (sim_bad / f"docs/missions/{fn}").write_text(f"# docs/missions/{fn}\n# Mission {mid} [{mode}] — Bad Structured\n<!-- MODE: {mode} | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: {tpl} -->\n\n{min_sec}", encoding="utf-8")
        for gp in ("docs/guides/bad_cat/foo.md", "docs/guides/infra/BadCase.md", "docs/guides/infra/01_prefixed.md", "docs/guides/infra/sub/deep.md"):
            (sim_bad / gp).write_text(f"# {gp}\n", encoding="utf-8")
        errs = DocCoherenceAuditorMixin.collect_doc_coherence_issues(sim_bad)
        obs_cnt = ("0 NEAR", "TEST<=212L", "`90` specs", "`17` specs `TOOL", "28 500 B", "32 000 B", "`238` fichiers `test_*.py")
        expected_fragments = (
            *(f"001_bad_l1_l2_l3.md: {m}" for m in ("invalid L1 fractal header", "invalid L2 mission header", "invalid L3 mode comment", "invalid structured generic mission filename", "missing or malformed TARGET_RUNS markers")),
            "002_bad_mode_mismatch.md: inconsistent header mode/mutations", "003_bad_mode_cross.md: inconsistent header mode/mutations",
            *(f"004_bad_content.md: {m}" for m in ("hardcoded version 'docs/v1.62/'", "hardcoded version 'v1.61'", "legacy INI filename '00_global.ini'", "legacy INI filename '01_global_routing_cube.ini'", f"banned CRS '{banned_crs_be}'", f"banned CRS '{banned_crs_wgs}'", "legacy 'make activate'/'make etl-activate' or 'aliases=' CLI syntax", "unknown Makefile target 'make ghost-target'", "dangling file path 'core/ghost_missing_module.py'", "dangling file path 'docs/guides/infra/ghost_guide.md'")),
            *(f"004_bad_content.md: purged tool/reference '{r}'" for r in ("tools/build_datalake.py", "make datalake-status", "data/datalake/", "datalake_v1", "make update-paths", "data/exports/active", "docs/business_sql/", "docs/portal/routes/", banned_rb1, banned_rb2)),
            *(f"004_bad_content.md: obsolete counter '{c}'" for c in obs_cnt),
            *(f"004_bad_content.md: stale generic mission constant '{c}'" for c in ("2x12", "pillars_memory_limit_gb=32", "001..024", "24/24", "telemetry_heartbeats.parquet` (`29")),
            "005_bad_etl_activate.md: legacy 'make activate'/'make etl-activate' or 'aliases=' CLI syntax",
            *(f"006_bad_sections_and_l4.md: {m}" for m in ("missing or invalid L4 OM_TEMPLATE marker", "missing required section(s):", "unresolved placeholder keyword(s): ['TODO']")),
            "007_bad_tpl_mismatch.md: inconsistent OM_TEMPLATE 'om_write' for mode 'READ_ONLY_PLAN'",
            "008_plan_ultra_bad_tier.md: invalid structured generic mission filename",
            "009_read_medium_mode_mismatch.md: inconsistent filename mode prefix 'read' vs L3 MODE 'READ_ONLY_PLAN'",
            "010_plan_medium_dup_a.md: duplicate generic mission ID '010'",
            *(f"01_bad_counts.md: obsolete counter '{c}'" for c in ("14 étapes ISO", "14 stages ISO", "19 stages ISO", "19 étapes ISO", "21 dossiers SQL", "`14` étapes ISO", "`19` stages ISO", "`21` dossiers SQL", *obs_cnt)),
            "docs/guides/01_bad_counts.md: flat file forbidden in docs/guides/", "docs/guides/bad_cat: invalid guide category 'bad_cat'",
            "docs/guides/infra/BadCase.md: invalid guide filename 'BadCase.md'", "docs/guides/infra/01_prefixed.md: invalid guide filename '01_prefixed.md'",
            "docs/guides/infra/sub: nested subdirectory forbidden under docs/guides/infra/",
        )
        for frag in expected_fragments:
            assert any(frag in e for e in errs), f"Expected '{frag}' in {errs}"

        # 4) Strict exemption for one-shot missions (050..999) and docs/missions/_archive/
        sim_exempt = self.tmp_path / "sim_exempt"
        (sim_exempt / "docs/missions/_archive").mkdir(parents=True)
        (sim_exempt / "Makefile").write_text("check-q:\n\techo ok\n", encoding="utf-8")
        dirty_payload = f"# invalid header\nv1.62 00_global.ini tools/build_datalake.py {banned_crs_be} `make datalake-status` data/exports/active docs/business_sql/ docs/portal/routes/\n"
        for rel in ("docs/missions/050_oneshot_exempt.md", "docs/missions/237_oneshot_exempt.md", "docs/missions/_archive/001_archived_exempt.md"):
            (sim_exempt / rel).write_text(dirty_payload, encoding="utf-8")
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(sim_exempt) == []

        # 5) Direct negative unit assertions on GenericOmLinterMixin.lint_generic_mission_text
        bad_lint_txt = (
            "# docs/missions/011_plan_medium_lint_neg.md\n# Mission 011 [READ_ONLY_PLAN] — Direct Linter Negatives\n"
            "<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: om_plan -->\n\n"
            "## Faits & Mesures\n- Out of order.\n\n## Contexte\n- See <bad_placeholder> and <new_run_id>.\n- ...\n\n"
            "## Contexte\n- Duplicate section.\n\n## Rapports Sources\n- `data/batches/missing/final_report.md`\n\n"
            "## Objectif & Invariants\n<!-- comment only -->\n\n## Pistes d'Exploration\n- Probe.\n\n## Validation\n- Run on uccle_churchill.\n"
        )
        lint_errs = GenericOmLinterMixin.lint_generic_mission_text(sim_bad, "docs/missions/011_plan_medium_lint_neg.md", bad_lint_txt)
        for frag in (
            "duplicate section(s): ['Contexte']", "canonical sections out of order", "empty section '## Objectif & Invariants'",
            "unresolved ellipsis placeholder line ('...')", "unresolved angle placeholder(s): ['<bad_placeholder>']",
            "missing source report on disk: 'data/batches/missing/final_report.md'", "excluded nano-sentinel(s) in '## Validation': ['uccle_churchill']",
        ):
            assert any(frag in e for e in lint_errs), f"Expected '{frag}' in {lint_errs}"
