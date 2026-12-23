merge on FlexiSummary
If two `FlexiSummary`s have the same iter_indices and chain_indices, but different stat indices, we should be able to merge them.

In principle one may want to merge along different axes, but I think this is the main use case. For example, you can do

```julia
chain = ...

merge(mean(chain), hdi(chain; prob=0.95, split_interval=true))
```

and that would easily replicate the behaviour of tidybayes' (for example) `mean_hdi`.

### Additional contract requirements

## Merging `FlexiSummary` objects

`Base.merge` is extended to `FlexiSummary`, with the following observable behavior:

- Two summaries can be merged provided that, for every collapsed dimension axis that both summaries retain, their iteration indices are equal and their chain indices are equal. If either the retained iteration indices or the retained chain indices differ, `merge` throws a `DimensionMismatch`. A summary collapsed along an axis has no indices for that axis, so such a collapsed axis places no equality constraint on the other summary for that axis.
- The merged summary contains the union of the keys of the input summaries and the union of their statistic names.
- Where a key is present in both summaries with the same statistic, the value from the later (rightmost) summary takes priority. Likewise, when a statistic name appears in both summaries, the later summary's values for that statistic take priority.
- When a key/statistic combination is present in only one of the input summaries, indexing the merged summary at that combination for the summary that lacks it yields `missing`.
- If both summaries have a statistic dimension marked as dropped (e.g. each summary was produced with a single statistic whose statistic dimension was dropped), then: if both summaries contain exactly the same statistic name, the merged summary also has its statistic dimension dropped; if the statistic names differ, the merged summary retains its statistic dimension over the combined statistic names.
- For a summary collapsed over iterations, the merged result likewise has `iter_indices(merged) === nothing`; for a summary collapsed over chains, `chain_indices(merged) === nothing`. Retained indices are preserved in the merged result.
- When the input summaries have different key types (for example `FlexiSummary{Symbol}` and `FlexiSummary{String}`), `merge` emits a warning mentioning "different key types" and returns a summary whose keys are promoted so that all original keys (with their original types) can still be accessed on the result.
- `merge` accepts three or more summaries, combining them as by successive pairwise merges.
