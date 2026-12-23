[P0-06] Replace ANSI string buffers with a terminal cell, style, and surface model
## Problem

Rendering mixes visible content and ANSI control sequences in Strings, so width, clipping, compositing, and performance are inconsistent:

- `Character.terminalWidth` misclassifies a base character plus combining mark as width 2.
- ANSI handling covers only a subset of CSI and does not safely model OSC, DCS, or other zero-width control sequences.
- Text and text-field paths mix `String.count`, character counts, and terminal-cell width.
- `FrameBuffer.appendVertically` repeatedly copies growing arrays in `Sources/TUIkitCore/Rendering/FrameBuffer.swift:126-140`.
- Compositing reparses and splits styled Strings in `FrameBuffer.swift:202-240,282-312`.
- ZStack alignment and overlay replacement semantics do not match the documented result.

## Proposed solution

- Introduce an internal cell/style/surface representation with grapheme ownership, display width, wide-cell continuation, foreground/background/style state, and explicit transparency.
- Quantize and clip only at cell boundaries; never split a grapheme cluster or wide-character continuation.
- Keep ANSI parsing/encoding at trusted terminal boundaries and reject or neutralize unsupported control sequences.
- Implement linear builders, clipping, stacking, overlays, and diff preparation over surfaces.
- Classify `FrameBuffer` through #7 before choosing compatibility work. If it remains public, preserve `FrameBuffer.lines` through a reviewed adapter or migration; if it is implementation-only, move it to `package`/SPI in #35 and avoid a throwaway public adapter.

## Acceptance criteria

- Combining marks, ZWJ emoji, East Asian wide characters, ANSI zero-width state, clipping, wrapping, overlays, and style resets have cross-platform golden tests.
- Unsupported OSC/DCS/control input cannot inject terminal commands through rendered content.
- ZStack honors alignment and transparent overlays preserve unaffected cells.
- Surface construction and compositing are linear in produced cell count for the covered operations.
- macOS and Linux produce identical cell layouts under Swift 6.0.
- Build, tests, lint, and DocC finish with zero warnings and errors.

## Dependencies

Depends on the public-surface decision in #7 and characterization/golden-fixture support from #6. The full surface migration may proceed in parallel with identity and keyed-collection work; only a minimal render-result boundary must be coordinated before integration.

## Parallelization

Can run in parallel with structural identity after runtime boundaries are fixed. Reserve `FrameBuffer`, terminal-width, compositing, and diff-adapter files for this issue.

## Commit structure

- Split this issue into small, thematic, independently revertible commits wherever the work can remain coherent.
- Every commit must build and keep its applicable tests/gates green. Do not commit an intentionally failing regression test; use local/known-issue characterization or land the test with the smallest fix.
- Keep characterization/fixtures, mechanical renames or moves, semantic changes, and documentation/migration updates separate when each step remains green.
- The issue boundary is not a commit boundary; multiple commits are expected for independently reversible changes.

### Additional contract requirements

Behavioral expectations for the terminal cell, style, and surface work:

- Tests in this contract must exercise behavior only through stable visible rendering outputs (frame buffer lines, visible-width measurements, rendered view stacks, sanitized text, and rendered text fields), and through public input dispatch (focus management and key-event routing); they never rely on the names of internal cell, style, surface, or text-field handler types or their members.
- A base character combined with combining marks occupies one terminal cell; ZWJ emoji sequences, regional-indicator flag pairs, and East Asian wide characters occupy two cells, and no public operation may split a grapheme cluster. When clipping or overlaying at a cell boundary that falls inside a two-cell span, the operation may resolve that span in either direction (clearing the wide grapheme where it stands or shifting past it), as long as the span is never split and the buffer's cell width is preserved.
- Unsupported control sequences (OSC hyperlinks, DCS payloads, stray control characters such as CR/LF clusters) must be neutralized before they can reach rendered output; supported SGR styling (colors, bold, dim) must survive rendering.
- Terminal-bound output lines are valid ANSI whose effective style state, interpreted as a terminal would, is what matters: when content carries an embedded style reset and the frame is configured with a background, the background must still be in effect while the reset content renders, and each output line must leave the terminal in a default background state when it is done. Equivalent encodings — reset-and-reapply, state-normalized emission, or clearing the background with a targeted default-background code and re-establishing the configured background — are equally acceptable and no specific SGR byte sequence or configured code string is prescribed.
- A focused text field with the cursor on a wide grapheme must visibly reserve every cell of that grapheme's span for the cursor: the cursor stays observable in the rendered line, the wide span is never split, and the field keeps exactly the cells reserved for it. The cursor's exact glyph-level representation (whether the cursor overlays, replaces, or coexists with the underlying grapheme) is unspecified.
- When compositing an overlay onto a base, unstyled spaces and spaces carrying only foreground styling are transparent and preserve the underlying cells, while spaces carrying background styling are opaque and cover them.
- Frame buffer construction, stacking, and compositing complete in work linear in the number of produced cells. Tests exercise this with deterministic scaling checks that compare a small and a larger workload at modest sizes against a generous wall-clock tolerance, rather than fixed-size output samples alone.
- Test runs are subject to an absolute wall-clock budget, so scaling and performance excerpts are executed at modest sizes.
- Rendered layouts are identical on macOS and Linux under Swift 6.0; the test corpus asserts the same rendered cell layouts on both platforms rather than per-platform goldens.
- Rendering keeps legacy `FrameBuffer.lines` access working for the string-based surface that existing code and tests consume.
