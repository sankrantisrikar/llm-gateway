PYTHON ?= $(shell command -v python3.13 || command -v python3)
PY := .venv/bin/python

.PHONY: demo test lint tables bench bench-simulation bench-http bench-routing mutants record clean

.venv/runtime: requirements.txt
	@$(PYTHON) -c 'import sys; sys.exit(sys.version_info < (3, 12))' || \
	  (echo "Python 3.12 or newer is needed. Try: make $(MAKECMDGOALS) PYTHON=python3.13"; exit 1)
	test -d .venv || $(PYTHON) -m venv .venv
	$(PY) -m pip install --quiet --disable-pip-version-check -r requirements.txt
	touch $@

.venv/dev: .venv/runtime requirements-dev.txt
	$(PY) -m pip install --quiet --disable-pip-version-check -r requirements-dev.txt
	$(PY) -m playwright install chromium
	touch $@

demo: .venv/runtime            ## the guided demo, on a free port
	$(PY) -m demo $(DEMO_ARGS)

test: .venv/dev                ## every test, including the browser
	$(PY) -m pytest -q

lint: .venv/dev                ## check only, changes nothing
	$(PY) -m ruff check .
	$(PY) scripts/tables.py --check

tables: .venv/runtime          ## rewrite the tables and the chart from results/
	$(PY) scripts/tables.py

bench-simulation: .venv/runtime  ## simulated time, about 4 minutes
	$(PY) -m bench.simulate

bench-http: .venv/runtime      ## real HTTP and real time, about 9 minutes
	$(PY) -m bench.over_http

bench-routing: .venv/runtime   ## two local models; needs LLAMA_SERVER and MODELS_DIR
	$(PY) -m bench.routing

bench: bench-simulation bench-http  ## both without a language model, then the tables
	$(PY) scripts/tables.py

mutants: .venv/dev             ## break 20 protections one at a time
	$(PY) scripts/mutation_check.py

record: .venv/dev              ## video, GIF, screenshots and replay from a real run
	$(PY) scripts/record_demo.py

clean:
	rm -rf .venv .pytest_cache .ruff_cache
