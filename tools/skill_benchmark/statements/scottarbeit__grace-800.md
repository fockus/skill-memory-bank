Epic: Simplify single-process Grace Watch recovery
# Epic: Simplify single-process Grace Watch recovery

## Why this matters

In a one-user repository running against local emulators, `grace watch` currently reprocesses its own SQLite side
effects and receives its own saved References through SignalR. The result is resyncs with zero differences, blocked
catch-up retries, and repeated IPC writes. Grace Watch should remain safe for real multi-client repositories without
making the ordinary single-process path look or behave like a recovery incident.

## Quality contract

- Baseline: Product V1.
- Supported normal flow: one Watch process saves a user-file change on its current branch while the local server
  broadcasts the resulting current-branch Reference to that same process.
- User-visible outcome: routine Watch-owned local-state and self-reference echoes are silent and do not create pending
  work, resync, catch-up retries, or redundant IPC writes. Genuine external local-state changes and genuine
  different-root References remain safe and detectable.

## Accepted decisions

- Keep server-wide current-branch SignalR fan-out unchanged. The client makes the final materialization decision.
- Treat exact same-process Reference echoes as a process-local optimization, never as a persisted or machine-wide
  filter.
- Separate SQLite local-state coordination from filesystem observation candidates.
- Use one durable, transactional local-status revision in existing local state only for cross-process coordination.
- Serialize the leaves because both modify Watch runtime state and focused Watch tests.

## Explicit non-goals

- No public CLI, SDK, HTTP, SignalR payload, or server broadcast contract changes.
- No same-machine suppression, process identity registry, or persisted self-echo ledger.
- No logging redesign beyond removing the diagnosed routine noise.
- No parallel branches for these leaves.

## Dependency DAG

```mermaid
flowchart TD
  A["Local-state revision coordination"] --> B["Exact self-reference echo suppression"]
```

The first leaf is the tracer slice. It must prove that Watch-owned SQLite writes cannot manufacture pending work while
an external local-state mutation remains visible. Its evidence establishes the clean local baseline that the second
leaf needs.

## Checklist

- [x] #795 Local-state revision coordination (merged via #797).
- [x] #796 Exact self-reference echo suppression (merged via #798).
- [x] Final epic acceptance run confirms the one-process local-emulator flow has no false resync, blocked catch-up,
      redundant IPC publication, or self-reference skip noise (exact head `36153653589e783801e0235b121ff4cc59f5c9c6`).

## Contract propagation map

| Surface | Disposition |
| --- | --- |
| Local SQLite schema and migration | Child 1 owns. |
| Watch callback, timer, pending-state, and IPC behavior | Child 1 owns. |
| Current-branch coordinator and lifecycle catch-up | Child 2 owns. |
| SignalR payload and server group broadcast | N/A; retain current contract. |
| CLI options, SDK, HTTP, OpenAPI, generated artifacts | N/A; no public contract change. |
| Documentation | N/A unless a worker finds existing Watch documentation that promises the removed noisy behavior. |

## Integration and completion

Use `epic/<parent-issue>-single-process-watch-recovery` from `origin/main`. Each leaf PR targets that integration
branch. The final epic PR targets `main` after both leaf PRs merge and the end-to-end acceptance proof is recorded.

No implementation starts until each child is independently claimed, assigned, and has a clean issue-owned worktree.
