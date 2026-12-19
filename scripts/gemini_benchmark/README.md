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
