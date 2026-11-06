# makefiles/03_qa_release.mk
# VERSION ID: 11

session:
	@if [ -z "$(id)" ]; then echo "❌ Usage : make session id=7cf02118314001d7"; exit 1; fi
	@$(EXEC_PY) tools/run_patches.py --set-session "$(id)"

patch:
	@$(EXEC_PY) tools/run_patches.py $(if $(bundle),--bundle "$(bundle)",) $(if $(s),--session "$(s)",)

rollback:
	@$(EXEC_PY) tools/run_patches.py --rollback $(if $(bundle),--bundle "$(bundle)",) $(if $(s),--session "$(s)",)

check-q:
	@$(EXEC_PY) tools/run_patches.py --check-q $(if $(s),--session "$(s)",)

export-delta export_delta:
	@$(EXEC_PY) tools/run_patches.py --export-delta $(if $(s),--session "$(s)",)

audit-workspace:
	@echo "=================================================="
	@echo "🔍 [GLOBAL-ARC-31] AUDITING WORKSPACE INTEGRITY..."
	@echo "=================================================="
	@$(EXEC_PY) tools/audit_workspace.py $(if $(clean),--clean,)

audit-fractal audit_fractal:
	@echo "=================================================="
	@echo "📐 [GLOBAL-ARC-31] AUDITING FRACTAL LINE CEILINGS..."
	@echo "=================================================="
	@$(EXEC_PY) tools/audit_fractal.py \
		$(if $(prod),--prod "$(prod)",) \
		$(if $(sql),--sql "$(sql)",) \
		$(if $(tool),--tool "$(tool)",) \
		$(if $(test),--test "$(test)",) \
		$(if $(ini),--ini "$(ini)",) \
		$(if $(all),--all,)

test:
	@echo "=================================================="
	@echo "🔍 [GLOBAL-ARC-31] AUDITING WORKSPACE INTEGRITY..."
	@$(EXEC_PY) tools/audit_workspace.py
	@echo "🔍 [GLOBAL-ARC-24] RUNNING MYPY STATIC ANALYSIS..."
	@$(EXEC_PY) -m mypy config core executors tests tools main.py
	@echo "🧪 RUNNING PYTEST TEST SUITE..."
	@if [ -n "$(k)" ]; then \
		echo "🎯 Filtrage sur le mot-clé : $(k)"; \
		$(EXEC_PY) -m pytest -p no:sugar -q --tb=short --no-header tests/ -k "$(k)"; \
	else \
		$(EXEC_PY) -m pytest -p no:sugar -q --tb=short --no-header tests/; \
	fi

doc:
	@if [ -z "$(v)" ] || [ -z "$(r)" ]; then echo "❌ Usage : make doc v=vX.XX r=data/runs/ISO_XXXXXX"; exit 1; fi
	@$(EXEC_PY) tools/generate_docs.py $(v) --run-dir $(r)

export:
	@if [ -z "$(v)" ]; then echo "❌ Usage : make export v=vX.XX [yaml=1] [all=1] [inc=\"file1,dir/*\"] [excl=\"file1,dir/*\"]"; exit 1; fi
	@CMD="chmod +x tools/export_codebase.py && python tools/export_codebase.py $(v)"; \
	if [ -n "$(yaml)" ]; then CMD="$$CMD --include-yaml"; fi; \
	if [ -n "$(all)" ]; then CMD="$$CMD --all"; fi; \
	if [ -n "$(inc)" ]; then CMD="$$CMD --inc \"$(inc)\""; fi; \
	if [ -n "$(excl)" ]; then CMD="$$CMD --excl \"$(excl)\""; fi; \
	$(EXEC_SH) "$$CMD"

export_validate export_validation:
	@echo "=================================================="
	@echo "📋 EXPORTING RUN VALIDATION BUNDLE..."
	@echo "=================================================="
	@CMD="python tools/export_validate.py"; \
	if [ -n "$(run)" ]; then CMD="$$CMD --run \"$(run)\""; fi; \
	if [ -n "$(incl)" ]; then CMD="$$CMD --incl \"$(incl)\""; fi; \
	$(EXEC_SH) "$$CMD"

release:
	@if [ -z "$(m)" ]; then echo "❌ Usage : make release m=\"feat: message\" [v=vX.XX]"; exit 1; fi
	@$(EXEC_SH) "chmod +x tools/release.sh && ./tools/release.sh \"$(m)\" \"$(v)\""

clean:
	@echo "=================================================="
	@echo "🧹 CLEANING CACHES AND ARTIFACTS..."
	@echo "=================================================="
	rm -rf .mypy_cache .pytest_cache
	find . -type d -name "__pycache__" -exec rm -rf {} +
	@echo "✅ Environment cleaned."

update_paths:
	@if [ -z "$(v)" ]; then echo "❌ Error: Variable 'v' (version) is required."; exit 1; fi
	@if [ ! -d "docs/$(v)" ]; then echo "❌ Error: Directory docs/$(v) does not exist."; exit 1; fi
	@echo "🔄 UPDATING PATHS TO docs/$(v)/"
	@$(EXEC_SH) "find docs/$(v) -type f -name '*.yaml' -exec sed -i -E 's|docs/v[0-9]+\.[0-9]+[a-z]?|docs/$(v)|g' {} + && find docs/$(v) -type f -name '*.txt' -exec sed -i -E 's|docs/v[0-9]+\.[0-9]+[a-z]?|docs/$(v)|g' {} +"
	@echo "✅ Files successfully updated in docs/$(v)/"
