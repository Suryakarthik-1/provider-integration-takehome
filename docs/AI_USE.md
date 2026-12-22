# AI use

Codex inspected the starter and log, implemented the APIs and tests, ran the recorded checks, drafted these documents and committed and pushed the milestones. The following are excerpts from the actual task handoff and follow-up, grouped by work requested.

1. “Read the local zip take-home-C-e799c263.zip, including BRIEF.md and starter/README.md; inspect archive paths and extract only into this project without overwrites.”
2. “Assess the existing service defensively, test intended behavior and actual before/after outcomes, preserve backward compatibility, protect logs and billing, and document RCA and draft customer response as local exercise files.”
3. “Do not fabricate evidence, AI prompts, difficulty stories, or Surya's time/verification; maintain truthful AI_USE.md and STUCK_LOG.md with attributable agent work and flag what Surya must add or verify firsthand.”
4. “Create and maintain a concise project-root AGENTS.md in the versioned starter project (or the repo root if identical), containing actual layout, verified offline run/test commands, privacy/logging, genuine test/commit process and boundaries.”

**Error caught.** Codex's first RCA used 48 as the combined failure count. Adding all three affected blocks gives 15 + 45 + 3 = 63. Cross-checking with the separate totals of 43 charged failures and 20 uncharged upstream failures exposed the arithmetic mistake. Part 3 records the correction. The proposed INR 258.00 reversal was calculated from the 43 charges and was already correct.

Surya retained the firsthand review, personal time record and live explanation of the code. Those depend on his own work and understanding. The exercise email and customer draft require human review before sending. No message was sent.

**Demo follow-up.** ULTRON ran the wrapper and synthetic provider on localhost, verified the HTTP responses and billing ledger, and rendered the captured results as README images and a captioned MP4. Surya's independent review is separate.

**Circuit-breaker follow-up.** Surya asked, “Do the circuit breaker too.” ULTRON implemented and tested the optional availability guard. The choice was to distinguish confirmed outages from ambiguous read timeouts so a timeout would not imply that no provider charge occurred.
