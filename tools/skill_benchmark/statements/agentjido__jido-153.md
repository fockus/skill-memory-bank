refactor(errors): normalize error contracts across Util/AgentServer/Storage
## Context
Split from #128 audit umbrella.

## Problem
Error contracts remain inconsistent across `Jido.Util`, `AgentServer`, and storage layers.

## Scope
- Normalize return shapes for validation and runtime errors.
- Standardize not-found semantics to `{:error, :not_found}` for public-facing returns.
- Ensure `Jido.Util` validation errors return `%Jido.Error{}`-compatible tagged tuples.

## Acceptance Criteria
- Contract tests verify normalized error shapes across targeted modules.
- Public APIs avoid bare `:not_found` in favor of `{:error, :not_found}`.
- `mix test`, `mix credo`, and `mix dialyzer` pass.

## Out of Scope
- Introducing a new global error framework.
