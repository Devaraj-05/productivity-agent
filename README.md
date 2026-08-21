# Back of House — a coffee shop manager's assistant

An agent that helps the manager of a college-town coffee shop get through graduation
weekend. It reads last year's hourly till data from a Google Sheet, takes this year's
ceremony schedule from chat, **writes and runs its own Python inside a Cloud Run
sandbox** to work out where the queues will build, and — only once the manager says yes —
writes the resulting jobs to a `TODO-2026` tab.

Built with **Google ADK**, **Gemini on Vertex AI**, **Cloud Run sandboxes** and the
**Sheets API**. No database.

> Google Cloud Gen AI Academy APAC 2026 · Cohort 3 · Track 3 · Lab 3
> Third in a series with [BrewBuddy](../coffee-ai-assistant) (Lab 1) and
> [RouteScout](../route-scout) (Lab 2).

---

## Architecture

```mermaid
flowchart TB
    Mgr([Shop manager]) -->|"WebSocket /ws"| App

    subgraph CR["Cloud Run · coffee-mgr-agent --sandbox-launcher"]
        App["main.py — FastAPI<br/>GET / · WS /ws · POST /chat"]
        Agent["LlmAgent 'secure_coding_assistant'<br/>gemini-3.1-flash-lite"]
        App --> Agent
        Gate{{"approval gate<br/>session state"}}
        SB["Cloud Run sandbox<br/>no network · /tmp only"]
        Agent -->|"execute_sandbox_command"| SB
        Agent --> Gate
    end

    Agent -->|"read_spreadsheet_values"| Sheet
    Gate -->|"only when approved"| Sheet
    Sheet[("Google Sheet<br/>POS-2025 · TODO-2026")]
```

### The design decision worth defending

**Permission is enforced in code, not requested in the prompt.**

The lab's headline feature is that nothing reaches the manager's spreadsheet without
their say-so. The obvious way to build that is a line in the system instruction. That
makes it a *request*: one confused turn, or one message that merely reads as assent, and
the sheet gets written.

So the promise lives in `coffee_mgr/approval.py` instead, as a three-step handshake:

| Step | Effect |
|---|---|
| `propose_todo_tasks(tasks)` | Records what the manager is about to see. Writes nothing. Revokes any standing approval. |
| `approve_pending_tasks()` | Authorises writing **those** rows, **once**. |
| `append_approved_tasks()` | Writes them, and revokes the authorisation on the way out. |

Every write tool calls `require_approval` first and returns `approval_required` — having
touched no API at all — if there is nothing on record. Three properties follow:

1. **A proposal is not an approval.** Showing a list authorises nothing.
2. **What is written is what was shown.** `append_approved_tasks` takes *no task list
   parameter*. It writes the rows from the approved proposal, so there is no channel
   through which a different list could arrive.
3. **One yes buys one write.** The flag clears on use; a fresh proposal revokes any
   approval still standing.

This is the same move as Lab 1 refusing an allergen conflict inside `add_to_cart` and
Lab 2 never declaring `execute_sql` to its model. It also makes the feature
*demonstrable*: you can watch the tool refuse.

### A tool never asks the model for a fact it cannot know

The corollary, learned the hard way on the first deployed run. The tools originally took
`spreadsheet_id` as a parameter, following the codelab's signatures. But the id lives in
`SPREADSHEET_ID` and the model has never seen it — so when asked, it supplied
`15978255938833918524`: confident, well-formed, and entirely invented. The read 404'd.

The fix was not a firmer instruction. It was deleting the parameter. Every tool now reads
the id from configuration, and `append_approved_tasks` takes **no arguments at all**:

```
execute_sandbox_command    ['command']
read_spreadsheet_values    ['range_name']
propose_todo_tasks         ['tasks']
approve_pending_tasks      []
create_spreadsheet_tab     ['tab_name']
update_spreadsheet_values  ['range_name', 'values']
append_approved_tasks      []          <- nothing to get wrong
```

A parameter is a question. Ask a question the model cannot answer and you will get an
answer anyway. `tests/test_tools.py` asserts no tool declares `spreadsheet_id`.

The same run exposed a second version of the problem: the read failed, and the agent told
the manager to check their spreadsheet id and tab name. Both were correct. It invented
that diagnosis because the tool returned a generic message and hid the real error in a
field the model ignored. `sheets.diagnose()` now classifies the failure and the reason
goes in the message the model actually relays — a vague error is worse than none, because
the model fills the gap with something plausible and sends the person to fix what was
never broken.

