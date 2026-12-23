ADR-0001 DAG: CL4 manifest-download-reconstruction
## DAG sequencing

Node: CL4 manifest-download-reconstruction

Epic tracker: #108

Depends on:
- #100 - CL2 sdk-manifest-upload-no-global-dedupe

Unblocks:
- #103 - CL5 enable-manifest-default

Parallel-safe with:
- #101 - CL3 sdk-dedupe-discovery-claim

Do not start until:
- #100 - CL2 sdk-manifest-upload-no-global-dedupe is merged into main; if there are no dependencies, this issue may be claimed after the Epic is created.

## Objective

- Add manifest-backed download/reconstruction path in SDK/server while preserving current WholeFileContent downloads.

## Context and evidence

- Implements ADR-0001: docs/adr/0001-content-addressed-storage-contentblocks.md.
- This is one mergeable vertical slice in the ADR-0001 ContentBlock CAS DAG.
- [HIDDEN]
- Keep all Grace tests passing after the PR merges; do not leave main dependent on an unmerged sibling issue.

## Owned paths

- src/Grace.SDK/*
- src/Grace.CLI/Command/*
- src/Grace.CLI.Tests/*
- src/Grace.Server.Tests/*

## Forbidden or sensitive paths

- Any path outside Owned paths unless this issue is updated first
- .github/workflows/* unless explicitly named in Owned paths
- Unrelated ADR/design documents
- Unrelated user or agent worktree changes

## Risk surfaces

- SDK or client contract; Storage, Cosmos DB, Service Bus, Redis, or Aspire

## Validation profile

- sdk-client

## Public behavior under test

- Boundary / behavior: Manifest download resolves blocks, validates chunk hashes/ranges, reconstructs unencoded bytes, and rejects corrupt blocks.
- RED evidence expected: the first focused test should fail because this behavior is not implemented yet, not because of compile/setup noise.

## Path lease conflict score

- 2 - shared contracts or shared repo structure

## Conflict score reason

- This issue may overlap with adjacent DAG nodes through shared contracts or storage surfaces. Stay inside the owned paths above; if the implementation needs more, update this issue before editing new paths.

## Expected validation

- Focused TDD validation: RED reconstruct large binary/text and corrupt-block tests; GREEN focused SDK/server tests; run validate -Fast and validate -Full.
- Fast repo gate: pwsh ./scripts/validate.ps1 -Fast.
- Full gate: run pwsh ./scripts/validate.ps1 -Full when this issue touches Aspire, Azurite/blob storage, Cosmos DB, Service Bus, Redis, cross-service behavior, SDK end-to-end behavior, GC, or compaction.
- Formatting after F# edits: dotnet tool run fantomas --recurse . from ./src.

## Docs impact

- Document manifest download behavior in SDK/API docs if surfaced publicly.

## Definition of done

- Issue is claimed with planned write set, forbidden paths, validation profile, and conflict score.
- Issue-owned branch/worktree is created from latest origin/main.
- Focused RED test is committed or clearly shown before implementation.
- Implementation passes focused tests and required validation gates.
- Docs, OpenAPI, SDK/CLI help, or nearby AGENTS.md are updated when behavior or workflow changes.
- Ready-for-review PR is opened and linked to this issue.
- PR body records validation, docs impact, skipped validation with reason, residual risk, and follow-ups.
