V1: Add namespaced provider options alongside legacy options
Parent tracker: #829
Roadmap: [ReqLLM 1.x roadmap](https://github.com/agentjido/req_llm/blob/main/ROADMAP_V1.md) (pending merge)

## Outcome

Accept provider-keyed option namespaces as the V1 migration bridge while retaining the current legacy option shape.

## Compatibility

**V1 additive/deprecation bridge — no legacy provider option is rejected solely because it uses the current shape.**

## Scope

- Define and document provider_options keyed by provider identity.
- Normalize legacy and namespaced forms once before planning and encoding.
- Give explicit per-call canonical options deterministic precedence.
- Reject or warn on foreign provider namespaces, collisions, and unknown namespace structure before I/O.
- Preserve provider-native escape hatches and existing valid legacy calls.

## Out of scope

- Rejecting all legacy flat options.
- Removing provider-specific options.
- Changing canonical option names unrelated to the bridge.
- Adding the V2 migration audit.
- Provider wire or callback refactors.

## Acceptance criteria

- [ ] Both documented forms work throughout V1.
- [ ] Precedence and collision rules are deterministic and documented.
- [ ] Foreign provider options cannot leak onto the selected surface.
- [ ] Legacy ambiguous input receives an actionable warning without silent behavior changes.
- [ ] The normalized shape is available to planning and providers exactly once.

## Validation

- [ ] Run option normalization, precedence, collision, and foreign-namespace tests.
- [ ] Run representative OpenAI, Anthropic, and compatible-provider replay scenarios.
- [ ] Run the public contract suite.
- [ ] Run mix test and mix quality.

## Pull request boundary

This issue closes through exactly one pull request containing the implementation, direct tests, fixture changes required by this scope, and directly affected documentation. Unrelated provider migrations or cleanup are excluded.

Proposed squash title: `feat: add namespaced provider options`

## Dependencies

Depends on #838.

## Roadmap audit refinement — July 16, 2026

The existing V1 shape is a flat keyword/map inside `provider_options`; it remains valid. Add the provider-keyed form as an outer namespace and normalize both once. Be explicit about hosted-provider identities such as Azure/OpenAI and Google Vertex/Gemini, and avoid warning on unambiguous legacy input merely to accelerate V2.

### Additional contract requirements

# Provider-Keyed Option Namespace Contract

This addendum defines the observable requirements for accepting and normalizing
provider-keyed option namespaces alongside the existing legacy `provider_options`
shape during ReqLLM 1.x.

## Accepted input shapes

- The legacy flat `provider_options` shape (keyword list or map) remains valid
  for every operation exactly as before. No otherwise valid legacy call may be
  rejected, and no warning may be emitted for unambiguous legacy input merely to
  accelerate migration.
- `provider_options` may additionally scope its entries under the selected
  ReqLLM provider identity as an outer namespace, in keyword or map form with
  atom or string keys, and both forms must produce the same effective options as
  the equivalent flat legacy form for the same operation.
- A key in the provider option position that matches a declared provider option
  must be treated as a flat provider option, never misread as a namespace.
- Namespace keys are always the selected ReqLLM provider identity: `azure` for
  Azure-hosted models, `google_vertex` for Vertex-hosted models, and
  `openrouter` for OpenRouter models; never the upstream protocol identity (for
  example `openai` or `google`) merely because the hosted service speaks a
  compatible wire format.

## Normalization and error handling

- Legacy and namespaced forms are normalized once, before request planning and
  encoding, so the canonical option set produced for a call never contains the
  provider namespace key itself.
- Requests are rejected before any I/O, with an actionable error, when:
  - a namespace keys options under a provider identity other than the selected
    one (foreign namespaces);
  - the selected namespace container is not a keyword list or map;
  - a namespace carries an unknown option key;
  - a purely canonical (top-level) option is misplaced inside a namespace, in
    which case the error names the option and its correct placement;
  - `provider_options` is supplied more than once, the same namespace appears
    more than once, or the same option key is duplicated within one namespace.
- Foreign namespaces must never be silently passed through as ordinary provider
  options, and their option values must not appear in processed options.
- Errors surfaced through the public request-planning diagnostic identify the
  offending namespace without echoing caller-supplied option values.

## Precedence and ambiguity

- An explicit top-level canonical option always wins over the same option
  supplied inside a provider namespace.
- When a flat legacy provider option and a namespaced provider option supply
  different values for the same option, the call must resolve to a documented,
  deterministic winner for that collision on every repeated invocation, and the
  collision must not pass silently: an actionable diagnostic (warning or error)
  must identify the colliding option key.
- The per-call `on_unsupported` policy applies to ambiguous input: `:error`
  surfaces the ambiguity as an error, and `:ignore` applies the deterministic
  resolution without emitting any warning about it.
- Providers that declare no provider-option schema may either preserve their
  native escape hatch for the selected namespace or reject undocumented option
  keys; whichever policy an implementation documents, namespaced input is
  treated consistently with equivalent legacy input under it, and foreign
  namespaces still surface as errors rather than being silently accepted.

## Tuple defaults

- Model tuples carrying provider-keyed namespace maps in their defaults remain
  valid; an applicable `provider_options` tuple default is forwarded unchanged
  into the call options.
