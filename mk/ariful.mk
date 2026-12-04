# personal make targets of Ariful

# ---- A9: live telemetry (organiser stack + our Collector extensions) ----
# Grafana http://localhost:3001 · Prometheus :9090 · Loki :3100 · Tempo :3200 · Collector OTLP :4318
up-obs:            ## start Collector, Prometheus, Loki, Tempo, Grafana
	docker compose -f stack/docker-compose.yml up -d
down-obs:
	docker compose -f stack/docker-compose.yml down
stop-prometheus:   ## demo 14C-1: the live metrics path fails -> automatic failover banner
	docker compose -f stack/docker-compose.yml stop prometheus
start-prometheus:
	docker compose -f stack/docker-compose.yml start prometheus
collector-outage:  ## R7 fault: the Collector is down for 90 s
	bash stack/faults/collector_outage.sh 90
# usage: make replay-live SCENARIO=I RUN=RUN-0007
replay-live:
	python3 tools/team/replay_live.py $(SCENARIO) --run-id $(RUN) --shift-to-now
fixture-exporter:
	python3 tools/team/fixture_exporter.py $(SCENARIO) --run-id $(RUN)
# usage: make latency BASE=http://localhost:8080
latency:
	python3 tools/team/measure_latency.py --base $(or $(BASE),http://localhost:8080)
