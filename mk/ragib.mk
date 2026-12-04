# personal make targets of Ragib

.PHONY: demo-replay
demo-replay:      ## same action request twice, in parallel, through nginx (BASE_URL to override): one effect, two records
	tools/team/demo_replay.sh $(INCIDENT) $(ACTION)