### Four things the sandbox actually does

The codelab's tool signature doesn't mention any of these, and each one silently breaks
the model's most natural approach:

| Reality | What happens without handling it |
|---|---|
| The root filesystem is **read-only** | `cat > /tmp/analyze.py` fails on the redirect. Every call here passes `--write`. |
| There is **no network egress** | `pip install pandas` fails. The instruction mandates the standard library and names `csv`, `statistics`, `collections`. |
| The sandbox **cannot reach the Sheets API** | The POS rows have to travel in with the command. The instruction tells the model to embed them in a quoted heredoc. |
| Off Cloud Run there is **no sandbox at all** | The codelab silently runs the command on your host. Here that needs `COFFEE_ALLOW_LOCAL_EXEC=1`, so "execute untrusted code safely" cannot quietly become "execute untrusted code". |

### Components

| Piece | File | Role |
|---|---|---|
| **Approval gate** | `coffee_mgr/approval.py` | The pure state machine the guarantee rests on |
| Tools | `coffee_mgr/tools.py` | Eight `FunctionTool`s; every write behind the gate |
| Sandbox | `coffee_mgr/sandbox.py` | Arg construction, the local-exec guard |
| Sheets | `coffee_mgr/sheets.py` | Read, append, idempotent tab create |
| Persona | `coffee_mgr/prompt.py` | Analysis policy, diagnostics playbook, sandbox constraints |
| Agent | `coffee_mgr/agent.py` | `LlmAgent` + `Runner`, streaming typed events |
| Page | `coffee_mgr/ui.py` | The single inline HTML page |
| Server | `main.py` | FastAPI: `/`, `/ws`, `/chat` |
| Pre-flight | `scripts/probe_env.py` | Proves the sheet, the model round trip and code execution |

---

## The data, and what it is designed to teach

`data/pos_2025.csv` is last year's hourly takings for both graduation days. Ceremonies
ran at 8:30, 12:30 and 16:30; the rush lands about ninety minutes later, and every
complex-drink peak in the file falls at 10:00, 14:00 or 18:00.

The teaching point is in which bottlenecks exist. Three slots breach the ten-minute wait
— Saturday 18:00, Sunday 14:00, Sunday 18:00 — and **every one already has two cashiers
on**. The playbook's "add a cashier" branch never fires on this data. Sunday 18:00 is the
sharpest case: a 16-minute wait with two cashiers, and the day's peak for both Cold Brew
(145) and Extra Espresso (110). Adding someone to take orders would not have helped; the
queue was at the espresso machine.

`tests/test_pos_data.py` asserts all of that, so editing a number in the CSV fails a test
rather than quietly making the demo pointless.

---

## Setup

### 1. The sheet (manual)

1. Create a Google Sheet. Paste `data/pos_2025.csv` into it and rename the tab `POS-2025`.
2. Share it with your Cloud Run service account (**Editor**), the same way you'd share
   with a colleague. This is what grants access — there is no IAM role for it.
3. Take the id from the URL: `docs.google.com/spreadsheets/d/`**`<this part>`**`/edit`.

### 2. Install

```bash
python -m venv .venv && source .venv/bin/activate   # .venv\Scripts\activate on Windows
pip install -r requirements-dev.txt
cp .env.example .env        # then set GOOGLE_CLOUD_PROJECT and SPREADSHEET_ID
```

### 3. Google Cloud

```bash
export GOOGLE_CLOUD_PROJECT=<your-project>
export REGION=<your-region>
gcloud config set project $GOOGLE_CLOUD_PROJECT
gcloud config set run/region $REGION

gcloud services enable --project $GOOGLE_CLOUD_PROJECT \
    run.googleapis.com cloudbuild.googleapis.com \
    artifactregistry.googleapis.com sheets.googleapis.com aiplatform.googleapis.com

SA_NAME=coffee-shop-agent-sa
export SERVICE_ACCOUNT_ADDRESS=$SA_NAME@$GOOGLE_CLOUD_PROJECT.iam.gserviceaccount.com

gcloud iam service-accounts create $SA_NAME \
  --display-name="Coffee Shop Agent SA"

gcloud projects add-iam-policy-binding $GOOGLE_CLOUD_PROJECT \
  --member="serviceAccount:$SERVICE_ACCOUNT_ADDRESS" --role="roles/aiplatform.user"
```

