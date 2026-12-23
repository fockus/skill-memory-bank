Split clear no-Aspire server tests into Grace.Server.Unit.Tests
## Objective

Create `src/Grace.Server.Unit.Tests`, move clear no-Aspire server/unit coverage out of `src/Grace.Server.Tests`, add the new project to `src/Grace.slnx`, and make `scripts/validate.ps1 -Fast` run it.

## Context and evidence

- Parent epic: #166.
- `src/Grace.Server.Tests/Grace.Server.Tests.fsproj` currently compiles `AspireTestHost.fs`, `General.Server.Tests.fs`, HTTP integration files, and unit-shaped files in one assembly.
- The same project references `Aspire.Hosting.Testing` and `Grace.Aspire.AppHost`, which makes every test in the assembly integration-shaped even when individual tests are deterministic and no-Aspire.
- Fast validation currently excludes all server coverage because `Grace.Server.Tests` is only added for `-Full`.

## Owned paths

- `src/Grace.Server.Unit.Tests/**`
- `src/Grace.Server.Tests/Grace.Server.Tests.fsproj`
- Clear no-Aspire test files moved from `src/Grace.Server.Tests/**`
- `src/Grace.slnx`
- `scripts/validate.ps1`

## Forbidden or sensitive paths

- `src/Grace.Aspire.AppHost/**`
- `.github/workflows/**`
- Product implementation projects outside test project references unless this issue is updated first.
- `src/Grace.Server.Tests/AspireTestHost.fs` and shared integration setup files except removing compile membership is explicitly needed and justified.

## Risk surfaces

- Storage, Cosmos DB, Service Bus, Redis, or Aspire
- Server or API contract
- Orleans actor behavior
- Docs or workflow

## Validation profile

- `server-api`

## Public behavior under test

- Boundary: repository validation workflow and server test project membership.
- Behavior: `pwsh ./scripts/validate.ps1 -Fast` runs `Grace.Server.Unit.Tests` without starting Aspire, while `Grace.Server.Tests` remains Full-only.
- RED evidence expected: before implementation, `dotnet test --configuration Release --no-build src/Grace.Server.Unit.Tests/Grace.Server.Unit.Tests.fsproj` fails because the project does not exist.

## Minimum detail gate

Invariant tuple:
- Actor/workflow/test boundary: no-Aspire server tests are owned by `Grace.Server.Unit.Tests`; Aspire-backed HTTP/resource tests are owned by `Grace.Server.Tests`.
- Identity dimensions: a moved test remains the same NUnit test by name and assertion intent; a test is unit-eligible only when it has no AppHost, Aspire, HTTP endpoint, emulator, Service Bus, Redis, blob storage, or `Grace.Server.Tests.Services` dependency.
- Source of truth: `.fsproj` compile membership plus validation script project list.

Forbidden implementation shapes:
- Do not copy `Aspire.Hosting.Testing`, `Grace.Aspire.AppHost`, `AspireTestHost`, or `Grace.Server.Tests.Services` into the unit project.
- Do not delete integration tests because unit tests look similar.
- Do not rename `Grace.Server.Tests` to `Grace.Server.Integration.Tests` in this slice.
- Do not change runtime/product code to make tests compile.

Expected tests:
- Focused `dotnet test` for `Grace.Server.Unit.Tests`.
- `pwsh ./scripts/validate.ps1 -Fast` proving the new project runs in Fast.
- Negative dependency scan over `src/Grace.Server.Unit.Tests`.

High-risk adversarial examples:
- A file marked `[<Parallelizable>]` still calls HTTP or shared integration services.
- An actor-oriented test secretly depends on runtime services or AppHost transitive setup.
- A moved test disappears from both project files due to F# compile-order edits.
- Fast validation becomes Docker/Aspire-dependent through transitive references.

## Expected validation

- `dotnet tool run fantomas --check <touched F# files>` or format touched files before tests.
- `dotnet test --configuration Release --no-build src/Grace.Server.Unit.Tests/Grace.Server.Unit.Tests.fsproj`
- `pwsh ./scripts/validate.ps1 -Fast`
- Negative scan for: `Aspire.Hosting.Testing`, `Grace.Aspire.AppHost`, `AspireTestHost`, `Grace.Server.Tests.Services`, `Services.Client`, `HttpClient`, `PostAsync`, `GetAsync`, `SendAsync`, `ServiceBus`, `Azure.Storage.Blobs`, and emulator resource names.
- `git diff --check`

## Docs impact

- Create `src/Grace.Server.Unit.Tests/AGENTS.md` only if not deferred to the docs/final-audit slice.
- Note any guidance drift that Slice E must reconcile.

## Definition of done

- New project exists and builds/tests.
- New project is listed in `src/Grace.slnx`.
- Fast validation includes `Grace.Server.Unit.Tests`.
- Clear no-Aspire files are moved and remain discoverable.
- `Grace.Server.Tests` still owns integration setup and remains Full-only.
- Validation and negative-scan evidence are recorded on the PR.
- Worker commits and pushes the branch, opens a ready-for-review PR, and a fresh local review-only sibling subagent reports no issues.

### Additional contract requirements

# Test visibility scope for the server unit test project

- `src/Grace.Server.Unit.Tests/Grace.Server.Unit.Tests.fsproj` builds as a distinct test assembly named `Grace.Server.Unit.Tests`. It is a separate assembly from the existing `Grace.Server.Tests` test assembly; the moved tests execute in the new assembly, not in the old one.
- In addition to the owned paths listed in the issue, solutions are permitted to make narrowly scoped, non-runtime project metadata changes in the production project files referenced by the unit test project. Specifically, those project files may grant the `Grace.Server.Unit.Tests` test assembly friend access to their internal (non-public) surface, so that the relocated tests can compile against it. Any such entries are compile-time assembly-visibility metadata only.
- These metadata changes must not alter any runtime behavior of production code: no product source files may be modified, no runtime logic may change, and no new runtime dependencies may be introduced into production projects to make the tests compile. Production behavior changes remain prohibited.
