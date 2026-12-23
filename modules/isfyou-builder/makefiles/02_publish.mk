# makefiles/02_publish.mk
# [BUILDER-PUB-04] [BUILDER-DEVEX-01] Autonomous one-way public portal publish target (100% EN)

.PHONY: publish-public

# Purpose: Audit IP confinement and rsync dist/public/ to isfyou-site (apply=0 dry-run default, apply=1 live)
publish-public:
	@$(PYTHON) -m tools.publish_public \
		$(if $(filter 1 true TRUE yes,$(apply)),--apply,--dry-run) \
		$(if $(src),--src-dir "$(src)",) \
		$(if $(dst),--dst-dir "$(dst)",)