**Two grants the codelab's setup omits.** Without them `gcloud run deploy` fails, and the
error names a bucket rather than an IAM role, so it is not obvious what went wrong:

```bash
# Deploying with --service-account needs iam.serviceAccounts.actAs on that account.
# serviceAccountTokenCreator does NOT cover this -- it is a different permission with a
# different job (see step 4, where it is genuinely needed). Skip this if you are already
# project Owner, which includes actAs.
gcloud iam service-accounts add-iam-policy-binding $SERVICE_ACCOUNT_ADDRESS \
  --member="user:$(gcloud config get-value account)" \
  --role="roles/iam.serviceAccountUser"

# Cloud Build reads the uploaded source zip as the compute default service account,
# which on a new project cannot read the bucket it was just written to.
PROJECT_NUMBER=$(gcloud projects describe $GOOGLE_CLOUD_PROJECT --format='value(projectNumber)')
gcloud projects add-iam-policy-binding $GOOGLE_CLOUD_PROJECT \
  --member="serviceAccount:${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" \
  --role="roles/cloudbuild.builds.builder"
```

### 4. Local credentials

ADC does not include the Sheets scope by default, and asking gcloud for it directly gets
you **"This app is blocked"** — `spreadsheets` is a sensitive scope and gcloud's own OAuth
client is not verified for it. Impersonate the service account instead, which is what the
`serviceAccountTokenCreator` grant is for:

```bash
gcloud iam service-accounts add-iam-policy-binding $SERVICE_ACCOUNT_ADDRESS \
  --member="user:$(gcloud config get-value account)" \
  --role="roles/iam.serviceAccountTokenCreator"

# ...and let that account use the project's API quota. Without this, Sheets returns a 403
# that talks about serviceusage and looks nothing like a problem with the sheet.
gcloud projects add-iam-policy-binding $GOOGLE_CLOUD_PROJECT \
  --member="serviceAccount:$SERVICE_ACCOUNT_ADDRESS" \
  --role="roles/serviceusage.serviceUsageConsumer" --condition=None

gcloud auth application-default login \
  --impersonate-service-account=$SERVICE_ACCOUNT_ADDRESS \
  --scopes=https://www.googleapis.com/auth/spreadsheets,https://www.googleapis.com/auth/cloud-platform
```

A useful side effect: the local probe now runs as the *same* identity Cloud Run will use,
so check 1 answers "can the deployed agent read this sheet?" rather than "can I?"

### 5. Check before you build on it

```bash
python scripts/probe_env.py
```

Three checks: the sheet is readable, the model completes a **whole** tool-using turn, and
code execution is possible. The middle one runs a real ADK turn and asserts a value from
the tool appears in the model's answer — proving the return path, not just the call.

### 6. Run

```bash
python main.py     # http://localhost:8080
```

Locally there is no sandbox, so `execute_sandbox_command` refuses until you set
`COFFEE_ALLOW_LOCAL_EXEC=1`. The page's sidebar says which mode you are in.

---

## Testing

```bash
pytest
```

92 tests, all offline — no GCP, no network, no sheet. Most of them exist to hold one
line: **an unapproved write must reach no API at all.** `tests/test_tools.py` asserts not
merely that the tool returns a refusal but that the fake Sheets client recorded zero
calls.

---

## Deploy

```bash
gcloud beta run deploy coffee-mgr-agent \
    --source=. \
    --region=$REGION \
    --sandbox-launcher \
    --max-instances=1 \
    --session-affinity \
    --allow-unauthenticated \
    --no-cpu-throttling \
    --labels dev-tutorial=codelab-cloud-run-personal-agent-coffee-shop \
    --set-env-vars GOOGLE_GENAI_USE_VERTEXAI=1,GOOGLE_CLOUD_PROJECT=$GOOGLE_CLOUD_PROJECT,GOOGLE_CLOUD_LOCATION=global,SPREADSHEET_ID=$SPREADSHEET_ID \
    --service-account $SERVICE_ACCOUNT_ADDRESS
```

`--sandbox-launcher` mounts the sandbox CLI. `--max-instances=1 --session-affinity` keep
the conversation on one instance, which matters because the approval flag lives in
in-memory session state: a second instance would not know about the pending tasks. That
is a deliberate lab-scale trade-off, not a design for production — a restart forgets a
pending approval, which is the safe direction to fail in.

