# AGENTS.md

## Product

`agent-monitor` is a local, read-only web dashboard for observing Codex CLI and Hermes Agent threads running on this Linux host.

## Non-negotiable rules

- Monitoring only: never signal, stop, resume, mutate, or write into Codex/Hermes processes, `~/.codex`, or `~/.hermes`.
- Treat `/proc` open rollout file descriptors as the source of truth for actually running Codex sessions. SQLite `inProgress` rows can be stale.
- Do not add systemd mount-namespace isolation such as `PrivateTmp`, `ProtectHome`, or `ProtectSystem`; resolving peer-process procfs magic links is required for Codex liveness. Preserve GET-only APIs, SQLite `mode=ro`, and the rule against writing provider data.
- Treat unexpired Hermes `session_turn_leases` owned by a live Hermes PID as the source of truth for actually running Hermes turns. `sessions.ended_at IS NULL` can be stale.
- Open Codex and Hermes SQLite databases read-only.
- Do not expose developer/system messages, reasoning, full prompts, raw command output, secrets, environment variables, or full command lines through the API.
- Use Python standard library only for the backend unless a dependency is clearly necessary.
- Keep the UI responsive, accessible, and useful at a glance. Every control must be wired.
- Tests must not depend on the user's live Codex or Hermes data; use temporary fixtures and injectable roots/paths.

## Enforce mechanically

- Enforce a property with the earliest, cheapest rung that can: code shape (types that make illegal states unrepresentable, clear module boundaries), then static checks, then tests, then runtime checks. Prose rules are the last resort, for what no tool can decide.
- Turn a recurring bug or review finding, or any validated reusable lesson, into the smallest durable prevention: a type, lint rule, or test that would have caught it, run in CI; else a concrete rule here. `AGENTS.md` is the one canonical source; links or copies must not drift. No incident narration, model versions (except owner model-routing rules), infrastructure details, or secrets.
- Prefer integration and end-to-end tests, plus property-based tests where the input space is wide, over many narrow unit tests.
- Delete dead code, unused exports, and legacy APIs that a change touches or replaces, and note others as follow-ups, so agents cannot copy wrong patterns; do wide refactors with syntax-tree codemods, not find-and-replace.
- Keep checks fast and deterministic, and run them in CI on every pull request (the README "Development" gates: unittest, `py_compile`, `node --check`, `ruff check`, `bash -n`, `git diff --check`). Every check reported on the final head must pass before merge (skipped or neutral counts as passing); a failing or pending check blocks it, even where the host cannot enforce required checks.
- Use formal methods, deterministic simulation, or record/replay only where the risk justifies the cost.
