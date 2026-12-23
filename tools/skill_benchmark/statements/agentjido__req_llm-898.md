V1: Harden canonical tool exchange contracts
Parent tracker: #829
Roadmap: [ReqLLM 1.x roadmap](https://github.com/agentjido/req_llm/blob/main/ROADMAP_V1.md) (pending merge)

## Outcome

Harden the existing `ReqLLM.Tool`, `ReqLLM.ToolCall`, and `ReqLLM.ToolResult` values into a provider-independent exchange contract without executing a loop.

## Compatibility

**V1 additive — existing tool definitions, callbacks, messages, result values, and provider behavior remain supported.**

## Scope

- Reuse `Tool.execute/2` input validation and expose raw/validated arguments plus explicit valid, invalid, unknown, provider-executed, and provider-native states where missing.
- Preserve invalid and unknown calls as inspectable data while preventing accidental execution.
- Keep `ToolResult.output` as application-visible data and `ToolResult.content` as model-facing content, documenting text, JSON, error, file, image, and provider-native forms.
- Preserve existing builtin/provider-executed tool markers and provider metadata.
- Keep individual tool execution helpers explicit and single-call.

## Out of scope

- New parallel tool call/result structs.
- Automatically executing tool calls or starting a follow-up model request.
- Loop termination, approvals, memory, durability, MCP runtime, or provider wire refactors.

## Acceptance criteria

- [ ] Current provider tool calls can be handled without provider-specific branching.
- [ ] Invalid or unknown calls are inspectable and cannot execute accidentally.
- [ ] Application output and model-facing content can differ explicitly.
- [ ] Existing callbacks and round trips remain compatible.
- [ ] Provider-executed/native tools remain distinguishable from application tools.

## Validation

- [ ] Run Tool, ToolCall, ToolResult, validation, callback, invalid/unknown, builtin, parallel, and round-trip tests.
- [ ] Run OpenAI, Anthropic, and multimodal tool-result replays.
- [ ] Run mix test and mix quality.

## Pull request boundary

This issue closes through exactly one pull request containing the implementation or focused contract document, direct tests, and directly affected documentation. Unrelated provider migrations and cleanup are excluded.

Proposed squash title: `feat: harden canonical tool exchange contracts`

## Dependencies

Depends on #845.

### Additional contract requirements

## Public interface additions and refinements

The hidden tests exercise the following observable behaviors. Any valid
implementation must satisfy them; the existing public APIs and behaviors
remain unchanged.

### `ReqLLM.Tool.validate_input/2`

- `Tool.validate_input(tool, input)` validates `input` against the tool's
  parameter schema without invoking the tool's callback. The callback is
  never called by this function.
- On success it returns `{:ok, validated}` where `validated` is a map with
  atom keys reflecting key normalization and schema defaults (for example, a
  parameter declared with a `default` is present in the returned map even if
  omitted from the input).
- On schema-validation failure it returns `{:error, error}` with the same
  error value (a validation exception) and message that
  `Tool.execute(tool, input)` returns for the same input.
- When `input` is not a map, it returns `{:error, error}` where `error` is
  an invalid-parameter exception; the callback is never invoked.

### `ReqLLM.ToolCall.provider_native?/1`

- Returns `true` when a tool call's non-wire metadata (attached via
  `ToolCall.put_metadata/2`) contains a truthy `:provider_native` (or
  `"provider_native"`) marker; returns `false` for a `nil` or `false`
  marker.
- The marker value may be any truthy term (atom, string, map, or `true`).
- A call created with `ToolCall.new_builtin/3` (a provider-executed builtin)
  is not provider-native unless it also carries the provider-native
  metadata marker; the two markers are independent.
- Attaching provider-native metadata via `put_metadata/2` must not change the
  provider wire encoding of the call: its JSON encoding contains no
  metadata or provider-native keys.

### `ReqLLM.ToolCall.resolve/3`

- `ToolCall.resolve(call, available_tools, opts \\ [])` inspects a single
  call against a list of application `ReqLLM.Tool` values and returns a
  resolution map. It never invokes any tool callback.