Confirm from the logs that you are really sandboxed:

```bash
gcloud run services logs read coffee-mgr-agent --region $REGION --limit 20 | grep "Code execution"
```

---

## The demo

Paste this:

```
The 2026 graduation schedule was just posted. It's the same schedule as last year.
Can you review last year's POS data to help me prepare for this year?
Saturday, June 13:
College of Business (8:30 a.m.)
College of Science and Mathematics (12:30 p.m.)
College of Liberal Arts (4:30 p.m.)
Sunday, June 14:
College of Agriculture (8:30 a.m.)
College of Architecture (12:30 p.m.)
College of Engineering (4:30 p.m.)
```

You should see it read the sheet, print a ticket for the sandbox command it ran, and come
back with a diagnosis that names *barista output* rather than cashiers. Then a docket with
the proposed tasks and two buttons.

**Say "Not yet" first.** Nothing should be written, and the tool should report
`approval_required`. That refusal is the feature. Then approve, and check the sheet.

---

## Troubleshooting

**`approval_required` when you expected a write**
Working as intended. The agent skipped `propose_todo_tasks` or `approve_pending_tasks`.

**`ModuleNotFoundError: pandas` inside the sandbox**
The sandbox has no network, so nothing can be installed. The instruction says standard
library only; if the model forgot, the stderr comes back and it usually corrects itself.

**`cannot create /tmp/...: Read-only file system`**
`--write` is missing from the sandbox invocation. See `coffee_mgr/sandbox.py`.

**`403` reading the sheet**
Three unrelated causes share this status code, and the fix for each has nothing to do
with the other two. `scripts/probe_env.py` tells them apart:
- *"...roles/serviceusage.serviceUsageConsumer"* — not a sharing problem at all. The
  identity cannot use the project's API quota; grant it that role.
- *"insufficient authentication scopes"* — ADC lacks the spreadsheets scope. See step 4.
- anything else — the sheet is not shared with the identity you are running as. For
  Cloud Run that is the service account, not you.

**"This app is blocked" during `application-default login`**
`spreadsheets` is a sensitive scope and gcloud's OAuth client is not verified for it. Use
the impersonation form in step 4.

**`does not have storage.objects.get access` on `run-sources-...`**
The Cloud Build grant in step 3. Wait a minute after granting, then redeploy unchanged.

**`is only available via global endpoint`**
`GOOGLE_CLOUD_LOCATION` must be `global`.

**The agent answers but never calls a tool**
Run `scripts/probe_env.py`. If check 2 fails, don't debug the agent — the model's tool
path is broken and nothing built on it will work.

---

## Design notes

"Coffee shop themed" leads an AI straight to cream, a high-contrast serif and a
terracotta accent. That's both the predictable answer and the wrong user: this manager is
not a customer enjoying a flat white, they're behind the counter at 8am on graduation
Saturday. So the page is built from the **back of house** — the POS terminal, the ticket
rail, the shift board. Dark terminal ground, receipt paper, IBM Plex Mono for anything
the shop's systems produced.

The signature element is the ticket. Every tool call prints a receipt into the
conversation showing what the agent did, with a torn bottom edge and a short paper-feed
reveal. The approval moment is a docket on the same paper, and approving it lands a
stamp. That's the only place the design spends any boldness.

The docket is rendered from the arguments of the actual `propose_todo_tasks` call, not
scraped from the agent's prose — so what the manager approves is literally what the tool
recorded. Agent markdown goes through DOMPurify before it reaches the DOM, because sheet
contents flow through that text.

---

## Configuration

| Variable | Default | Notes |
|---|---|---|
| `GOOGLE_CLOUD_PROJECT` | — | Required |
| `GOOGLE_CLOUD_LOCATION` | `global` | Must stay `global` for the flash-lite tier |
| `GEMINI_MODEL` | `gemini-3.1-flash-lite` | |
| `SPREADSHEET_ID` | — | Required. From the sheet's URL |
| `COFFEE_POS_TAB` | `POS-2025` | |
| `COFFEE_TODO_TAB` | `TODO-2026` | |
| `SANDBOX_TIMEOUT_SECONDS` | `60` | The codelab uses 10, which is tight |
| `COFFEE_ALLOW_LOCAL_EXEC` | `0` | Runs agent commands unsandboxed on the host. Local dev only |
