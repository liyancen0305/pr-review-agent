PYTHON ?= .venv/bin/python
MODE ?= dev
SCENARIO ?= normal
STAGE ?= P01
.PHONY: setup preflight demo check
setup:
	python3 -m venv .venv
	.venv/bin/python -m pip install -r requirements-dev.txt
	npm ci
preflight:
	PYTHONPATH=src $(PYTHON) -m review_agent.preflight --mode $(MODE) --scenario $(SCENARIO)
demo: preflight
check:
	PYTHONPATH=src $(PYTHON) tools/check.py --stage $(STAGE)
case:
	PYTHONPATH=src $(PYTHON) tools/check.py --case $(CASE) --mode $(MODE)
runner-preflight:
	$(PYTHON) tools/runner_preflight.py
