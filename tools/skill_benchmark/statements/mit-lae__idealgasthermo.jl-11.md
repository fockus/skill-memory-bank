Package is not compatible with autodiff
`IdealGasThermo` does not currently support automatic differentiation.
- Reverse mode: Because the package involves multiple mutating arrays, reverse mode auto-differentiation is not possible currently. 
- Forward mode: Most types in the code are set to Float64. For forward-mode autodiff, the package should be able to handle dual types.

I believe it would be easier to get the package to work with forward mode, but this requires changing most of the code to take in parametric types.

### Additional contract requirements

## Package purpose and named numerical anchors

IdealGasThermo evaluates thermodynamic properties of ideal-gas mixtures from
NASA-9 (nine-coefficient, two-interval) polynomial fits. In addition to the
existing mutable `Gas` / `Gas1D` layer, the package provides a second, immutable
"pure core" API layer in which a fixed-composition substance is a value type,
all property functions of it are pure functions of `(gas, T)` with no mutation,
no per-call global lookups and no allocations after warmup, and **every
function accepts any real numeric type, including ForwardDiff `Dual` numbers
(both plain and composition-carrying duals)** — forward-mode automatic
differentiation is fully supported throughout the pure core API described
below, and a `ForwardDiff` package extension supplies the analytic derivative
rules used by the inversion and process functions ("never differentiate a
Newton loop" for thermodynamic accuracy; derivatives through these functions are
the exact implicit-function-theorem/closed-form values, verified to `rtol ≈
1e-10` against both the analytic expressions and finite differences). The terms
"pure" and "zero-allocation" below are behavioral guarantees: calling the named
hot-path functions on pre-warmed inputs allocates zero bytes.

### Substances

- `FrozenGas` — an immutable, `isbits` substance value. Constructions:
  - `FrozenGas(sp::AbstractSpecies)` from any entries of the species system
    (a database `species` such as `species_in_spdict("CO2")`, or a
    `composite_species` such as `DryAir`; a database species maps to 100 %
    itself in composition);
  - `FrozenGas(X::AbstractVector)` from mole fractions ordered as the species
    database `spdict` (`length(X) == IdealGasThermo.Nspecies`); `X` is
    normalized to sum 1.
  - Public, observable content: a `FrozenGas` **carries its source
    composition** in a readable, normalized `gas.X` (`sum(gas.X) ≈ 1`, one-hot
    for a database species); a gas rebuilt as `FrozenGas(gas.X)` reproduces the
    original (`X` and all properties agreeing to ~1e-14). `gas.MW` (g/mol),
    `gas.R` (J/kg/K) and `gas.Hf` (J/mol) are observable attributes readable to downstream users.
- Property functions of a `FrozenGas` (and of `FastFrozenGas`, which forwards
  them unchanged and observably identically):
  - `IdealGasThermo.cp(gas, T)` [J/kg/K]. **The bare name `cp` is NOT exported**
    (it collides with `Base.cp`); the exported, unqualified public accessors
    for the same function are the interchangeable aliases **`cₚ` and `c_p`**. A
    call that does not fully qualify must therefore use `cₚ`/`c_p`.
  - `h(gas, T)` [J/kg] and `s0(gas, T)` [J/kg/K], both exported bare. `h` uses
    the **formation-inclusive (CEA-style) datum**: `h(gas, 298.15)` equals the
    mixture's mass-specific formation enthalpy (i.e. `gas.Hf/gas.MW*1000`), so
    sensible enthalpy is `h(gas, T) - h(gas, 298.15)`.
  - `gamma(gas, T)` and its exported Unicode alias `γ` (ratio of specific
    heats `cp/(cp−R)`); `R(gas)` (specific gas constant [J/kg/K]); dry air
    gives `R ≈ 287.05 J/kg/K ± 0.1`.
  - `props(gas, T)` returns a named tuple with fields `cp`, `h`, `s0` equal to
    the corresponding scalar functions.
  - `speed_of_sound(gas, T)` = `√(γRT)` [m/s] (dry air at 288.15 K: 340.3 ± 0.1 m/s).
- Inversions and isentropic relations (`IdealGasThermo.`-prefixed but part of
  the specified callable contract and zero-allocation on `Float64` arguments):
  - `T_from_h(gas, hspec)` — inverse of `h` (Newton iteration, relative
    tolerance ≤ 1e-12); accepts Real arguments of any type including integers
    (returns the same value as the `Float64` call).
  - `pressure_ratio(gas, T1, T2)` and the isentrope `IdealGasThermo._T_polytropic(gas, T1, PR[; ηp=1])`
    with `PR = 1` the identity and `pressure_ratio(gas, T1, _T_polytropic(gas, T1, PR)) ≈ PR`
    (rtol 1e-10); with efficiency `ηp` it solves `s0(T2) = s0(T1) + R·ln(PR)/ηp`.
