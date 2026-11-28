# makefiles/03_dag_iso.mk

.PHONY: etl-activate etl toi-select check-footprint view

# Purpose: Run the active GEO-ETL pipeline (default ISO DAG, or explicit dag=iso|infra|overture)
# Examples:
#   make etl
#   make etl dag=iso
etl:
	@echo "=================================================="
	@echo "🚀 RUNNING GEO ETL PIPELINE..."
	@echo "=================================================="
	@$(EXEC_PY) main.py $(if $(dag),--dag "$(dag)",)

# Purpose: Generate dynamic ISO override.ini for selected stages, TOI, release, dataset, profile, and lineage pinning
# Examples:
#   make etl-activate stages="0-100" release=2026-10-21.0 dataset=brussels toi=brussels
#   make etl-activate stages="35-52" toi=uccle_churchill dataset=uccle_churchill
#   make etl-activate stages="0-100" baseline_run=ISO_20261127T204636_2026-10-21.0_brussels_brussels
etl-activate:
	@STAGES="$(if $(stages),$(stages),$(aliases))"; \
	if [ -z "$$STAGES" ]; then echo "❌ Usage: make etl-activate stages=\"0-52\" [dag=iso] [release=...] [dataset=...] [toi=...] [profile=...] [baseline_run=...] [graph_hash=...] [res6_scope=...]"; exit 1; fi; \
	CMD="python tools/toggle_aliases.py --stages \"$$STAGES\""; \
	if [ -n "$(dag)" ]; then CMD="$$CMD --dag \"$(dag)\""; fi; \
	if [ -n "$(release)" ]; then CMD="$$CMD --release \"$(release)\""; fi; \
	if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
	if [ -n "$(dataset)" ]; then CMD="$$CMD --dataset \"$(dataset)\""; fi; \
	if [ -n "$(profile)" ]; then CMD="$$CMD --gtfs-profile \"$(profile)\""; fi; \
	if [ -n "$(baseline_run)" ]; then CMD="$$CMD --baseline-run \"$(baseline_run)\""; fi; \
	if [ -n "$(graph_hash)" ]; then CMD="$$CMD --graph-hash \"$(graph_hash)\""; fi; \
	if [ -n "$(res6_scope)" ]; then CMD="$$CMD --res6-scope \"$(res6_scope)\""; fi; \
	$(EXEC_SH) "$$CMD"

activate: etl-activate

# Purpose: Detect intersecting countries for a TOI and arbitrate the k<->k SSOT CSV cascade
# Examples:
#   make toi-select toi=brussels
#   make toi-select toi=arlon_luxembourg countries=BE,LU apply=1
toi-select:
	@if [ -z "$(toi)" ]; then echo "❌ Usage: make toi-select toi=<slug> [countries=BE,LU] [dataset=...] [apply=1]"; exit 1; fi
	@$(EXEC_PY) tools/toi_country_selector.py --toi "$(toi)" \
		$(if $(countries),--countries "$(countries)",) \
		$(if $(dataset),--dataset "$(dataset)",) \
		$(if $(filter 1 true TRUE yes,$(apply)),--apply,)

# Purpose: Verify I1..I9 SSOT CSV footprint and k<->k country, PBF, and GTFS bijection
# Examples:
#   make check-footprint
#   make check-footprint toi=brussels
check-footprint:
	@$(EXEC_PY) tools/toi_country_selector.py --check-footprint $(if $(toi),--toi "$(toi)",)

# Purpose: Launch the QA GeoJSON visual debugger CLI for an H3 cell or GeoJSON payload
# Examples:
#   make view h3="8c1fa4b0542c3ff"
#   make view geojson='{"type":"Point","coordinates":[4.35,50.85]}'
view:
	@if [ -n "$(h3)" ]; then \
		$(EXEC_SH) "python tools/qa_viewer.py --h3 \"$(h3)\""; \
	elif [ -n "$(geojson)" ]; then \
		$(EXEC_SH) "python tools/qa_viewer.py --geojson '$(subst ",\",$(geojson))'"; \
	else \
		echo "❌ Usage: make view h3=\"XXX\" or make view geojson='{...}'"; exit 1; \
	fi
