Destructuring bindings in contracts: `where` / `whenever` (use full assertion syntax on nested values)
**Type: feature idea — user-requested.** Captured from a design discussion while dogfooding Bond in Photon (2026-06-29). Design is settled; implementation not started. Will be done Mikado-style.

## Motivation

Writing assertions on **nested data structures** is the most awkward part of using Bond today. The `<~` pattern-match operator (`Bond.Predicates.<~/2`) binds names in its pattern, but those names **do not escape** the expression — `<~` expands to a `match?`/`case`, so the bindings are trapped. The only handle you get on a destructured value is a `when` guard *inside* the pattern, and guards are a closed sublanguage: no `exists`/`forall`, no remote calls (`Enum.any?`, `String.starts_with?`), no comparisons against computed values.

So a contract that wants to assert something about a value buried in (say) a list inside a map inside a tuple has no good option. You either cram everything legal into a `when` guard, or you drop the assertion you actually wanted.

A survey of Photon turned up **17 contract sites** hitting this wall. Two shapes dominate:

- **Guard-trapped bindings** — e.g. `cache_invalidator.ex`, `oauth.ex`, `cognito_auth.ex`, `lambda_encoder.ex`, `secure_path.ex`, `clip_encoding.ex`: everything is crammed into a `when` guard because the bound name can't be used in a real assertion.
- **`elem(result, n)` repetition** — e.g. `s3/presign.ex` (`elem(result, 1).urls`, `elem(result, 1).chunk_size`…), `exchange.ex` (`elem(result, 0)`/`elem(result, 1)` four times): no way to bind once, so they re-extract on every line.

The motivating example (Photon `Photon.Video.CacheInvalidator`):

```elixir
# today — `new_keys` is bound but trapped; can only be constrained via a guard
@post ({:noreply, %{keys: new_keys, timer: timer}} when is_reference(timer)) <~ result
# wanted, but impossible — `exists` is not guard-legal and `new_keys` isn't in scope:
#   exists(k <- new_keys, k.key == "a")
```

The goal (broadly stated): **any contract should be able to use Bond's full assertion syntax on names bound by another part of the contract.**

## Proposed design: `where` / `whenever`

Two new contract forms that destructure a value and **scope the bound names to a set of ordinary (optionally-labelled) assertions** which may use Bond's full assertion syntax. They differ only in what happens when the value does **not** match:

- **`where(<pattern> = <source>)` — assert the shape.** If `source` doesn't match `pattern`, that's a **contract violation** (reported like any failed assertion). On match, the names bind and the scoped assertions must hold. Use for single-shape returns where a wrong shape *is* a bug.
- **`whenever(<pattern> <- <source>)` — conditional on the shape.** If `source` doesn't match, the group is **vacuously satisfied** (nothing to check). On match, the scoped assertions must hold. Use for multi-shape returns (`{:ok, _} | {:error, _}`).

Both wrap **only the binding**; the scoped assertions follow as normal `@pre`/`@post`/… arguments, so they are *optionally labelled* exactly like every other Bond contract:

```elixir
# where (assert the shape, =), bare assertions
@post where({:noreply, %{keys: new_keys, timer: timer}} = result),
      is_reference(timer),
      has_key: exists(k <- new_keys, k.key == "a")

# whenever (conditional, <-), labelled assertions
@post whenever({:ok, %{urls: urls, chunk_size: cs}} <- result),
      url_count:      length(urls) == max(1, ceil(filesize / @chunk_size)),
      chunk_sized:    cs == min(@chunk_size, filesize),
      chunk_positive: cs > 0

# mixed bare + labelled, just like any other Bond contract
@post whenever({:ok, x} <- result),
      is_list(x),
      nonempty: x != []
```

### Why two keywords (not one keyword + arrow)

An earlier iteration used a single keyword (`given`) with `=`/`<-` choosing the semantics. We rejected it: the two behaviours differ a *lot* (silently-skip vs hard-fail), but a single keyword distinguished only by `=`/`<-` gives that heavy semantic difference far too little **syntactic weight** — easy to miss in a source-review skim, and impossible to render clearly in generated docs (prose has no crisp split for "asserted shape" vs "conditional shape"; "is" vs "matches" is too subtle, and rendering the literal arrow just moves the subtlety onto symbols).

