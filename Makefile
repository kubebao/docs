HUGO ?= hugo
PYTHON ?= python3
PORT ?= 1313
BUILD = $(PYTHON) -B -m handbook --hugo "$(HUGO)" $(if $(filter 1,$(EDIT)),--edit)

.PHONY: docs-build docs-serve compatibility test check
docs-build:
	$(BUILD)

docs-serve:
	$(BUILD) --serve --port "$(PORT)"

compatibility:
	$(BUILD) --compare-pages

test:
	$(PYTHON) -B -m unittest discover -s tests -v

check: test compatibility
