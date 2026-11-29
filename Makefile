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
demo:
	PYTHONPATH=src $(PYTHON) -m review_agent.preflight --mode $(MODE) --scenario $(SCENARIO) --local-output
ifeq ($(MODE):$(SCENARIO),dev:normal)
	PYTHONPATH=src $(PYTHON) tools/p06_demo.py
endif
check:
	PYTHONPATH=src $(PYTHON) tools/check.py --stage $(STAGE)
case:
	PYTHONPATH=src $(PYTHON) tools/check.py --case $(CASE) --mode $(MODE)
runner-preflight:
	$(PYTHON) tools/runner_preflight.py

WRANGLER ?= npm exec --yes --package=node@22.22.0 --package=wrangler@4.169.0 -- wrangler
WRANGLER_CONFIG ?= wrangler.jsonc

.PHONY: worker-dry-run deploy
worker-dry-run:
	WRANGLER_SEND_METRICS=false $(WRANGLER) deploy --config "$(WRANGLER_CONFIG)" --dry-run --outdir .local/worker-build

deploy:
	@test -n "$$CLOUDFLARE_ACCOUNT_ID" && test -n "$$CLOUDFLARE_API_TOKEN" || { echo "Configure CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN in the operator environment."; exit 2; }
	@$(PYTHON) -c 'import json,sys,uuid; c=json.load(open(sys.argv[1])); assert uuid.UUID(c["d1_databases"][0]["database_id"]).int, "Configure the live D1 database ID"; assert json.loads(c["vars"]["INSTALLATION_REPOSITORIES"]), "Configure the scoped installation and repository IDs"' "$(WRANGLER_CONFIG)"
	WRANGLER_SEND_METRICS=false $(WRANGLER) d1 migrations apply DB --config "$(WRANGLER_CONFIG)" --remote
	WRANGLER_SEND_METRICS=false $(WRANGLER) deploy --config "$(WRANGLER_CONFIG)"

.PHONY: worker-local-config
worker-local-config:
	@mkdir -p .local
	@$(PYTHON) -c 'import json; from pathlib import Path; c=json.loads(Path("wrangler.jsonc").read_text()); c.pop("ai"); c["main"]="../"+c["main"]; c["d1_databases"][0]["migrations_dir"]="../migrations"; Path(".local/wrangler.local.json").write_text(json.dumps(c, indent=2)+"\n")'

.PHONY: evaluate
evaluate:
	PYTHONPATH=src $(PYTHON) tools/evaluate.py "$(SEAL)" --expectations "$(EXPECTATIONS)" --expected-digest "$(SEAL_DIGEST)"
