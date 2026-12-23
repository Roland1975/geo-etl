# makefiles/02_publish.mk
# [BUILDER-PUB-04] [BUILDER-DEVEX-01] Autonomous public IP audit and one-way publish targets (100% EN)

.PHONY: audit-public publish-public

# Purpose: Audit dist/public/ IP, content, and relative link confinement without rsync
audit-public:
	@$(PYTHON) -m tools.publish_public --audit-only $(if $(src),--src-dir "$(src)",)

# Purpose: Audit IP confinement and rsync dist/public/ to isfyou-site (apply=0 dry-run default, apply=1 live)
publish-public:
	@$(PYTHON) -m tools.publish_public \
		$(if $(filter 1 true TRUE yes,$(apply)),--apply,--dry-run) \
		$(if $(src),--src-dir "$(src)",) \
		$(if $(dst),--dst-dir "$(dst)",)