Two keywords make the distinction **lexical** — a different *word*, identical in source and docs — so it reads obviously in both. The arrow then **reinforces** rather than carries: `where` pairs with `=`, `whenever` with `<-`, and a mismatched pair is a compile error.

`where` (mathematical "where x = …", definitional) and `whenever` ("in every case where…", conditional) were chosen over `given`, `matching`, `bind`. `whenever` is the workhorse — most Photon sites are the conditional `{:ok,_} | {:error,_}` shape.

### Semantics & rules (v1)

- **Arrow is fixed per keyword:** `where` requires `=`, `whenever` requires `<-` (compile error otherwise). The arrow reinforces the keyword; it is not an independent knob.
- Because `whenever` is vacuous on mismatch, **case analysis is one `whenever` per shape** — no `or {:error, _} <~ result` boilerplate. Non-matching lines simply don't fire:
  ```elixir
  @post whenever({:ok, payload} <- result, valid: valid_payload?(payload))
  @post whenever({:error, reason} <- result, known: reason in [:timeout, :refused])
  ```
- Bound names are **local to the `where`/`whenever` group** — they do not leak to other `@post` lines. Cross-kind (pre→post) value bridging stays the job of `old/1`.
- These are **top-level contract forms**, not sub-expressions nested inside `or`/`~>`. Case analysis is expressed with multiple lines (above). (Could be revisited later.)
- Work uniformly in `@pre`, `@post`, `@invariant`, `@state_invariant`, `@transition_invariant`, and `check`. In `@pre` they bind from arguments; in `@state_invariant` from `state`; etc.
- `<~` is unchanged — it remains the pure boolean match (no leak), still usable inside `~>`. `where`/`whenever` are its binding cousins.

### Documentation rendering

Inner entries are first-class assertions (each with its own label + `code`), so `Bond.Compiler.ContractDocs` renders them as normal lines, grouped under a header whose leading word makes the semantics obvious:

```
#### Postconditions

    where result is {:noreply, %{keys: new_keys, timer: timer}}:
      is_reference(timer)
      has_key: exists(k <- new_keys, k.key == "a")

    whenever result matches {:ok, %{urls: urls, chunk_size: cs}}:
      url_count:      length(urls) == max(1, ceil(filesize / @chunk_size))
      chunk_sized:    cs == min(@chunk_size, filesize)
      chunk_positive: cs > 0
```

(`where` → "result is …"; `whenever` → "result matches …" — but the leading keyword, not the verb, is the cue.)

## Syntax rationale (decisions already made)

- **Prefix `where(binding)`/`whenever(binding)` + trailing assertions** (rather than everything inside the call) — keeping the assertions inside forced *labelled* assertions (Bond's are optionally labelled) and read awkwardly (a long parenthesised list with a dangling close-paren). The prefix form keeps assertions as ordinary `@post` args → optional labels for free, and a tight close-paren right after the source. Verified parseable: `@post whenever(p <- s), a, b: c` parses as `{:post, _, [{:whenever, _, [{:<-, _, [p, s]}]}, a, [b: c]]}` (same shape as the tested `given` prototype).
- **Two keywords + reinforcing arrow** — see "Why two keywords" above.
- **No `do…end` block** — `do` connotes *action*; these are declarations. A block also has nowhere to put labels, so docs would render an opaque, label-less blob.

[HIDDEN]

## Fit

Strong, low-risk ergonomics over the existing engine — no new runtime module, `<~` untouched, no change to `@post`'s existing arity rules (only new, more-specific leading clauses). Directly removes the single most-cited friction from dogfooding (17 Photon sites).

## Related

- `Bond.Predicates.<~/2` (the limitation this addresses), `Bond.Compiler.Assertion`, `Bond.Compiler.ContractDocs`.
- Future-directions epic #37.
- Quantified assertions `forall`/`exists` (#32) compose naturally inside `where`/`whenever` bodies.

### Additional contract requirements

For each evaluation of a `where` or `whenever` group, evaluate its source once and use that value both to determine whether the pattern matches and to evaluate every scoped assertion.
