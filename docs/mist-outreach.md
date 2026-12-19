# Ask Atlas outreach

“Let's send some Short Film first waves” opens the approved template and asks “Who do you want to send it to?” Supply exact names or “the ones approved for Short Film.” The preview keeps the competition and timing across turns in the current panel. “Current judges” alone leaves the audience unset.

- Only Short Film and Business Venture have first-wave templates for the active 2027 season. Ask for missing details. Never invent a template, schedule or rulebook reference.
- Atlas checks account access, season, approval, contact history, suppression and name ambiguity locally. Keep excluded names out of the campaign.
- Show every eligible choice. Subtract confirmed assignments and distinct approved or queued reservations from three. Warn about unanswered sent invitations without taking a seat. Acknowledging a warning continues only the current preview. If the list exceeds capacity, select nobody until the organizer chooses. At zero, keep the preview open and block handoff. The Lead follows the same rule.
- Use Eastern time. Leave a missing time blank. Ask for AM/PM when both fit. “8 tmrw” means 8 a.m. tomorrow. Allow 5 p.m. exactly. For later requests, propose tomorrow at 8 a.m. ET and wait for confirmation. Timing is a review note only.
- **Open campaign** rechecks the selection. Review the recipients, replace unverified fields, then explicitly save a draft. Chair approval and queueing remain separate. Chat cannot save, approve, schedule or send. Refreshing the composer expires the in-memory handoff.

## Development handoff

This extends [PR #1](https://github.com/sahib44/Atlas/pull/1). Migration `49dcfcde832b` marks new first-wave campaigns. Drafts and pending reviews do not reserve seats. Approval and queueing recheck eligibility and capacity. Sent invitations stay in contact history even after partial cancellation. Show the recorded status and age for a previously invited judge. Never repeat a first wave or infer an off-platform response. Failed recipients release their places and retries recheck capacity. Older campaigns have no reliable marker. Their contact history still applies, but they do not reserve places. Ordinary campaigns and the assignment ledger keep their existing rules.

The application handles these turns locally. Keep the [synthetic Gemini experiment](../scripts/gemini_benchmark/README.md) separate. Run `python3 scripts/gemini_benchmark/benchmark.py` offline. Never pass chat, roster data, private templates or secrets to the experiment. These notes describe behavior and are not runtime instructions.

Use a disposable database for `test_wave_capacity.py`, `test_atlas_intent.py` and `test_first_wave.py`. Run `first-wave.spec.ts` and `recruitment-selection.spec.ts` with fictional browser fixtures. Before expanding coverage, verify any new season’s templates.
