[Feature]: Handle slightly broken JSON in structured outputs
### Feature Type

Provider feature extension

### Provider (if applicable)

_No response_

### Description

We sometimes see slightly broken JSON emitted from some models (e.g. `gemini-2.5-flash-lite`) even when defining a JSON response schema. Maybe we could integrate [JsonRemedy](https://github.com/nshkrdotcom/json_remedy) before we decode the model output to try repair any fixable issues?

### Example Usage

Ideally this would be transparent to the user with the ability to optionally disable it.

### Can you contribute this?

Yes, with guidance

### Additional contract requirements

Structured output from model providers may contain lightly malformed JSON
(for example a trailing comma after the last entry, content wrapped in a
markdown code fence, or delimiters missing at the end of the payload). The
library makes a best-effort attempt to repair such structured output before
decoding it, and this repair behavior is controllable by the caller.

Observable requirements:

- A boolean keyword option `:json_repair` controls the repair behavior.
  Repair is applied by default; passing `json_repair: false` keeps decoding
  strict. The base generation options schema exposed by
  `ReqLLM.Generation.schema/0` includes the `:json_repair` option declared
  as a boolean with a default of `true`.

- `ReqLLM.Generation.generate_object/4` honors `json_repair` end to end.
  This holds for tool-call based structured output, for content-based
  structured output, and for the Google Gemini family of models. With
  repair enabled, a lightly malformed structured-output payload (for
  example a trailing comma or a missing final delimiter) still yields the
  decoded object on the returned response; with `json_repair: false` the
  same payload is left untouched and the response object is `nil`.

- `ReqLLM.ToolCall.args_map/2` accepts an optional keyword list as its
  second argument and honors the repair option: with repair enabled, a
  lightly malformed arguments string decodes to its map; with
  `json_repair: false` the same string decodes to `nil`. `ReqLLM.ToolCall.find_args/3`
  accepts an optional keyword list as its third argument and applies the
  same behavior.

- `ReqLLM.Response.unwrap_object/2` accepts an optional keyword list as
  its second argument and honors the repair option: with repair enabled,
  lightly malformed JSON in the response text content (including JSON
  wrapped in a markdown code fence) decodes successfully; with
  `json_repair: false` a payload that is not valid JSON as-is returns
  `{:error, %ReqLLM.Error.API.Response{}}`.
- Repairing malformed JSON must preserve UTF-8 string values in the payload.

- The repair behavior is available in the library's standard test
  environment for every supported provider option set; no additional
  runtime setup or package dependency is required to exercise it.
