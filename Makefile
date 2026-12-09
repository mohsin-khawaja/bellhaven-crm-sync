.PHONY: install run history serve report test

install:
	python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt

run:      ## scrape + match + queue proposals (read-only against the CRM)
	.venv/bin/python -m bhsync run

history:  ## load the first production run's 29 decisions into the local ledger (once per clone)
	.venv/bin/python -m bhsync import-history

serve:    ## review app on http://127.0.0.1:5050
	.venv/bin/python -m bhsync serve

report:   ## print the review queue
	.venv/bin/python -m bhsync report

test:
	.venv/bin/python -m pytest -q