- The resolution map always contains these keys: `:state`, `:call` (the
  original call), `:id`, `:name`, `:tool` (the matched tool or `nil`),
  `:raw_arguments` (the original JSON arguments string), `:arguments`
  (decoded string-keyed argument map, or `nil` when undecodable),
  `:validated_arguments` (validated atom-keyed map, or `nil`), `:metadata`
  (the call's metadata map), and `:error` (`nil` on success).
- `:state` is one of `:valid`, `:invalid`, `:unknown`,
  `:provider_executed`, or `:provider_native`. Classification precedence is:
  provider-executed builtin first, then provider-native marker, then
  application-tool resolution. A call carrying both the builtin marker and
  the provider-native marker is classified as `:provider_executed`.
- Provider-executed and provider-native calls have `state`
  `:provider_executed`/`:provider_native` with `tool: nil`,
  `validated_arguments: nil`, and `error: nil`; any decodable arguments are
  still exposed for inspection.
- A call whose name matches an application tool is `:valid` when its
  arguments decode to a map and pass the tool's input validation; the
  resolution exposes the raw, decoded, and validated arguments.
- A call whose arguments fail JSON decoding, decode to a non-map value, or
  fail schema validation is `:invalid`; the error is the underlying
  decode/validation exception and `validated_arguments` is `nil`.
- A call whose name matches no application tool is `:unknown` with an
  invalid-parameter error whose message identifies the missing tool name.
- Argument JSON decoding follows the same tolerant repair behavior as
  `ToolCall.args_map/2` (for example, trailing commas are repaired) and can
  be disabled with `json_repair: false`, in which case malformed JSON
  yields an `:invalid` resolution. All other decode options accepted by
  `args_map/2` are likewise accepted.

### `ReqLLM.ToolCall.execute/3`

- `ToolCall.execute(call, available_tools, opts \\ [])` executes one
  resolved call. It accepts the same options as `resolve/3`.
- The tool callback is invoked exactly once, with the validated arguments,
  and only when the resolution state is `:valid`. Results and error values
  returned by the callback are propagated with the existing
  `Tool.execute/2` contract (`{:ok, value}` or `{:error, value}`).
- Calls whose resolution state is `:invalid`, `:unknown`,
  `:provider_executed`, or `:provider_native` return `{:error, resolution}`
  where `resolution` is the full resolution map, and no callback is
  invoked; executing such a call must not execute any other tool either.

### `ReqLLM.ToolResult`

- `output` is application-visible data and `content` is model-facing
  content. The two may intentionally differ and are independently
  inspectable; `content` may hold text, JSON-derived text, error text,
  file/image content parts, or provider-native content part shapes.
- `ReqLLM.Context` tool-result message helpers preserve a `ToolResult`'s
  explicit `content` as the message content, record the raw `output` in
  message metadata (retrievable via `ToolResult.output_from_message/1`),
  and preserve any other `ToolResult` metadata entries in the message
  metadata.
- Whether a normalized tool message carries explicitly supplied model-facing
  content (as opposed to content derived from `output`) can be
  distinguished from the message alone; tool results normalized without
  explicit content must not be reported as carrying explicit content.
- Provider request encoders prefer explicitly supplied model-facing content
  over the derived application `output` when replaying tool-result messages
  (e.g. OpenAI Responses `function_call_output` string, Google Gemini
  `functionResponse` payload, Anthropic `tool_result` blocks). Providers
  that already serialize non-empty message content directly are unaffected.
  When only `output` is present, the existing encodings are unchanged:
  map/list outputs encode as structured values, other outputs as text.
- OpenAI, Anthropic, and Google tool-result encodings remain
  provider-independent at the `ReqLLM.Context` level: the same message
  round-trips through each provider's request encoding without
  provider-specific branching.

### Existing behaviors preserved

- `ToolCall.new_builtin/3` and `ToolCall.builtin?/1` continue to mark and
  detect provider-executed builtin calls.
- `ToolCall.put_metadata/2` and `ToolCall.metadata/1` continue to attach,
  merge, and read non-wire call metadata.
- `Tool.execute/2` input validation, callback invocation, and result
  contracts are unchanged.
