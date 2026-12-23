SHACL specs + tests
As we discovered in #194, it makes sense to implement SHACL tests for DanNet which can be used to validate incoming data as part of the curation. These same tests can of course be used independently of the new WordNet editing UI (e.g. as integration tests), so it makes sense to separate this bit into an independent issue.

### Additional contract requirements

The SHACL validation feature shipped for this task must provide the following
publicly observable contract.

## Validation scope

* The SHACL shapes only target entities whose IRI lies in the DanNet data
  namespace `https://wordnet.dk/dannet/data/` (the `dn:` prefix). Entities
  from other namespaces are never targeted and must not affect whether a
  graph conforms.
* Lexical entries (`ontolex:LexicalEntry`, and its DanNet subtypes
  `ontolex:Word` and `ontolex:MultiwordExpression`): each entry must have an
  `rdfs:label`, a `wn:partOfSpeech`, at least one `ontolex:sense`, and exactly
  one `ontolex:canonicalForm` that is not a literal.
* Lexical senses (`ontolex:LexicalSense`) must have an `rdfs:label`.
* Synsets (`ontolex:LexicalConcept`) must have an `rdfs:label`.
* A synset must not be its own `wn:hypernym` and two synsets must not be
  `wn:hypernym`s of each other; violations of these rules block (severity
  `:sh/Violation`).
* A synset whose `wn:hypernym` is lexicalized by words of a different part of
  speech is reported, but only with severity `:sh/Warning`; such a warning
  appears as an entry in the result and never blocks a write or an export.

## Validation functions

All functions below are in the namespace `dk.cst.dannet.db.shapes`.

* `(validate graph)` validates a Jena graph against the default shapes for
  the asserted graph and returns a plain-data result map with at least:
  * `:conforms?` — boolean: a graph conforms exactly when validation reports
    nothing, so any reported entry — including an entry with severity
    `:sh/Warning` — makes `:conforms?` false;
  * `:entries` — a vector of entry maps, one per reported violation or
    warning, each containing at least `:focus-node` (the checked entity),
    `:path` (the offending property for property shapes, `nil` otherwise),
    and `:severity`.
  * Any implementation-specific members of the result or entries (beyond
    those listed) are unspecified; tests must not rely on them.
* `(validate-node graph node)` validates only the single focus node `node`
  (a keyword denoting an entity IRI or an IRI string), ignoring violations of
  other nodes; it returns the same kind of result map.
* `(blocking? result)` returns true iff `result` contains entries with
  severity `:sh/Violation`; `:sh/Warning` and `:sh/Info` entries never block.
* `(validate-export! path)` validates a Turtle export file at `path` against
  the base shapes: it returns the result map when the blocking-violation
  counts stay within the known baseline of accepted violations for the live
  dataset, and throws an exception when any shape's blocking-violation count
  exceeds its baseline allowance. The export files contain `ontolex:Word`
  typed entries, so label-less exported words exceed the (zero) allowance
  for the entry shapes. The baseline accepts only a small number of specific,
  known anomalies (e.g. a small number of label-less `dn:` lexical senses, far
  fewer than 100).

## Classpath data

* The SHACL shapes themselves are Turtle resources on the classpath under
  `resources/schemas/internal/shapes/` (at minimum a shape set for the
  asserted base graph, conventionally `base.ttl`; further shape sets — e.g.
  for the inference model or for editorial gating — may extend it).
* A baseline of accepted blocking-violation counts (per shape) is kept as EDN
  data on the classpath, conventionally
  `resources/schemas/internal/shapes-baseline.edn`. Blocking-violation counts
  up to the baseline are tolerated; counts exceeding it are regressions.

## Integration

* `dk.cst.dannet.db.export.rdf/export-rdf-model!` writes an RDF model to a
  single-file export artifact (a plain `.ttl` file, or a zip archive of it,
  at the given path) and accepts a `:validate` option. When
  `:validate` is true, the Turtle about to ship is validated against the
  gating rules of `validate-export!`: when blocking violations exceed the
  baseline, the call aborts (throws); when they do not, the call completes
  and the artifact file exists afterwards. RDF exports of the `dn:` dataset
  are gated in this way.