- `FastFrozenGas(gas::FrozenGas; mode = :seeded)` — a `FrozenGas` plus
  precomputed inverse tables (h→T and s0→T cubic-Hermite). Construction
  allocates; all subsequent property/inversion calls are allocation-free. Only
  the inversions are accelerated; all forward properties compare `===` to the
  wrapped gas. `mode` is validated (`ArgumentError` for unknown modes):
  - `:seeded` (default, exact): tables only seed the same Newton iteration —
    `T_from_h`, `compress`, `expand` agree with the plain `FrozenGas` results
    to rtol 1e-10, including for out-of-table-range targets, which fall back
    transparently to the exact solve. Observable range attributes `fg.hmin`,
    `fg.hmax`, `fg.s0min`, `fg.s0max` and the wrapped `fg.gas` are observable;
    the range attributes identify the covered enthalpy and entropy intervals.
  - `:fast`: pure table lookup; documented accuracy `|ΔT/T| ≲ 2e-9` over the
    table range (default 256 points, T ∈ [250, 2200] K); out-of-range targets
    throw `DomainError` (no silent extrapolation).

### Thermodynamic states and process verbs

- `GasState(gas, T, P)` — immutable, non-mutating value record pairing a
  substance (`FrozenGas` → `isbits`, or `FastFrozenGas`) with temperature
  [K] and pressure [Pa]; mixed `Real` `T`/`P` arguments promote. Fields
  `st.gas`, `st.T`, `st.P` are readable; mutation is not allowed. Accessors
  `cp`/`h`/`s0`/`gamma`/`R`/`speed_of_sound` at `st.T` forward observably
  identically (`===`) to the gas functions; plus:
  - `entropy(st) = s0(gas, T) − R·ln(P/Pstd)` with `Pstd = 101325 Pa`
    (so `entropy(GasState(gas, T, Pstd)) == s0(gas, T)` exactly; and
    `s(T, kP) = s(T, P) − R·ln k`);
  - `density(st) = P/(R·T)` [kg/m³] (sea-level dry air ≈ 1.2250 ± 0.001);
    unexported aliases `IdealGasThermo.s(st)` and `IdealGasThermo.rho(st)`
    exist and forward to `entropy`/`density`.
- Process verbs, all pure and zero-allocation after warmup, all supporting
  ForwardDiff duals (per-argument derivatives and gradients match analytic
  closed forms / central finite differences to rtol 1e-10/1e-6):
  - Scalar forms `compress(gas, T1, PR)` and `expand(gas, T1, PR)` return the
    exit temperature [K]. **Both take ratios ≥ 1** — the direction lives in the
    verb (`compress` raises, `expand` lowers pressure); `PR < 1` throws
    `ArgumentError`. Loss model keyword: **exactly one of** polytropic `ηp`
    (default 1.0, the isentrope) **or** isentropic `ηs`; passing both throws
    `ArgumentError`. `ηp = 1` (or `ηs = 1`) reduces both to `_T_polytropic`;
    `expand(g, compress(g, T1, PR), PR) ≈ T1` to rtol 1e-10.
  - State forms `compress(st, PR)`, `expand(st, PR)` return a new `GasState`
    with pressure multiplied/divided by `PR` exactly; `expand_to(st, P2)`
    expands to the target pressure exactly. All accept `ηp`/`ηs` keywords.
  - `add_heat(st, q)` adds specific heat input `q` [J/kg] at constant pressure
    (negative `q` cools: `add_heat(add_heat(st, q), -q)` reproduces `st`);
    `add_work(st, w[; ηp=1])` and `extract_work(st, w[; ηp=1])` add/extract
    specific work [J/kg] with a polytropic irreversibility model.
- Gas dynamics: `mach(gas, T, V)` / `mach(st, V)` = `V/a`;
  `stagnation_state(st, M)` and `static_state(st, M)` for `M ≥ 0`
  (`ArgumentError` otherwise) implement the **isentropic stagnation/static
  relation built from the enthalpy/entropy curves** (total enthalpy
  `h + ½V²`, pressure from entropy conservation — not the constant-γ
  formulas, to which they converge in the low-Mach limit). They are exact
  inverses: `static_state(stagnation_state(st, M), M)` returns `st`
  (T to rtol 1e-10, P to rtol 1e-9); `M = 0` is the identity.

### Composition-changing constructors (all return immutable `FrozenGas`) 

- **Combustion:** `Vitiator(fuel, oxidizer = DryAir; ηburn = 1.0)` precomputes
  a fuel + oxidizer reaction system (`fuel` a species name or `species`;
  oxidizer a `species`/`composite_species`/name/mole-fraction source).
  `products(sys, FAR)` returns the burnt-mixture `FrozenGas`; it is pure,
  zero-allocation after warmup, and smooth in `FAR` — a `Dual`-valued `FAR`
  produces a composition-carrying `FrozenGas` whose properties differentiate
  correctly (agreeing with finite differences, and downstream inversions over
  such gases return flat `Real` derivatives). `FAR = 0` reproduces the oxidizer
  exactly, independent of `ηburn`; `ηburn ≠ 1` leaves unburnt fuel in the
  products (measurably different `cp`); a FAR beyond stoichiometric throws
  `DomainError`.
