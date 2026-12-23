Group capacity limit for available units
### Description

Current the [group capacity limit](https://tulipaenergy.github.io/TulipaEnergyModel.jl/stable/40-scientific-foundation/40-formulation/#investment-group-constraints) applies only to the investments per milestone year , it would be useful to have another constraint (or change the existing?) to limit the available units per milestone year.

### Validation and testing

_No response_

### Motivation

Previous discussions
- https://github.com/TulipaEnergy/TulipaEnergyModel.jl/issues/1299#issuecomment-3135218970
- https://github.com/TulipaEnergy/TulipaEnergyModel.jl/issues/1299#issuecomment-3139071018
- https://github.com/TulipaEnergy/TulipaEnergyModel.jl/issues/1299#issuecomment-3139084985

### Target audience

users

### Can you help?

always

### Additional contract requirements

# Investment-group limit methods

`investment_group_asset.invest_method` is a text field with one of these values:

- `use_only_investment_units` limits the weighted investment units of the group's
  members in the row's milestone year.
- `use_available_units` limits the weighted available units of the group's members
  in that milestone year. Available units include units already in service and
  qualifying investments from relevant vintages.
- `none` disables the row; it creates no group limit.

The row's `constraint_sense`, `rhs`, and membership coefficients apply to the
selected quantity. An available-unit or disabled group may include an asset that
is not investable in that year. An investment-only group member must be
investable in the group year.

For input migration, map the former enabled value `true` to
`use_only_investment_units` and the former disabled value `false` to `none`.
