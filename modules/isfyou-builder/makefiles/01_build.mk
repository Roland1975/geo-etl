# makefiles/01_build.mk
# [BUILDER-BUILD-03] [BUILDER-DEVEX-01] Autonomous portal static build targets (100% EN)

.PHONY: build-public build-datarade build-all

# Purpose: Build the multi-page EN public site into data/isfyou-builder/dist/public/
build-public:
	@$(PYTHON) -m tools.build_portal --target public $(if $(filter 1 true TRUE yes,$(json)),--json,)

# Purpose: Build the Datarade editorial kit into data/isfyou-builder/dist/datarade/
build-datarade:
	@$(PYTHON) -m tools.build_portal --target datarade $(if $(filter 1 true TRUE yes,$(json)),--json,)

# Purpose: Build all active portal distributions into data/isfyou-builder/dist/
build-all:
	@$(PYTHON) -m tools.build_portal --target all $(if $(filter 1 true TRUE yes,$(json)),--json,)
