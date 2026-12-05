# personal make targets of Yeaser

.PHONY: evidence-scenarios
evidence-scenarios:  ## 14D-5: replay A-H (Part I + corrected), write docs/evidence/raw/scenarios-<ts>.json + .md
	cd backend && .venv/bin/python ../tools/team/evidence_scenarios.py

.PHONY: seed-proof
seed-proof:  ## regenerate seeds 7 and 42 + a renamed-ID copy, replay A-R on each, write docs/evidence/raw/seed-proof-<date>.md
	$(VENV)/python tools/fixtures_kit/seed_proof.py --seeds 7 42
