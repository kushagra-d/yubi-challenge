VENV := .venv
VENV_BIN := $(VENV)/bin
PY := $(VENV_BIN)/python
PIP := $(VENV_BIN)/pip
export PYTHONPATH := .

.PHONY: venv run api dashboard seed test test-cov benchmark lint clean docker-build docker-run

# Finds a working Python in [3.12, 3.14) -- deliberately NOT 3.14+. As of
# this writing, pinned native deps (pydantic-core via PyO3 0.22.x) have no
# prebuilt wheel for 3.14 and fail to build from source (PyO3 caps at 3.13),
# so picking whatever `python3` happens to resolve to is not safe: on a
# machine where Homebrew's `python3` is 3.14 (observed during this build),
# venv creation silently proceeds and then pip install fails deep in a Rust
# build. This probes PATH names first, then falls back to scanning pyenv's
# installed versions directly, since `python3.13` is not guaranteed to exist
# as a bare command even when that exact version is installed under pyenv.
venv:
	@if [ ! -d $(VENV) ]; then \
		PYBIN=""; \
		for c in python3.13 python3.12; do \
			if $$c --version >/dev/null 2>&1; then PYBIN=$$c; break; fi; \
		done; \
		if [ -z "$$PYBIN" ] && python3 --version >/dev/null 2>&1; then \
			OK=$$(python3 -c 'import sys; print(1 if (3,12) <= sys.version_info < (3,14) else 0)' 2>/dev/null); \
			if [ "$$OK" = "1" ]; then PYBIN=python3; fi; \
		fi; \
		if [ -z "$$PYBIN" ] && command -v pyenv >/dev/null 2>&1; then \
			for v in $$(pyenv versions --bare 2>/dev/null | grep -E '^3\.(12|13)\.' | sort -t. -k2,2nr -k3,3nr); do \
				CAND="$$(pyenv root)/versions/$$v/bin/python3"; \
				if [ -x "$$CAND" ]; then PYBIN="$$CAND"; break; fi; \
			done; \
		fi; \
		if [ -z "$$PYBIN" ]; then \
			echo "WARNING: no Python in [3.12, 3.14) found (checked python3.13, python3.12, python3, pyenv versions)."; \
			echo "Falling back to python3 -- this may fail building native dependencies on a newer Python."; \
			PYBIN=python3; \
		fi; \
		echo "Creating venv with $$PYBIN ($$($$PYBIN --version 2>&1))"; \
		$$PYBIN -m venv $(VENV); \
	fi
	@$(PIP) install -q --upgrade pip
	@$(PIP) install -q -r requirements.txt

seed: venv
	@$(PY) scripts/seed_demo_data.py --count 2000

run: venv seed
	@echo "Starting VoxSentinel API on http://localhost:8000 and dashboard on http://localhost:8501 ..."
	@( $(VENV_BIN)/uvicorn src.api.app:app --host 0.0.0.0 --port 8000 & echo $$! > .api.pid )
	@sleep 1
	@trap 'kill `cat .api.pid` 2>/dev/null; rm -f .api.pid' EXIT INT TERM; \
	$(VENV_BIN)/streamlit run src/dashboard/app.py --server.port 8501

api: venv
	@$(VENV_BIN)/uvicorn src.api.app:app --host 0.0.0.0 --port 8000 --reload

dashboard: venv
	@$(VENV_BIN)/streamlit run src/dashboard/app.py --server.port 8501

test: venv
	@$(PY) -m pytest tests/ -v

test-cov: venv
	@$(PY) -m pytest tests/ --cov=src --cov-report=term-missing

benchmark: venv
	@$(PY) scripts/run_benchmark.py --n 100000

clean:
	@rm -rf $(VENV) data/*.db data/*.db-journal .pytest_cache .hypothesis .coverage htmlcov .api.pid
	@find . -name "__pycache__" -not -path "./.git/*" -exec rm -rf {} + 2>/dev/null || true

docker-build:
	docker build -t voxsentinel .

docker-run:
	docker run --rm -p 8000:8000 -p 8501:8501 voxsentinel
