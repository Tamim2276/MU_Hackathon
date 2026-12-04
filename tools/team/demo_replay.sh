#!/usr/bin/env bash
# Demo (14A-2, ET-53): the same action request twice, at the same time, through the load balancer.
# Expected: one effect (one execution), two records (202 first + 200 replay, `action_replayed` in history).
#
# Usage: tools/team/demo_replay.sh [INCIDENT_ID] [ACTION_ID]
#   BASE_URL  default http://localhost:8080 (nginx in front of api1 + api2); any API URL works.
#   With no ids, it takes the first EXECUTING incident and its approved plan's first action.
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8080}"
HDR=(-H "X-Actor: demo-sre" -H "X-Role: sre_oncall")
need() { command -v "$1" >/dev/null || { echo "needs $1" >&2; exit 2; }; }
need curl; need jq

INCIDENT="${1:-}"
if [[ -z "$INCIDENT" ]]; then
  INCIDENT=$(curl -fsS "${HDR[@]}" "$BASE_URL/incidents?status=EXECUTING" | jq -r '.[0].id // empty')
  [[ -n "$INCIDENT" ]] || { echo "no EXECUTING incident at $BASE_URL; approve a plan first" >&2; exit 1; }
fi
ACTION="${2:-}"
if [[ -z "$ACTION" ]]; then
  ACTION=$(curl -fsS "${HDR[@]}" "$BASE_URL/incidents/$INCIDENT/plans" |
    jq -r '[.[] | select(.status == "approved")] | last | .actions[0].id // empty')
  [[ -n "$ACTION" ]] || { echo "incident $INCIDENT has no approved plan" >&2; exit 1; }
fi
KEY="demo-replay-$(date +%s)-$RANDOM"
OUT=$(mktemp -d)
trap 'rm -rf "$OUT"' EXIT

echo "incident $INCIDENT, action $ACTION, Idempotency-Key $KEY, via $BASE_URL"
for n in 1 2; do  # both requests leave at the same moment
  curl -sS -o "$OUT/body$n" -D "$OUT/head$n" -w '%{http_code}' "${HDR[@]}" \
    -H "Idempotency-Key: $KEY" -H "Content-Type: application/json" \
    -d "{\"action_id\": \"$ACTION\"}" "$BASE_URL/incidents/$INCIDENT/actions" >"$OUT/code$n" &
done
wait

for n in 1 2; do
  instance=$(grep -i '^x-instance-id:' "$OUT/head$n" | tr -d '\r' | cut -d' ' -f2 || true)
  body=$(jq -c '{execution_id, status, error}' "$OUT/body$n" 2>/dev/null || head -c 200 "$OUT/body$n")
  echo "request $n -> $(cat "$OUT/code$n") ${instance:+(served by $instance) }$body"
done

codes=$(sort "$OUT/code1" "$OUT/code2" | tr '\n' ' ')
ids=$(jq -r '.execution_id' "$OUT/body1" "$OUT/body2" 2>/dev/null | sort -u | wc -l)
executions=$(curl -fsS "${HDR[@]}" "$BASE_URL/incidents/$INCIDENT/executions" |
  jq --arg k "$KEY" '[.[] | select(.idempotency_key == $k)] | length')
replays=$(curl -fsS "${HDR[@]}" "$BASE_URL/history/$INCIDENT" |
  jq --arg k "$KEY" '[.. | objects | select(.event_type? == "action_replayed")
                      | select((.payload.idempotency_key? // .idempotency_key?) == $k)] | length')

echo "status codes: $codes| execution ids returned: $ids | executions with this key: $executions | action_replayed: $replays"
if [[ "$codes" == "200 202 " && "$ids" == 1 && "$executions" == 1 && "$replays" -ge 1 ]]; then
  echo "PASS: one effect, two records"
else
  echo "FAIL: expected 202 + 200, one execution id, one execution, one replay record" >&2
  exit 1
fi
