fix(keeper): separate deterministic proactive cycles from visible outcomes
## Problem

Keeper proactive runtime currently conflates two different facts:
- a deterministic autonomous proactive cycle was scheduled and executed
- the model produced visible text or tool output on that cycle

That makes silent proactive turns look like the proactive loop stopped, and it forces migration code to guess historical visibility from legacy fields.

## Desired behavior

- record proactive cycle execution as deterministic runtime state
- record visible output as a separate outcome/state surface
- avoid heuristically inferring visible-history fields during legacy JSON migration
- make dashboard/status surfaces report silent cycles explicitly instead of treating them as missing activity

## Notes

This issue tracks the strict boundary between deterministic scheduler state and nondeterministic model results in keeper proactive execution.

### Additional contract requirements

# Contract clarifications for keeper proactive runtime separation

The keeper proactive runtime, the legacy metadata migration, and the keeper
status/dashboard surfaces must satisfy the following observable requirements.
All serialized member names and outcome labels below are part of the tested
contract.

## Deterministic cycle state vs. visible output state

- Each turn is classified from its world observation: a turn triggered only by
  scheduled proactive execution (no pending mentions and no pending board
  events) is a scheduled proactive cycle; a turn triggered by pending mentions
  or pending board events is a reactive turn.
- Executing a scheduled proactive cycle increments the executed-cycle counter
  and refreshes the executed-cycle timestamp, regardless of whether the model
  produced any visible output on that cycle. A cycle that produced neither
  visible text nor tool output ("silent cycle") still counts as an executed
  cycle and resets the proactive cooldown anchor, so an immediate second
  proactive cycle is not eligible.
- Reactive turns never increment proactive cycle counters or refresh proactive
  cycle timestamps, even when they produce visible output, and even when they
  fail. A failure recorded while outside a scheduled proactive cycle leaves
  all proactive cycle execution state untouched.
- Visible output is tracked separately from execution: a separate visible
  cycle count and visible timestamp advance only when a scheduled proactive
  cycle actually produced visible text or tool output.

## Serialized status surface

The persisted keeper metadata JSON and the keeper status payloads built from
it must expose the proactive visibility surface through the serialized members
`proactive_visible_count_total` (integer), `last_visible_proactive_ts`
(number, epoch seconds), and `last_proactive_outcome` (string).

`last_proactive_outcome` carries the classification of the most recent
executed scheduled proactive cycle: `silent` (no visible output),
`text_response` (visible text only), `tool_use` (tool calls only),
`mixed_response` (both visible text and tool calls), or `error` (the cycle
failed). When no scheduled proactive cycle has executed since the metadata was
created or migrated, the outcome is `unknown` (or `never_started`). When a
keeper is inside the proactive cooldown window, the status surface must report
a keeper whose most recent proactive cycle was silent explicitly as silent
(i.e., visibly mention the silent cycle), clearly distinguishable from the
status shown when the most recent cycle produced visible output.

## Legacy migration

When loading legacy metadata that predates the visibility surface (it carries
only `proactive_count_total` and `last_proactive_ts`), the runtime must not
backfill or heuristically infer visibility fields from the legacy cycle
fields. After migration, `proactive_visible_count_total` is `0`,
`last_visible_proactive_ts` is `0.0`, and `last_proactive_outcome` is
`unknown`, regardless of the preserved legacy cycle count and timestamp.
