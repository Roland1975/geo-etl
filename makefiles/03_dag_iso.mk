# makefiles/03_dag_iso.mk

.PHONY: etl-activate etl toi-select check-footprint view

etl:
	@echo "=================================================="
	@echo "🚀 RUNNING GEO ETL PIPELINE..."
	@echo "=================================================="
	@$(EXEC_PY) main.py $(if $(dag),--dag "$(dag)",)

etl-activate:
	@STAGES="$(if $(stages),$(stages),$(aliases))"; \
	if [ -z "$$STAGES" ]; then echo "❌ Usage : make etl-activate stages=\"0-52\" [dag=iso] [release=...] [dataset=...] [toi=...] [profile=...]"; exit 1; fi; \
	CMD="python tools/toggle_aliases.py --stages \"$$STAGES\""; \
	if [ -n "$(dag)" ]; then CMD="$$CMD --dag \"$(dag)\""; fi; \
	if [ -n "$(release)" ]; then CMD="$$CMD --release \"$(release)\""; fi; \
	if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
	if [ -n "$(dataset)" ]; then CMD="$$CMD --dataset \"$(dataset)\""; fi; \
	if [ -n "$(profile)" ]; then CMD="$$CMD --gtfs-profile \"$(profile)\""; fi; \
	$(EXEC_SH) "$$CMD"

activate: etl-activate

toi-select:
	@if [ -z "$(toi)" ]; then echo "❌ Usage : make toi-select toi=<slug> [countries=BE,LU] [dataset=...] [apply=1]"; exit 1; fi
	@$(EXEC_PY) tools/toi_country_selector.py --toi "$(toi)" \
		$(if $(countries),--countries "$(countries)",) \
		$(if $(dataset),--dataset "$(dataset)",) \
		$(if $(filter 1 true TRUE yes,$(apply)),--apply,)

check-footprint:
	@$(EXEC_PY) tools/toi_country_selector.py --check-footprint $(if $(toi),--toi "$(toi)",)

view:
	@if [ -n "$(h3)" ]; then \
		$(EXEC_SH) "python tools/qa_viewer.py --h3 \"$(h3)\""; \
	elif [ -n "$(geojson)" ]; then \
		$(EXEC_SH) "python tools/qa_viewer.py --geojson '$(subst ",\",$(geojson))'"; \
	else \
		echo "❌ Usage: make view h3=\"XXX\" or make view geojson='{...}'"; exit 1; \
	fi
