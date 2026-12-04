.PHONY: install run serve report test

install:
	python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt

run:      ## scrape + match + queue proposals (read-only against the CRM)
	.venv/bin/python -m bhsync run

serve:    ## review app on http://127.0.0.1:5000
	.venv/bin/python -m bhsync serve

report:   ## print the review queue
	.venv/bin/python -m bhsync report

test:
	.venv/bin/python -m pytest -q
