PYTHON ?= python3

.PHONY: preflight build up down logs graceful-test crash-test unit checksums

preflight:
	$(PYTHON) scripts/preflight.py

build:
	docker compose build

up:
	docker compose up -d --build --wait db api

down:
	docker compose --profile restore --profile tools down

logs:
	docker compose logs --tail=200 -f

graceful-test:
	$(PYTHON) scripts/run_scenario.py graceful

crash-test:
	$(PYTHON) scripts/run_scenario.py crash

unit:
	$(PYTHON) -m unittest discover -s tests -p 'test_*.py' -v

checksums:
	$(PYTHON) scripts/pg_checksums.py restored-db
