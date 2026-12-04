# personal make targets of Yeaser

.PHONY: evidence-scenarios
evidence-scenarios:  ## 14D-5: replay A-H (Part I + corrected), write docs/evidence/raw/scenarios-<ts>.json + .md
	cd backend && .venv/bin/python ../tools/team/evidence_scenarios.py
