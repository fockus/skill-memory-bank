add support for special education placement data
eg [this](http://www.nj.gov/education/specialed/data/2016.htm#placement)

### Additional contract requirements

# Special education placement data contract

This addendum defines the supported placement-data feature requested by the
issue. It covers the NJ DOE IDEA Section 618 Student Count and Educational
Environment publication.

## Public API and coverage

- `get_raw_sped_placement(end_year, age_group = "5-21", level = "district")`
  returns one published source layer, preserving the published column names
  and cell values and identifying the requested school year. The supported
  age groups are `"5-21"` and `"3-5"`; the supported levels are `"district"`
  and `"state"`. Unsupported years, age groups, or levels must produce
  informative errors and are rejected before any remote retrieval. Errors
  for an unsupported age group must name the argument `age_group`; errors
  for an unsupported level must name the argument `level`.
- `fetch_sped_placement(end_year, age_group = "5-21", level = "district",
  tidy = TRUE)` is the user-facing accessor. With `tidy = FALSE`, it returns
  the corresponding raw layer unchanged; otherwise it returns the normalized
  long form described below.
- `fetch_sped_placement_multi(end_years, age_group = "5-21",
  level = "district", tidy = TRUE)` combines independently fetched years.
- The initially supported end year is 2025. School years outside the declared
  supported set must produce informative errors.

## Raw retrieval

Requesting a raw layer (`get_raw_sped_placement` directly, or
`fetch_sped_placement` with `tidy = FALSE`) retrieves the corresponding
published source layer for the requested year, age group, and level. The
returned data frame preserves the published column names and cell values,
and additionally identifies the requested school year in an `end_year`
column. Raw district layers retain their published county and district
linkage columns, so rows can be joined to other package datasets. The raw
getter is mockable test seam: `fetch_sped_placement` obtains each raw layer
through the package-facing `get_raw_sped_placement` accessor rather than
bypassing it.

## Tidy output

Tidy data has one row per entity x subgroup x educational environment and
uses one uniform long schema across all four age-group/level combinations,
with columns: `end_year`, `county_id`, `county_name`, `district_id`,
`district_name`, `subgroup`, `environment`, `count`, `percent`,
`subgroup_total`, `is_state`, `is_district`, and `is_charter`. The district linkage field
`district_id` is asserted by the standard datasets validation context;
`county_id`, `county_name`, and `district_name` must be retained for
district tidy rows with values drawn from the raw layer's published linkage
columns. State-level
tidy output additionally includes a `dimension` column identifying which
statewide breakdown table the row came from. District rows are marked
`is_district = TRUE` and `is_state = FALSE`; state rows are marked
`is_state = TRUE` and carry no district identifiers (`district_id` is
missing). Charter status is represented by the standard charter flag.

Percentages are represented on a consistent 0 to 100 scale regardless of
the scale used by the source layer. Source suppression markers and other
non-numeric sentinels become missing numeric values rather than zeroes or
parsing failures. Rows identified by county id `"80"` are charter entities.

## Tidy vocabulary

Subgroup labels are normalized to the package's canonical snake-case
terminology; raw source subgroup prose must not appear in the tidy
`subgroup` column. The observed mappings include single-year age rows
(`Age 6` -> `"age_6"`, and similarly `"age_<n>"` for other ages), and
published student-group labels as follows:

| Source label | Tidy subgroup |
| --- | --- |
| Districtwide | total |
| Statewide Total | total |
| Multilingual Learner | lep |
| Hispanic | hispanic |
| Black or African American | black |
| Asian | asian |
| White | white |
| Female | female |
| Male | male |

The state `dimension` column identifies the statewide breakdown of each
row: the leading age table is `"age"` and later breakdown tables are
identified by a snake-cased label derived from their published descriptive
title (for example the race/ethnicity breakdown is `"racial_ethnic"` and
the multilingual-learner breakdown is `"multilingual_learner"`).

Educational environment codes are short snake-case identifiers derived
from the published environment columns on the requested layer. The
documented identifiers include:

- School-age (5-21) layers: `gen_ed_80_plus`, `gen_ed_40_79`,
  `gen_ed_less_40`, `separate_school`, `residential_facility`,
  `homebound_hospital`, `correction_facility`,
  `parentally_placed_nonpublic`.
- Preschool (3-5) state layer: `separate_class`, `separate_school`,
  and related preschool placement codes consistent with the published
  sheet.
- Preschool (3-5) district layer: the source has no educational
  environment breakdown; its tidy rows use the environment code
  `districtwide` with the districtwide total carried as both `count` and
  `subgroup_total`.

## Multi-year behavior

The multi-year accessor warns (naming the skipped year) and skips an
individual year that cannot be retrieved or is unsupported, while
preserving and row-binding the successful years without duplicating rows.
It raises an informative error if no requested year succeeds, conveying in
its message that no requested year could be fetched.
