Move roxygen2.R code from admiral to admiraldev
## Background

roxygen2.R is used to standardize our function arguments in admiral.  We also have something similar with the roclet extensions.  

roxygen2.R should be looked at for any duplicate work or potential extensions of the roclets to mimic roxygen2.R abilities.

## Definition of Done

- [ ] Move roxygen2 code from admiral to admiraldev
- [ ] Ensure no impacts to admiral documentation (you might need to investigate where it is used)
- [ ] Look for duplication of work between roxygen2 and roclets files
- [ ] If not duplication, explore if roclets could replace roxygen2
- [ ] If not able to replace, enhance documentation and tests for roxygen2.R file

### Additional contract requirements

# Test Contract Clarification

This addendum specifies the observable acceptance requirements exercised by the
test suite. It resolves the ambiguity in the base problem statement, which does
not identify the helper names, signatures, or generated text. It does not
prescribe any internal implementation.

## Relocated standardized-text helper API

After this change, the package namespace must export four standardized
documentation-text helper functions. Each helper is a function of the
documented formals and returns a single length-one character vector:

- `roxygen_param_dataset(expected_vars = NULL)`
- `roxygen_param_by_vars(rename = FALSE)`
- `roxygen_order_na_handling()` (no arguments)
- `roxygen_save_memory()` (no arguments)

Each name must appear in the package's namespace exports and be callable during
`testthat` execution against the loaded package. `roxygen_param_dataset()` must
have the single formal `expected_vars`; `roxygen_param_by_vars()` must have the
single formal `rename`.

## Required return values

The tests assert the following return values. (In the rendered examples below,
a trailing space is shown as `␣` for clarity.)

- `roxygen_param_dataset()` with no argument (i.e., `expected_vars = NULL`)
  must return exactly `"Input dataset"`.

- `roxygen_param_dataset(expected_vars = c("by_vars"))` must return exactly
  the following string, line breaks and trailing spaces included:

  ```
  Input dataset ␣
  ␣
  The variables specified by the `by_vars` argument are expected to be in the dataset.
  ```

- `roxygen_param_dataset(expected_vars = c("by_vars", "order"))` must return
  the first two lines identically, then name each supplied variable with the
  last two joined by ` and `, use the plural `arguments`, and use the plural
  verb `are`, exactly:

  ```
  Input dataset ␣
  ␣
  The variables specified by the `by_vars` and `order` arguments are expected to be in the dataset.
  ```

- `roxygen_param_by_vars()` with no argument (i.e., `rename = FALSE`) must
  return exactly `""` (the empty string).

- `roxygen_param_by_vars(rename = TRUE)` must return exactly the following
  string split across two lines; equivalent wording or formatting is not
  accepted:

  ```
  Variables can be renamed by naming the element, i.e.␣
  `by_vars = exprs(<name in input dataset> = <name in additional dataset>)`, similar to the `dplyr` joins.
  ```

- `roxygen_order_na_handling()` must return exactly the following string:

  ```
  For handling of `NA`s in sorting variables see the "Sort Order" section in `vignette("generic")`.
  ```

- `roxygen_save_memory()` must return exactly the following string split
  across four lines:

  ```
  **Note:** This function creates temporary datasets which may be much bigger
  than the input datasets. If this causes memory issues, please try setting
  the admiral option `save_memory` to `TRUE` (see `set_admiral_options()`).
  This reduces the memory consumption but increases the run-time.
  ```

The released documentation model for downstream packages depends on the precise
wording above. Implementations must reproduce it exactly, including line breaks
and trailing spaces; near-equivalent wording will fail the assertions.
