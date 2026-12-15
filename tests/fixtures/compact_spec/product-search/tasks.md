---
format: compact
status: ready
---

# Spec: product-search

## Goal

Shoppers find a product by name on the catalog page and narrow the list with filters and a sort order.

## Behavior

- The search box matches product names by substring, case-insensitive.
- Filters: category, price range, in stock. Sort: price ascending, price descending, newest.
- Search, filters and sort live in the URL query, so a reload or a shared link restores them.

## Constraints

- Reuse the existing catalog endpoint and list component; no new search service.
- Out of scope: full-text search over descriptions, saved searches.

## Acceptance criteria

- **REQ-001**: WHEN the shopper types a query, THE SYSTEM SHALL show only products whose name contains the query, case-insensitive.
- **REQ-002**: WHEN the shopper changes a filter or the sort order, THE SYSTEM SHALL apply the query, every active filter and the sort order together.
- **REQ-003**: IF no product matches, THEN THE SYSTEM SHALL show an empty state with a reset action.

## Checks

- `npm test -- catalog-search` covers REQ-001..REQ-003; the project lint and type-check stay clean.

## Changes

<!-- mb-task:1 -->
### Task 1: Search, filters and sort on the catalog list

**Covers:** REQ-001, REQ-002, REQ-003
**Role:** developer

**What to do:** read query, filters and sort from the URL, pass them to the catalog request, render the empty state.

**Testing (TDD — tests BEFORE implementation):** one integration test per acceptance criterion, written first.

**DoD:**
- [ ] `?q=lamp&category=lighting&sort=price-asc` shows only lighting lamps, cheapest first, after a reload.
- [ ] A query with no match shows the empty state; reset restores the full list.
