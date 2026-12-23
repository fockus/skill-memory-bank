Classify each block's route and blank span from the untyped syntax tree
## Parent

Sub-task of #96.

## What to build

`BlockLocator` decides how a Run will reach each `http { }` block in a script. The decision comes from the untyped syntax tree. It needs no type-check, no project load, and no NuGet resolution.

Each located block carries four new facts:

- the route: R1, R2 with the invocation it needs, or a refusal with its family and its reason,
- the span to blank when the block is **not** the target,
- the names of the enclosing nested modules, outermost first,
- the `private` keywords on the block's own path.

The `Statement` field and `enclosingStatementRange` go away. `BlockRunner` blanks the new `Blank` span in place of the `Statement` span.

A Run behaves as it behaves today after this ticket. This ticket produces the verdict only. The next ticket makes the Run consume it. The refusal-lens spec (#97) consumes the same verdict, which is why `classify` belongs beside the location that it reads.

The blank span is the smallest enclosing statement that can hold an expression. A module-level binding blanks its whole declaration, which keeps the value-leakage protection. A member or inner binding blanks its right side only, because a blanked `member _.Get() = …` leaves a type with no members, and that does not parse.

**Fixtures.** [HIDDEN]If it is not available, build the two fixtures from the position table in the spec. That table is the authority.

Full spec: [docs/spec/0002-reach-a-block-anywhere.md](https://github.com/tw0po1nt/FsHttp.Studio/blob/main/docs/spec/0002-reach-a-block-anywhere.md), Decisions 2 and 3, and the classify halves of Decisions 5 and 6.

## Acceptance criteria

- [ ] Extend `LocatedBlock` with `Route`, `Blank`, `Qualifier`, and `PrivateSpans`. Keep the name `LocatedBlock`.
- [ ] Remove the `Statement` field and `enclosingStatementRange`. Blank the `Blank` span in `BlockRunner`.
- [ ] Put the classification in `BlockLocator`. Keep the text building in `BlockRunner`.
- [ ] Decide each route from the untyped syntax tree alone. Do not type-check, load a project, or resolve a package.
- [ ] Consume an ancestor expression that starts at the same position as the block, before you classify.
- [ ] Do not consume a tuple expression. Its first element starts at the block and its second element does not.
- [ ] Route a bare expression statement to R1, at any module depth.
- [ ] Route a module-level binding at unit arity to R2, and derive its invocation from the head pattern.
- [ ] Accept only a type annotation or parentheses between an R2 binding and the block.
- [ ] Refuse each other position, and give it the family that the spec's table names.
- [ ] Write a refusal reason that a user can read. Do not interpolate an FCS type name.
- [ ] Read `private` on the binding and on its head pattern. A read of the binding alone misses `let private x = …`.
- [ ] Locate each `private` keyword. Do not compute its position from the statement range, because an attribute moves that range.
- [ ] Blank a module-level binding's whole declaration. Blank a member or inner binding's right side only.
- [ ] Add tests that assert `Route` for each position in the spec's table. Drive `locateBlocks`, with no FSI and no server.
- [ ] Replace the two `BlockLocatorTests` tests for the `Statement` field with tests for the `Blank` span. Cover the member split.
- [ ] Keep `BlockLocator.locate` and the `blocks` envelope unchanged.
- [ ] Verify the change with `dotnet build FsHttp.Studio.slnx`, then run the test suite.

## Blocked by

None — can start immediately.

### Additional contract requirements

The base statement's route verdicts (R1, R2, and the F1/F2/F3/F5 refusal families)
are observable through a public, test-visible representation in `Companion.BlockLocator`. This
addendum fixes that representation so the evaluator and any conforming implementation agree on
it. It adds no behavior beyond the base statement.

## Public classification surface

`Companion.BlockLocator.LocatedBlock` keeps its name and gains exactly these fields: `Route`,
`Blank`, `Qualifier`, and `PrivateSpans`. The `Statement` field and
`enclosingStatementRange` are removed, and `BlockRunner` blanks the `Blank` span instead.

Each located block's `Route` is a value of `Companion.BlockLocator.Route`:

- `NamedByTheRun` is route R1: a bare expression statement, at any module depth.
- `NamedByTheBinding of invocation: string` is route R2: the value of a module-level binding at
  unit arity. The payload is the invocation text that reaches the block, derived from the head
  pattern (`pikachu` for `let pikachu = …`, `getSnorlax ()` for `let getSnorlax () = …`).
- `Refused of family: RefusalFamily * reason: string` refuses each other position. `reason` is a
  plain sentence a user can read; it does not interpolate an FCS (FSharp.Compiler) type name.

`RefusalFamily` has exactly these cases, in any declaration order:

- `DecidedAtRunTime` — family F1: a loop body, an `if` branch, a `match` clause, or a
  `try`/`with` handler.
- `NeedsAnInventedValue` — family F2: a function with arguments, or a class member.
- `NotModuleScoped` — family F3: an inner `let`, or a lambda-valued binding.
- `ValueIsNotTheBlock` — family F5: a tuple binding, or a block inside another block's
  expression.

The spec's F4 is a run outcome, not a classify verdict, and has no case here.

`Blank` is the smallest enclosing statement that can hold an expression. A module-level binding's
blank span is its whole declaration; a member or inner binding's blank span is its right side
only.

`Qualifier` is the enclosing module chain, outermost first. It covers each nested `module M =`
declaration and the file's own `module M` header when it has one; a headerless script has an
empty qualifier. `PrivateSpans` carries each `private` keyword's own range on the block's path:
its binding's—on the binding itself or on the head pattern—and each enclosing module's.
`internal` needs no span. Each range covers exactly the `private` keyword: slicing the source by
it yields `private`. A `[<…>]` attribute on the declaration does not move it, so the range is
never the declaration's range.
