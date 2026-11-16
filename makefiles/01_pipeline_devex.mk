# makefiles/01_pipeline_devex.mk
# VERSION ID: 05

etl:
	@echo "=================================================="
	@echo "🚀 RUNNING GEO ETL PIPELINE..."
	@echo "=================================================="
	@$(EXEC_PY) main.py

activate:
	@if [ -z "$(aliases)" ]; then echo "❌ Usage : make activate aliases=\"0-52\" [release=...] [dataset=...] [toi=...]"; exit 1; fi
	@CMD="python tools/toggle_aliases.py --aliases \"$(aliases)\""; \
	if [ -n "$(release)" ]; then CMD="$$CMD --release \"$(release)\""; fi; \
	if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
	if [ -n "$(dataset)" ]; then CMD="$$CMD --dataset \"$(dataset)\""; fi; \
	$(EXEC_SH) "$$CMD"

view:
	@if [ -n "$(h3)" ]; then \
		$(EXEC_SH) "python tools/qa_viewer.py --h3 \"$(h3)\""; \
	elif [ -n "$(geojson)" ]; then \
		$(EXEC_SH) "python tools/qa_viewer.py --geojson '$(subst ",\",$(geojson))'"; \
	else \
		echo "❌ Usage: make view h3=\"XXX\" or make view geojson='{...}'"; exit 1; \
	fi

night-audit:
	@echo "=================================================="
	@echo "🌙 RUNNING HEADLESS NIGHT AUDITOR (AGY CLI)..."
	@echo "=================================================="
	@$(EXEC_PY_HEADLESS) tools/night_auditor.py \
		$(if $(run),--run-dir "$(run)",) \
		$(if $(missions),--missions "$(missions)",) \
		$(if $(model),--model "$(model)",) \
		$(if $(effort),--effort "$(effort)",)

om-agy:
	@echo "=================================================="
	@echo "🤖 RUNNING HEADLESS OM ORCHESTRATOR (AGY CLI)..."
	@echo "=================================================="
	@$(EXEC_PY_HEADLESS) tools/run_om_agy.py \
		$(if $(file),--export-file "$(file)",) \
		$(if $(model),--model "$(model)",) \
		$(if $(effort),--effort "$(effort)",) \
		$(if $(s),--session "$(s)",) \
		$(if $(retries),--max-retries "$(retries)",) \
		$(if $(interactive),--interactive,) \
		$(if $(no_patch),--no-patch,)
