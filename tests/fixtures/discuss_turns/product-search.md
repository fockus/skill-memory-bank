# Fixture: `/mb discuss product-search` — user turns to a confirmed draft

Feature request: "add product search with filters and sorting" to a catalog page that already
lists products through one endpoint. Four decisions change the result or the risk:

- D1 match rule (name substring, case-insensitive vs full-text)
- D2 filter set (category, price range, in stock)
- D3 sort options and the default order
- D4 state in the URL (reload and shared links keep the search)

Everything else (endpoint, list component, test layers) is answered by the code.

Counting method: every `**User:**` line is one user turn, the opening request included. Each
transcript follows exactly what its contract of `commands/discuss.md` requires of the user and
ends at the confirmed draft, before generation.

## Legacy contract (before)

Rules: one question per turn (rule 6), every phase 1–5 covered (rule 7), a restate-and-confirm
after each phase, a numbered-summary confirmation (rule 8) and a separate "anything to add?" (rule 12).

**User:** add product search with filters and sorting
**Agent:** Research digest. Phase 1 — who uses search? Recommended: shoppers on the catalog page.
**User:** yes, shoppers
**Agent:** Phase 1 captured: shoppers find products faster. Confirm?
**User:** confirmed
**Agent:** Phase 2 — D1 match rule? Recommended: name substring, case-insensitive.
**User:** substring
**Agent:** Phase 2 captured: REQ-001..003. Confirm?
**User:** confirmed
**Agent:** Phase 3 — D4 keep the state in the URL? Recommended: yes.
**User:** yes
**Agent:** Phase 3 captured. Confirm?
**User:** confirmed
**Agent:** Phase 4 — D2 filter set? Recommended: category, price range, in stock.
**User:** those three
**Agent:** Phase 4 captured. Confirm?
**User:** confirmed
**Agent:** Phase 5 — D3 sort options and default? Recommended: price asc/desc, newest; newest first.
**User:** agreed
**Agent:** Phase 5 captured. Confirm?
**User:** confirmed
**Agent:** Summary D1–D4. Confirm?
**User:** confirmed
**Agent:** Anything to add?
**User:** no

## Default contract (after)

Rules: research first, one round with every decisive question and a recommendation each
(rule 6), then one confirmation that also asks "anything to add?" (rules 8 and 12).

**User:** add product search with filters and sorting
**Agent:** Found and kept: catalog endpoint and list component, integration tests as the usual layer. Questions: 1) D1 match rule — recommended name substring, case-insensitive; 2) D2 filters — recommended category, price range, in stock; 3) D3 sort — recommended price asc/desc and newest, newest first; 4) D4 URL state — recommended yes.
**User:** all as recommended
**Agent:** Draft: D1–D4 and REQ-001..003. Confirm, or anything to add?
**User:** confirmed, nothing to add
