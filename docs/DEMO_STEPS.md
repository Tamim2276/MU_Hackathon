# Demo steps — Ragib (CP2)

Short and simple. Do the steps in order.

---

## Part 0 — Get ready (before the judges come)

### 0.1 Is everything running?

Open this in the browser: **http://localhost:3000**

- The page opens → good, go to 0.2.
- The page does not open → start the four services. One terminal each, from the `MU_Hackathon` folder:

```bash
make db-up
```
```bash
make api
```
```bash
make worker
```
```bash
PATH=/home/ragib/.nvm/versions/node/v24.15.0/bin:$PATH API_PROXY_TARGET=http://localhost:8000 make fe
```

Do not type in these terminals after that. Do not close them.

### 0.2 Pick your role

Top right of the page: choose **SRE on call**.

### 0.3 Start scenario A (fresh)

1. Click **Scenarios**.
2. Choose **A**, reading **corrected**.
3. Click **Replay**.

### 0.4 Start scenario G

Same as 0.3, but choose **G**.

### 0.5 Wait for the incidents

1. Click **Incidents**.
2. Wait until the new A and G incidents show up (about 30–60 seconds).
3. A should say **ATTRIBUTED**.
4. Open A in one browser tab. Open G in another browser tab.

**Do not click the Plan tab yet.** You will do it in front of the judges.

---

## Part 1 — The 7 steps (in front of the judges)

### Step 1 — Show the cause

**Click:** incident A → **Cause** tab.

**You see:** `DestinationRule/ledger-service`. maxConnections 200 → 20. Commit `a41f9c2`. A metric, a log line, a trace span.

**Say:**
> "payments-api is failing, but it is the victim. The real cause is one setting: the connection pool to ledger-service was cut from 200 to 20 by commit a41f9c2. Here is the metric, the log and the trace that prove it."

Keep this short. 15 seconds.

---

### Step 2 — Propose the plan

**Click:** **Plan** tab → propose the plan.

**You see:** one action, `set_field` (the rollback). A table of guards. The **first guard, `human_recency`, says HOLD**: a person changed this 10 minutes ago.

**Say:**
> "We propose a rollback, but we do not run it. A person changed this 10 minutes ago — maybe on purpose. So the platform stops and waits for a human."

Point at the **hold** row.

---

### Step 3 — Approve, then Execute

**Click:** **Approve** (in the yellow box). Then **Execute**.

**You see:** the action is queued. An idempotency key is shown.

**Say:**
> "A named person approves this exact action. Then it runs in the background, never inside the web request."

---

### Step 4 — Send again

**Click:** **Send again**.

**You see:** "replay recorded, no second effect". In History: `action_executed` and `action_replayed`.

**Say:**
> "If the button is pressed twice, or the network repeats it, the fix still happens only once. Both tries are recorded."

---

### Step 5 — Try to close too early

**Click:** **Verify & close** tab → **Close** right away.

**You see:** refused — `VERIFICATION_MISSING`.

**Say:**
> "We don't trust 'the command worked'. We check that users really recovered."

---

### Step 6 — Wait, then close

**Do:** wait about 30–60 seconds. Watch "cause removed" and "symptom resolved" turn on.

**Click:** **Close**.

**You see:** status **RESOLVED**. Budget used: about **1.65%**.

**Say:**
> "Users stayed healthy for the hold period, so a human closes it. This incident used about 1.65% of the month's error budget."

---

### Step 7 — Show G (another robot owns the setting)

**Click:** the G browser tab → **Plan** tab → propose the plan.

**You see:** **refused** by `self_heal_owner`: Argo CD would undo the fix in 30 seconds. Status **ESCALATED**.

**Say:**
> "Here Argo CD would undo our fix within 30 seconds. Fighting it would make things flap. So we refuse, and hand it to a human with the evidence."

**End with:**
> "The AI explains what it found. Code and people decide what is safe to change."

---

## If something goes wrong

| Problem | Do this |
|---|---|
| Page does not load | Check the 4 terminals are still running (Part 0.1). |
| No incident appears | Wait 1 minute. Still nothing → restart the worker terminal (`Ctrl+C`, then `make worker`). |
| The plan has 2 actions | You opened the wrong scenario. Approve the **`set_field`** one. |
| Close stays refused for long | Wait a bit more. The worker needs a few healthy readings. |
| Anything breaks live | Say what the platform did. Show the same step at **http://localhost:8000/docs**. |

## Do NOT say

- "Both controllers" (for G) → say **"Argo CD"**.
- "Qwen is our backup" → say **"Gemini, then rules. Qwen at CP3."**
- "Two API instances" → say **"lands at CP3."**
