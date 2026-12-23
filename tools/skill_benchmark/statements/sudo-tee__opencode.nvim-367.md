Feature Request: use folds for reasoning and tool outputs toggles
Currently toggles for reasoning and tool outputs just remove/add content from buffers. It would be great if folds were created in their place instead, and toggle controls simply closed/opened them. This would allow the user to more flexibly manage the display and, if necessary, open reasoning/tool ââoutput exactly where they need it.

### Additional contract requirements

## Contract addendum

### Fold-based reasoning and tool output toggles

When a message contains reasoning or tool output:

- The full reasoning text and tool output remain present in the output buffer even
  while the corresponding visibility toggle is turned off. Toggling visibility off
  must not delete that content from the buffer.
- While a toggle is off, the associated content is hidden from view by collapsing
  it (for example with buffer folds) instead of removing it, and the section's
  summary line (the reasoning header or the tool invocation line) stays visible.
- The user can reveal hidden content in place exactly where it lives in the
  buffer using ordinary fold controls (for example `zR` to open all or `zo` on a
  single fold), and that revealed content stays available in the buffer across
  visibility toggle round trips.

Any Folding provided for these sections starts out collapsed when the output
window is set up (window fold level `0`).