- **Mixing:** `mix(a, b, mratio)` — when `a`, `b` are `FrozenGas`, returns the
  composition blend (`mratio = mass_b/mass_a`; `mratio = 0` reproduces `a`,
  large `mratio` approaches `b`, self-mixing is the identity; blend molar
  entropy includes the `−R·Σ Xᵢ ln Xᵢ` entropy of mixing). When `a`, `b` are
  `GasState` at **equal pressure** (otherwise `ArgumentError`), returns the
  adiabatically mixed `GasState`: merged composition plus the mass-averaged
  enthalpy balance (total enthalpy conserved to rtol 1e-12, pressure
  unchanged, temperature between the streams).
- **Humidity:** `humid_air(; SH, RH, T = Tstd, P = Pstd)` — exactly one of
  specific humidity `SH` or relative humidity `RH` must be given; zero
  humidity (either form) reproduces `FrozenGas(DryAir)` exactly; specific gas
  constant `R` strictly increases with humidity; `RH`- and equivalent
  `SH`-specified gases agree in molecular weight to rtol 1e-12. The conversion
  uses the documented `specific_humidity(RH, T, P)` /
  `saturation_vapor_pressure(T)` helpers.

## Numerical anchors and global invariants

- **CEA external anchor:** with the package's universal gas constant and the
  same NASA-9 coefficient data, the per-species molar `cp`, `s0` and sensible
  `h` of CO₂, N₂, O₂ and of the fitted "Air" pseudo-species agree with NASA
  CEA ThermoBuild evaluations **to the printed precision of CEA's tables
  (absolute tolerance 1e-3 in CEA's printed units: J/mol/K and kJ/mol)** over
  curated temperatures in 200–3000 K bracketing the 1000 K coefficient seam.
  The formation enthalpies reproduce CEA's ΔHf column to the same tolerance.
- `props` and the scalar functions are mutually consistent (bit-equal `cp`,
  `h`/`s0` to machine precision).
- Physical invariants holding for every constructible gas (dry air, combustion
  products at random FAR, mixtures, humid air; verified with seeded-random
  parameters): `cp > 0`; `h` and `s0` strictly increasing in `T`;
  `1 < gamma < 1.7`; `h` and `s0` differences equal the ∫cp and ∫cp/T
  quadratures; combustion products conserve mass and release `f·LHV` of heat
  at 298.15 K; an irreversible compress→expand round trip returns to the
  initial pressure exactly, with strictly higher temperature and entropy.
- Error behavior: `T_from_h` driven to unphysical/huge targets throws
  (`DomainError` for log-domain violations, `ErrorException` for
  non-convergence); beyond-stoichiometric `products` throws `DomainError`;
  invalid ratios/efficiency keyword combinations and negative Mach numbers
  throw `ArgumentError`, as documented per function above.

## Differentiation contract

Forward-mode AD works through **all** of the above: property polynomials
(`dh/dT = cp`, `ds0/dT = cp/T`, including nested second derivatives and
gradients through multi-step process chains), inversions (`dT/dh = 1/cp`,
isentrope and Mach derivatives via the implicit function theorem), and
composition-carrying duals through `products`/`mix`. The package ships a
ForwardDiff extension (`IdealGasThermoForwardDiffExt`) that is active and whose
analytic rules keep dual-typed evaluations of the hot-path functions
allocation-free.

- **Allocation guarantees:** the pure-core hot-path functions named as
  "zero-allocation" above — property/inversion functions, `products`, `mix`,
  `GasState` construction and accessors, all process and
  gas-dynamics verbs, and their ForwardDiff-dual evaluations allocate exactly
  zero bytes per call after warmup.
- Exports are additive: nothing previously exported is removed; the new
  unqualified public names are exactly those listed above (`FrozenGas`,
  `props`, `cₚ`/`c_p`, `h`, `s0`, `gamma`/`γ`, `R`, `T_from_h`,
  `pressure_ratio`, `FastFrozenGas`, `GasState`, `entropy`, `density`,
  `compress`, `expand`, `expand_to`, `add_heat`, `add_work`, `extract_work`,
  `speed_of_sound`, `mach`, `stagnation_state`, `static_state`, `Vitiator`,
  `products`, `mix`, `humid_air`), with `cp` deliberately excluded because it
  would shadow `Base.cp`.
- The legacy `Gas` and `Gas1D` APIs remain available and continue to support
  their existing functionality; the legacy layer may emit one-time deprecation
  warnings but remains usable during the migration period.
