# Repository rules

Build a persistent community of believable AI players on a classic/pre-Renewal Ragnarok Online private server. Aim for as many bots as the machine holds, with continuity, social behavior and reliable gameplay.

## System boundaries

- rAthena owns game truth. Use deterministic controllers for frequent movement, combat, and routine actions; use an LLM selectively for conversation, interpretation, and occasional planning.
- Separate observed events, subjective beliefs, generated dialogue, and confirmed action results. A model's statement does not establish that an action happened.
- Give each agent only information it could perceive or legitimately learn. Keep identities, memories, and inference contexts isolated.
- Treat chat and model output as untrusted data. Validate proposed actions through a restricted interface and recheck current game state before execution.
- Keep gameplay responsive when inference is slow or unavailable. Bound queues, concurrency, context, response length, and retries.
- Proposed tools and designs are provisional until verified. Do not describe planned components as implemented.

## Execution

- People can talk with the bots, and the bots answer, remember and group with them. Question any inherited rule that hurts the goal above: check where it came from, and if the user did not set it, change it and say so.
- Inspect Git status and relevant files before edits. Preserve unrelated changes. Keep one cohesive objective per chat and avoid unrelated refactoring.
- Prefer a small working slice, established interfaces, and the simplest maintainable solution. Do not add distributed infrastructure, reinforcement learning, or a generic agent framework without demonstrated need.
- For substantial work, state a short plan and observable acceptance criteria. Proceed with reversible decisions inside the authorized scope. Ask only when missing information or a material change in scope, cost, compatibility, data, or deployment requires a user decision. Existing authorization persists.
- A milestone plan is a guide, not automatic permission to start every later milestone. Complete the requested outcome before expanding scope.
- The user's standing instruction authorizes commits and pushes to this project's GitHub remote. Make small, descriptive commits at verified steps and push them regularly; a commit is not required after every prompt. Local deployment, restarts and test data (characters, levels, items, test environments) are authorized; only shared-history rewrites and the user's own account need the user. Use `codex/` for new branches.
- Pin versions and record reproducible commands once validated. Keep credentials, model weights, local databases, and raw logs out of Git.

## Context and usage

- Search for relevant symbols and paths before reading large files. Read only the supporting documents needed for the task. Do not load the whole repository or repeat this ruleset in prompts.
- Keep this file short and stable. Store temporary facts in CURRENT_STATE and design rationale in ARCHITECTURE. Update documents only when their content materially changes.
- Use the current suitable coding model; recommend configuration changes only when justified. Do not claim to change the model, reasoning settings, or compaction behavior without tool support. Do not attempt to defeat runtime-managed compaction.
- Default to one active implementation chat. Delegate only bounded independent work when authorized and worthwhile; give the smallest sufficient brief and require concise evidence. Concurrent writers need separate worktrees and explicit ownership. Worktrees do not isolate shared databases, services, ports, or GPUs.
- Bound research by a specific decision. Reuse recorded findings; reopen a decision when evidence or requirements change.

## Verification and continuity

- Choose checks proportional to changed behavior and failure risk. Test types are options, not a mandatory checklist. Use regression tests for meaningful bugs and repeatable scenarios plus human review for social quality.
- Record commands actually run, results, and limitations. Never claim an unexecuted test passed. Review the final diff, including new files, before completion.
- For documentation changes, check internal links, factual consistency, and whitespace. Keep only actually verified setup/run/test commands in README; do not invent them.
- At a meaningful handoff, update CURRENT_STATE with verified status, evidence paths, blockers, and one next action. Keep reports concise: outcome, relevant files, validation, and remaining limitations.

## Read when relevant

- [README](README.md): entry point and verified operating commands.
- [Architecture](docs/ARCHITECTURE.md): current R2 main path, components, retired code and environment.
- [Roadmap](docs/ROADMAP.md): track glossary (M/P/R/E), what is done, R3 scope and acceptance.
- [Current state](docs/CURRENT_STATE.md): verified facts only, open risks, next action; read when resuming.
- [User guide](docs/USER_GUIDE.txt): how to steer the project and request a handoff; no status list.
- [Archive](docs/archive/): superseded plans, state log and demo commands; read only for history.
