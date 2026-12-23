refactor: remove hardcoded LLM model names, use provider-level defaults
## Problem

39 hardcoded model names across lib/ (e.g., `glm-4.7`, `gemini-2.5-pro`, `claude-sonnet-4-5-20250929`, `gpt-5`). These break when models are deprecated or renamed.

## Current (broken)

```ocaml
[HIDDEN]
```

## Target

Default should be **provider** (e.g., `glm`, `gemini`, `claude`), not specific model versions. Provider resolves the current model at runtime.

## Affected files

| File | Count | Type |
|------|-------|------|
| `env_config_governance.ml` | 6 | Default values (highest risk) |
| `provider_adapter.ml` | 8 | Model spec construction |
| `lodge_cascade.ml` | 6 | Cascade chain building |
| `llm_types.ml` | 2 | Default model_spec records |
| `chain_stats.ml` | 5 | Price table |
| `council/router.ml` | 4 | Tier routing |
| Others | 8 | Various consumers |

## Approach

[HIDDEN]

### Additional contract requirements

# Provider-level model defaults

Built-in cascade defaults select provider families rather than version-specific
model identifiers. In particular, the fallback safety net for an unknown
cascade and for every named built-in cascade must select the GLM provider and
defer its concrete model choice to runtime provider resolution.

A provider default may be represented by an empty configured model identifier
or by that provider's canonical name. Explicit provider/model configuration
continues to select the supplied model. Provider availability and pricing must
classify current or renamed models by provider family rather than require a
fixed list of versioned names.

Locally hosted models (llama, ollama) may appear in cascades with explicit
versioned identifiers; when no locally hosted model is configured, a cascade
that would lead with one degrades gracefully to its provider-only safety net.
