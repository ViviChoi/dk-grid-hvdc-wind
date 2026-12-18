PYTHON ?= .venv/bin/python
PYTEST ?= .venv/bin/pytest
STREAMLIT ?= .venv/bin/streamlit
UV ?= uv

.PHONY: install smoke probe test all app check-app-env

install:
	"$(UV)" pip install --python "$(PYTHON)" -r requirements.txt -r requirements-pipeline.txt
	"$(UV)" pip install --python "$(PYTHON)" --no-deps -e .

smoke:
	"$(PYTHON)" -m dk_grid.smoke_check --mode pypsa

probe:
	"$(PYTHON)" -m dk_grid.smoke_check --mode eds

test:
	"$(PYTEST)" -v

all:
	"$(PYTHON)" -m dk_grid.pipeline

app:
	"$(STREAMLIT)" run app/Home.py

check-app-env:
	@printf '%s\n' \
		"import re, sys" \
		"allowed = {'numpy', 'pandas', 'plotly', 'pyarrow', 'streamlit'}" \
		"pin_re = re.compile(r'([A-Za-z0-9_.-]+)==([0-9]+(?:\.[0-9]+)*)')" \
		"with open('requirements.txt', encoding='utf-8') as f:" \
		"    lines = [ln.strip() for ln in f if ln.strip() and not ln.strip().startswith('#')]" \
		"bad = [ln for ln in lines if ln.startswith('-') or not pin_re.fullmatch(ln)]" \
		"if bad:" \
		"    sys.exit(f'Invalid requirement lines: {bad}')" \
		"seen = {}" \
		"for ln in lines:" \
		"    m = pin_re.fullmatch(ln)" \
		"    pkg = m.group(1).lower()" \
		"    if pkg in seen:" \
		"        sys.exit(f'Duplicate package: {pkg}')" \
		"    seen[pkg] = m.group(2)" \
		"extra = sorted(set(seen) - allowed)" \
		"missing = sorted(allowed - set(seen))" \
		"if extra:" \
		"    sys.exit(f'Disallowed packages in requirements.txt: {extra}')" \
		"if missing:" \
		"    sys.exit(f'Missing required packages in requirements.txt: {missing}')" \
		"print('check-app-env OK:', ', '.join(f'{k}=={seen[k]}' for k in sorted(seen)))" \
		| "$(PYTHON)" -
