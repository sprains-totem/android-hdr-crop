# AGENTS.md — pirten-autopilot

## Scope and Hygiene
- This is a public MIT-licensed open-source Python utility repository using only synthetic fixtures in tests.
- Never write, print, or commit real keys, credentials, emails, private host paths, private IP addresses, 11-digit phone-like numbers, or literal credential assignment examples. Use synthetic placeholders constructed safely in tests.
- Use pure Python 3.12+ standard library with zero third-party runtime dependencies. Permissive licenses only (MIT / Apache-2.0 / BSD); zero GPL / AGPL / LGPL.
- Never fabricate untested build, test, or CI results.

## Session Budget and Handoff
- Hard cap per session: **100 combined calls (AI messages + tool calls)**.
- Target **35–70 combined calls**, reserving ~10 calls to update `VALIDATION.md`, `HANDOFF.md`, and release the managed CI branch lease (`ci_release_branch`).
