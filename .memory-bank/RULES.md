<!-- mb-project-rules:start -->
## Project quality settings

Managed by `/mb rules set` (rules profile); text outside this block is yours.

### Architecture

**modular-monolith** — Modular Monolith: explicit module contracts, no cross-module internal access.
- [block] explicit-module-boundaries: Each module exposes only its public API (package, index, facade). Other modules import the public API, never internal packages or classes.
- [block] no-cross-module-internals: Cross-module direct access to internal types or DB tables is forbidden. Cross-module calls go through the module's public interface only.
- [warn] module-owned-data: Each module owns its data (schema, tables, storage). Other modules query through the module's service API or events, not by joining tables directly.
- [advisory] bounded-by-domain: Module boundaries follow domain/business cohesion, not technical layers. Prefer modules named after capabilities (billing, inventory) over technical concerns (controllers, services).

**clean** — Clean Architecture: Infra→App→Domain layer direction, pure domain, DIP.
- [block] layer-direction: Dependency direction: Infrastructure → Application → Domain. Domain layer has zero external (framework/DB/HTTP) imports. Violations are hard architecture errors.
- [block] domain-pure: Domain entities and use-cases depend only on each other and stdlib. No ORM annotations, HTTP status codes, or framework annotations in domain classes.
- [warn] dip: High-level modules define interfaces (ports). Low-level modules implement them (adapters). Dependency inversion enables replacing infrastructure without touching domain.
- [advisory] use-case-per-action: Each use-case class or function represents a single business action. Avoid fat service classes with 10+ methods — split by cohesion.

**fsd** — Feature-Sliced Design: layer direction app→pages→widgets→features→entities→shared, public slice API.
- [block] import-direction: Imports flow downward only: app→pages→widgets→features→entities→shared. No slice may import from a higher layer. Cross-slice imports at the same layer go through widgets/pages.
- [block] public-slice-api: Each slice exposes its public API through a single index.ts. External code imports only from the index; internal modules are private to the slice.
- [warn] no-cross-slice-internals: Direct imports of internal slice files (e.g. features/auth/model/store.ts) from other features are forbidden. Use the public index API or lift shared logic to a lower layer.
- [advisory] shared-layer-generic: The shared layer contains only generic, reusable utilities with no business logic. Business logic belongs in entities, features, or higher layers.

**ddd** — Domain-Driven Design: bounded contexts, aggregates, repositories as interfaces.
- [warn] bounded-contexts: Each bounded context has its own domain model and ubiquitous language. Do not share domain entities across contexts; translate at the anti-corruption layer.
- [warn] aggregates: Aggregates enforce consistency within their boundary. External code accesses aggregates only through their root. IDs are the only cross-aggregate references allowed.
- [warn] repositories-as-interfaces: Repositories are interfaces in the domain layer; infrastructure provides implementations. Repository methods work with aggregate roots, not raw query results.
- [advisory] ubiquitous-language: Class, method, and variable names must reflect the domain's ubiquitous language. Rename when domain experts use different terms — code and language must match.
- [advisory] domain-events: Significant state transitions emit domain events. Events are named in past tense (OrderPlaced, PaymentConfirmed). Subscribers handle events without knowing the publisher.

### Principles

SOLID: on · DRY: on · KISS: on · YAGNI: on

### Tests

- TDD: small+ (standard+ tier; small: one test per behavior)
- Testing Trophy: on
- Coverage: off (not checked)

### Work

- work_pause: off
<!-- mb-project-rules:end -->

# Project Rules — skill-memory-bank

This file specializes the global rules from `~/.claude/RULES.md` for this repository. The global rules remain mandatory. If a rule conflicts, the stricter rule wins.

## Project Identity

- This repository implements the Memory Bank skill: shell scripts, Python helpers, hooks, agent prompts, adapters, commands, docs, and tests for `.memory-bank/` workflows.
- The project is infrastructure code. Preserve deterministic behavior, portability, and cross-agent compatibility over clever abstractions.
- Public behavior is defined by scripts in `scripts/`, hooks in `hooks/`, command docs in `commands/`, adapters in `adapters/`, and tests in `tests/`.

## Required Workflow

- Start every substantive task by reading `status.md`, `checklist.md`, `roadmap.md`, and `research.md`.
- Use the active plan in `.memory-bank/plans/` as source of truth. Do not add off-plan implementation work unless the user explicitly changes scope.
- Update `checklist.md` immediately when a plan stage is completed.
- Before closing planned work, run `/mb verify` and satisfy all CRITICAL findings.
- Keep `progress.md` append-only. Never rewrite historical entries.

