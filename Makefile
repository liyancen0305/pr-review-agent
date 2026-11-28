PYTHON ?= .venv/bin/python
MODE ?= dev
SCENARIO ?= normal
STAGE ?= P01
.PHONY: setup preflight demo check
setup:
	python3 -m venv .venv
	.venv/bin/python -m pip install -r requirements-dev.txt
preflight:
	PYTHONPATH=src $(PYTHON) -m review_agent.preflight --mode $(MODE) --scenario $(SCENARIO)
demo: preflight
check:
	PYTHONPATH=src $(PYTHON) -m pytest -q
	.venv/bin/ruff check src tools tests/unit
	.venv/bin/ruff format --check src tools tests/unit
