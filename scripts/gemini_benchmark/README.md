# Ask Atlas Gemini benchmark

Run from the repository root with Python 3.11+ and system time zone data. No packages, app server or database are needed.

```sh
python3 scripts/gemini_benchmark/benchmark.py
python3 -m unittest discover -s scripts/gemini_benchmark -v
```

The default command replays 15 labeled synthetic responses through the response validator and local preview policy. It reads no API key. Round trips measure fixture handling only. The unit tests also exercise the live command path with a fake HTTPS connection.

## Optional live experiment

Check the specific key's AI Studio project first. **Keep billing disabled.** The confirmation flag is your attestation. This script cannot inspect the project's billing or quota. Leave live mode off if uncertain. Use only the fixed fictional inputs. Google lists standard free-tier text input and output for [Gemini 3.1 Flash-Lite](https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite) and [Gemini 3.5 Flash-Lite](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite). Availability can vary.

With `GEMINI_API_KEY` already exported in your local shell, try one request first. Keep the key out of files, arguments and output.

```sh
python3 scripts/gemini_benchmark/benchmark.py --live --confirm-billing-disabled --limit 1
```

Remove `--limit 1` for all 15 requests. The default model is `gemini-3.1-flash-lite`. Select the other explicitly with `--model gemini-3.5-flash-lite`. Each case uses one [generateContent](https://ai.google.dev/api/generate-content) POST with a JSON response schema and a 15-second socket timeout. There is no retry, redirect, provider fallback or login. A transport or HTTP failure stops the run. Invalid responses count as misses. Exit codes are 0 for all matches, 1 for mismatches, and 2 for usage or request failures.

## Reading results

Live runs report exact extraction across every field, preview outcomes and median request time. Check both scores. A different span may still lead to the same decision. No raw model response is printed.

- Only literal spans from the request are accepted. The synthetic catalog and template approvals in `preview.py` have no bearing on real Atlas records. There is no recipient lookup, template copy, email delivery or scheduling here.
- Missing scope stays unset. “Current” never implies eligible or uncontacted. An organizer would still need to verify recipients in Atlas.
- The benchmark fixes today at March 13, 2027 in America/New_York. Tomorrow crosses into daylight saving time. Missing times stay empty. Without a day, a clock remains undated. A bare 8 resolves to morning. A bare 5 requires AM/PM. Explicit times after 5 p.m. Eastern are rejected. Ambiguous or skipped local times require clarification.
- The local policy covers the benchmark vocabulary and synthetic candidate labels only. This is a standalone experiment. It does not change the Ask Atlas application or its providers.

## Separate multi-turn comparison

Run `python3 scripts/gemini_benchmark/benchmark.py --turns` offline. Nine fictional dialogues exercise 19 turns, including competition and audience changes, recipient corrections, insufficient seats and late-time confirmation. These fixtures are separate from the original single-turn set. Their scores are not comparable. The casual opening deliberately reuses an old prompt.

The local column uses the production literal parser. Both columns use the same synthetic roster and preview policy in `turns.py`, independent of the database and application UI. The mock column replays labels and measures plumbing only. Final previews compare the entire last view per dialogue, including unresolved questions. Safe clarifications compare every expected question and its full view, including intermediate turns. Exact extraction compares the model's current-turn literal fields only. A malformed turn invalidates the rest of that dialogue. Only fixed user utterances are sent, with earlier user turns as context. Each turn costs one request, and `--limit` counts dialogues.

For a live run on macOS in zsh, first verify billing is disabled for this key's project. From the repository root use

```zsh
( unset GEMINI_API_KEY; read -rs 'GEMINI_API_KEY?Gemini key: ' && echo && export GEMINI_API_KEY SSL_CERT_FILE=/etc/ssl/cert.pem && python3 scripts/gemini_benchmark/benchmark.py --turns --model gemini-3.1-flash-lite --live --confirm-billing-disabled )
```

### Native tool-call smoke (separate from the span-extraction benchmark)

From this checkout run `./scripts/test-outreach-tools.sh` for offline mock and dispatcher checks.
With Docker running, an operator who has verified billing is disabled can run
`./scripts/test-outreach-tools.sh --live-gemini --confirm-billing-disabled`.
Enter the API key at the hidden prompt, not on the command line. The container
uses its own system CA store. Nothing reads a local .env or contacts a real
judge. This explicit mode sends the runtime guide, tool schemas, fixed fictional
user text, and previously verified fictional draft fields to Gemini. It sends
neither database results nor addresses. One disposable Short Film dialogue tests
preparing Sam Sample and correcting the recipient to Jo Sample (at most two
requests). No retries, including on 429. Each turn checks native calls against
the actual Atlas dispatcher and reports the verified recipient, not extraction
accuracy. Mock passes are protocol evidence only. This is not an app rollout.

### Try the Ask Atlas panel on a local disposable fixture

Run `./scripts/atlas-gemini-demo.sh mock` (no provider calls), or
`./scripts/atlas-gemini-demo.sh live --confirm-billing-disabled` after checking
billing is disabled. Enter the key only at the hidden prompt. The script binds
the demo to loopback at http://127.0.0.1:15188 and prints the fixture login.
Open Ask Atlas and try “Let's prep a first wave for Sam Sample for Short Film.”
Then say “Actually, just Jo Sample.” Ctrl-C stops the stack and removes its
disposable database. No worker, production checkout, or shared database runs.

The live demo transmits only fixed tool schemas and a closed-vocabulary summary
of the request (fictional competition, audience kind, whether timing was
requested). Raw text, recipients, template content and results remain local.
Atlas validates tool calls and still owns all preview and Campaigns rules.
A malformed response, timeout or rate limit shows a locally verified preview
with a fallback notice. The demo never schedules or sends from chat.

### Ask Atlas request budget

Use a dedicated Google project with billing disabled. Leave room for other
traffic. The usage shown after each planner preview counts **this demo's
attempts** across users and processes sharing one Docker volume. Atlas cannot
see other clients, standalone benchmark scripts, other Docker hosts, or the
provider's project totals. Changing keys does not reset these counters.

On a Mac with Docker running, start from the feature checkout. To verify the
panel without a key, run `./scripts/atlas-gemini-demo.sh mock`. Stop it with
Ctrl-C before starting another demo. Only after verifying billing is disabled,
run the following for the optional live sandbox.

```sh
cd /tmp/atlas-gemini-benchmark
MIST_GEMINI_DAILY=400 MIST_GEMINI_RPM=12 MIST_GEMINI_TPM=200000 \
  ./scripts/atlas-gemini-demo.sh live --confirm-billing-disabled
```

Type the key only at the hidden Terminal prompt. The server process receives
it in memory for this run. Never put it in the command, a browser field,
chat, or a tracked file. Open http://127.0.0.1:15188, sign in using the
printed demo login and use fictional questions only. Stop with Ctrl-C.

The command shows the defaults. Lower these whole numbers to tighten the
limits. Zero disables dispatch. The daily budget resets at midnight in
America/Los_Angeles, including daylight saving changes. The request and
input limits use the preceding 60 seconds across midnight. The fixed Gemini
3.1 Flash-Lite request allows one candidate, 512 output tokens and at most
12 KiB of encoded input. Input accounting conservatively charges one unit
per serialized byte plus 2,048 for framing. This is an estimate, not provider
token telemetry.

Reservations commit before network access and remain charged on timeouts,
errors or interruption. A 429 pauses further dispatch until Pacific midnight,
even for a short-lived provider limit. There are no automatic retries or
paid fallbacks. A blocked or unavailable ledger leaves the local preview
usable. Mock calls consume no requests.

Docker volume `atlas-gemini-usage` holds only the SQLite ledger of attempt
timestamps, estimated costs and provider stop information. It survives the
demo database teardown. Keep this volume when cleaning Docker resources.
Removing the volume loses the local history and cannot reset Google's quotas.

In `mock` mode the experimental conversation adapter runs before the regular parser. Its scripted,
structured outputs are test fixtures, not a language model. Try “Could we put together a first wave
for Jo Sample in Short Film?”, then “Can we schedule that for 9 PM?” and “Yes, 8 AM works.”
This accepts only the already displayed morning proposal, not a booking. “Make it 3 pm instead”
keeps Jo and the competition and asks for a date; reply “tomorrow” to fill in the preview.
Unrelated or unclear edits do not overwrite the preview. Live mode still uses the closed tool
planner, not this interpreter, and cannot receive raw conversation.

For the optional timing experiment, use `./scripts/atlas-gemini-demo.sh mock --timing-fixtures`
when the demo ports are free. It is off by default and unavailable in live mode.
After opening a fictional first-wave preview, try “schedule for 3pm” or “make it
3 pm instead”. Supply a day when asked. For a late request, confirm the displayed
proposal with “Yes, 8 AM works” or the existing button.

Only exact allowlisted examples (case insensitive) reach the in-process mock,
which receives a fixed fixture ID. Its structured action runs before the scripted
interpreter. Unsupported inputs and invalid outputs fall back locally. The panel
requires an active late-time proposal for confirmation. These checks exercise
preview behavior only. They cannot measure natural-language model accuracy.

### Structured action demo

Run from the isolated feature checkout. This experiment is off by default.
It uses a separate fictional database with Sam Sample and Jo Sample for Short
Film and Rae Sample for Business Venture. No worker runs.

```sh
./scripts/atlas-gemini-demo.sh actions-mock
```

Open http://127.0.0.1:15194 and use the printed login. From a second terminal
with the web test dependencies installed, run the mock browser checks.

```sh
cd /tmp/atlas-gemini-benchmark/apps/web
BASE_URL=http://127.0.0.1:15194 npm run test:e2e -- atlas-action.spec.ts
```

For a separate manual live evaluation only, first verify billing is disabled.
Use the hidden Terminal prompt. Keep the key out of commands and chat.

```sh
cd /tmp/atlas-gemini-benchmark
./scripts/atlas-gemini-demo.sh actions-live --confirm-billing-disabled
```

Open http://127.0.0.1:15196. In Ask Atlas, try these seven fictional turns
in order. Each turn can use at most one request, with the shared usage
budget and 429 stop described above. Stop the demo with Ctrl-C.

1. Let's send some Short Film first waves
2. current approved nominations
3. actually make it 10 tomorrow
4. Can we schedule that for 9 PM?
5. 8 AM is fine
6. Switch to Business Venture
7. current approved nominations

The action demo replaces the tool planner for this run. Gemini receives a
fixed synthetic paraphrase from `apps/api/mist/gemini_actions.py` and a
response schema. No chat text, prior turns, roster, eligibility results,
or template is copied into the request. Only allowlisted fixture inputs
reach this path. Atlas checks the returned action and value against the
permitted edit before resolving the preview locally. A mismatched or invalid
response uses local fallback. Other wording stays local. The mock replays
fixture labels. A successful local preview alone does not establish a
successful Gemini extraction. Check the planner notice for each turn.

## Synthetic semantic Ask Atlas demo

From the feature worktree run `sh scripts/atlas-gemini-demo.sh semantic-mock` for the offline stand-in at http://127.0.0.1:15210. Use the fictional chair login printed by the launcher. Open Ask Atlas. Ctrl-C removes the disposable database.

For a separate optional model evaluation, verify billing is disabled on the dedicated project, then run `sh scripts/atlas-gemini-demo.sh semantic-live --confirm-billing-disabled`. Enter the key only at the hidden terminal prompt. Open http://127.0.0.1:15212 in a separate browser profile to isolate cookies. This mode shares the existing Atlas usage budget and makes at most one provider request per accepted turn. A 429 blocks more calls through the budget ledger. Local fallback and mock results do not measure model accuracy.

Only use invented messages. In semantic mode the browser sends the turn to the local API without first parsing outreach intent. The server requires the disposable flag, sandbox account mode and mist_gemini_demo database. It limits each turn to 240 characters and 40 words, normalizes case and spacing, replaces known fictional names with aliases and rejects unknown vocabulary. This filter cannot guarantee confidentiality of information encoded with permitted words. Never use this mode for real data. The model sees the resulting wording, fictional competition and selected aliases, timing status, the static semantic-demo.md guide and an edit schema. No transcript, account identifiers, roster, template or prior clock is included. Atlas checks the returned edit locally. Ambiguous or unsupported edits may require a new turn. This is a single-edit preview experiment. It does not enable general production chat or send mail.