## Protected Paths

- Do not edit `.env`, secret files, GitHub workflow files, Docker, Kubernetes, Terraform, or release automation without an explicit user request.
- Treat `install.sh`, adapter install paths, hook registration, and package metadata as release-sensitive. Changes require tests that prove idempotency and uninstall safety.
- Do not remove or rewrite user Memory Bank content outside the specific task scope.

## Architecture Rules

- Shell dispatchers should stay small and deterministic. Shared shell behavior belongs in `_lib.sh` or a narrowly named helper script.
- Python modules should contain parseable, testable logic. Keep CLI argument parsing separate from core functions when behavior grows.
- Hooks must fail open unless the rule is explicitly a blocking guard. Blocking hooks must return clear exit codes and actionable stderr.
- Adapters must be host-specific at the boundary and share common logic through `adapters/_framework.sh` where possible.
- Commands and agent prompts are product contracts. Keep command docs aligned with scripts and tests.
- Cross-agent support must not assume Claude Code only. Preserve OpenCode, Codex, Cursor, Pi, Windsurf, Cline, and Kilo semantics when touching shared install or adapter logic.

## TDD And Tests

- New logic requires tests first. Prefer focused contract tests before implementation.
- Shell behavior is covered by bats tests under `tests/bats/` or `tests/e2e/`.
- Python behavior is covered by pytest tests under `tests/pytest/`.
- Adapter or hook changes require tests for the exact generated path, permissions, idempotency, and failure mode.
- Documentation-only changes must still run the relevant doc or registration tests when they affect command text, skill metadata, agent prompts, or user-facing contracts.
- Do not mark a stage done until the plan DoD command or the closest available focused test has run green.

## Verification Commands

- Preferred full verification: `PATH="$PWD/.venv/bin:$PATH" bash scripts/mb-test-run.sh --dir . --out json`.
- Focused shell verification: `PATH="$PWD/.venv/bin:$PATH" bats <test files>`.
- Focused Python verification: `PATH="$PWD/.venv/bin:$PATH" pytest <test files>`.
- Rules verification: `bash scripts/mb-rules-check.sh` with the relevant baseline or changed-file scope.
- If a command cannot run in the local environment, record the exact reason and the narrower checks that were run instead.

## Coding Standards

- Keep scripts POSIX-conscious where practical, but use bash intentionally when the existing script does.
- Quote shell variables unless word splitting is required and documented by the surrounding code.
- Prefer explicit case branches and simple helper functions over dense shell expressions.
- Use atomic writes for generated Memory Bank files when a script rewrites user data.
- Preserve existing file permissions for hooks and executable scripts. New executable scripts must be tested for executable bit expectations.
- Avoid placeholder text in production docs and prompts. If a generated scaffold intentionally contains fill-in hints, tests must assert that the hint belongs only to the scaffold output.

## Memory Bank Data Rules

- Core files are lowercase: `status.md`, `roadmap.md`, `checklist.md`, `backlog.md`, `research.md`, `progress.md`, `lessons.md`.
- `roadmap.md`, `status.md`, and `checklist.md` must remain consistent with active and done plans.
- Plan stages use `<!-- mb-stage:N -->` markers. Keep markers stable because scripts parse them.
- Active plan blocks use `<!-- mb-active-plans -->` markers. Do not reintroduce singular legacy markers except in migration fixtures.
- Keep archived or legacy uppercase names only inside explicit migration tests and historical references.

## Documentation Rules

- Update docs when changing command behavior, hook behavior, adapter contracts, CLI flags, or public output.
- User-facing examples must be copy-paste ready and must not mention unavailable commands.
- Keep generated docs and skill descriptions consistent across `SKILL.md`, `commands/`, `CLAUDE.md`, and adapter guidance.

## Release And Compatibility

- Native Pi uses exactly `@tintinweb/pi-subagents@0.26.3` (AGR-116), not a range or `latest`. Change the pin only with owner approval, in the requirements, installer, loader and tests together. Before release, verify one Tintin service with both the global Memory Bank skill and native extension loaded in ordinary Pi.
- Default behavior must remain backward compatible unless the active plan explicitly permits a breaking change.
- New flags, environment variables, or config keys must be opt-in by default unless the plan says otherwise.
- Cross-platform behavior matters: macOS and Linux differences in casing, permissions, `stat`, `date`, and TAP output must be tested or handled explicitly.
- CI baseline is a gate for feature waves. Do not start feature-wave implementation while the active CI baseline plan has open blocking DoD.

