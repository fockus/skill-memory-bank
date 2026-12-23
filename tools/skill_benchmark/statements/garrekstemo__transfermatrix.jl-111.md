Generalize calculate_γ and dynamical_matrix to an anisotropic (3×3) μ tensor
## Summary

[HIDDEN] Currently μ is a single scalar applied identically to all three axes, so magnetic anisotropy (gyromagnetic media, magnetic metamaterials, ferrites) cannot be modeled.

## Context

μ enters the pipeline as a scalar at three points:

- `layer_matrices` builds `μ = permeability_tensor(μ_i, μ_i, μ_i)` from the scalar kwarg `μ_i` (`src/matrix_constructors.jl:115`) and passes the **scalar** `μ_i` (not the tensor) into `calculate_γ` (`src/matrix_constructors.jl:122`) and `dynamical_matrix` (`src/matrix_constructors.jl:123`).
- `calculate_γ(ξ, q, ε, μ)` (defined `src/matrix_constructors.jl:331`) treats `μ` as a scalar throughout: e.g. `denom_33 = μ * ε[3,3] - ξ^2` (`:340`) and many terms like `μ * ε[2,3]`, `μ^2 * ε[2,3] * ε[3,2]` (`:347-374`). These are the γ-eigenvector formulas from Xu et al. (2000), written for **scalar isotropic μ**.
- `dynamical_matrix(ξ, q, γ, μ)` (defined `src/matrix_constructors.jl:416`) divides by the scalar μ: `A_3 = (γ[:,1] .* q .- ξ * γ[:,3]) ./ μ` and `A_4 = γ[:,2] .* q ./ μ` (`:417-418`).

The scalar μ also reaches `_h_eigvecs` in the field reconstruction (`src/general_TMM.jl:913-921`), which divides H components by scalar μ.

The 6×6 `construct_M` already accepts a tensor μ via its `Diagonal` and generic methods (`src/matrix_constructors.jl:133-164`), and `construct_a`/`construct_Δ` read μ entries from `M` generically — so the **Δ-matrix and q-eigenvalue stages already support a tensor μ**. The scalar assumption is localized to `calculate_γ`, `dynamical_matrix`, and `_h_eigvecs`.

The public `μ=1.0` scalar kwarg appears on `transfer` (`src/general_TMM.jl:569`), `efield`/`hfield` (`:891, :935`), and the internal `_propagate_core`/`_propagate_full` (`:339, :392`).

## Why

Magnetic anisotropy is required for gyromagnetic and magnetic-metamaterial layers (e.g. ferrite-based nonreciprocal devices, μ-near-zero structures). The Δ/q stages already handle a tensor μ; only the γ eigenvectors and the dynamical-matrix normalization hard-code the scalar.

## Proposed approach

[HIDDEN]
[HIDDEN]
[HIDDEN]
4. Add a `Layer` API to specify an anisotropic μ (diagonal `(μx, μy, μz)` at minimum; full 3×3 if it falls out naturally). [HIDDEN] Keep the existing scalar `μ=1.0` kwarg working as the default [HIDDEN]so all current call sites stay valid.
5. Add tests: (a) scalar μ via the new tensor path reproduces existing scalar-μ results exactly (regression guard); (b) a uniaxial μ slab gives the expected polarization-dependent reflectance; (c) energy conservation R+T≈1 holds for a lossless anisotropic-μ slab at oblique incidence.

## Acceptance criteria

- `calculate_γ`, `dynamical_matrix`, and `_h_eigvecs` accept a 3×3 μ tensor and reduce to the current results when μ = scalar·I.
- A `Layer` can carry an anisotropic μ; `transfer`/`efield`/`hfield` honor it.
- Regression test: scalar μ through the generalized code matches the current scalar-μ output to machine precision.
- New tests for a uniaxial-μ slab pass, including energy conservation at oblique incidence.
- Existing test suite stays green.

## Caveats / risks

- The γ formulas are the most error-prone part of the codebase (the γ-normalization erratum and the γᵢ₃₃ sign correction both live here). Re-derive symbolically and validate against the scalar-μ limit before trusting numerics.
- Mode sorting (`calculate_q`, `evaluate_birefringence`) was validated for isotropic μ; an anisotropic μ may change mode character — add a sorting-robustness test.
- This issue does **not** add magnetoelectric coupling (the ρ blocks); that is the companion "Activate magnetoelectric coupling (ρ1/ρ2)" issue. It is independent of the full-ε API issue and the matrix-exponential propagator issue and can proceed in parallel.

## References

- Xu et al., *Phys. Rev. B* **61**, 1740 (2000). https://doi.org/10.1103/PhysRevB.61.1740 (γ eigenvectors; Eq. 20)
- Berreman, *J. Opt. Soc. Am.* **62**, 502 (1972). https://doi.org/10.1364/JOSA.62.000502
- Passler & Paarmann, *J. Opt. Soc. Am. B* **34**, 2128 (2017); erratum **36**, 3246 (2019)
- Mackay & Lakhtakia, *The Transfer-Matrix Method in Electromagnetics and Optics*, Springer (2020). DOI 10.1007/978-3-031-02022-3 (general constitutive tensors, useful cross-check for the μ-tensor algebra)

### Additional contract requirements

## Public permeability API

A `Layer` may carry a relative permeability via the optional `mu=` keyword,
accepted by every `Layer` constructor (single-index, three-index + `euler`,
tabulated-data, and the Unitful forms). Accepted forms:

- `nothing` (default): the layer is non-magnetic. The global scalar `μ`
  keyword of `transfer`, `sweep_thickness`, `efield`, `hfield`, etc. is used
  for that layer.
- A scalar `Number`: isotropic permeability `μ·I`.
- A constant `3×3` matrix: a fixed permeability tensor.
- A callable `λ -> 3×3 matrix`: a wavelength-dependent permeability tensor.

Two public predicates expose the setting, and are exported:

- `ismagnetic(layer)` — `true` iff the layer was constructed with a non-`nothing`
  `mu=`.
- `get_permeability(layer, λ)` — the layer's 3×3 permeability tensor at
  wavelength `λ` as an `SMatrix{3,3,ComplexF64}`, or `nothing` when the layer is
  non-magnetic.

A layer with `mu` set (per-layer) takes precedence over the global scalar `μ`
keyword: `transfer`, `sweep_thickness`, and `sweep_angle` use the per-layer `mu`
whenever it is set, and a non-magnetic ambient/substrate still falls back to the
global `μ`.

`transfer` for a stack whose interior layer carries a 3×3 tensor `mu` must agree
with an independent matrix-exponential reference to machine precision for both
polarizations and cross-polarizations at normal and oblique incidence. The field
reconstructions `efield`/`hfield` must use the layer's permeability: `hfield`
across a magnetic interface reflects the layer's tensor and does not default to
a scalar-`μ` divide.

Two exported helpers construct gyromagnetic tensors:

- `gyrotropic_tensor(d, od; axis=:z)` — a constant Hermitian 3×3 tensor with
  diagonal `d`, antisymmetric off-diagonal `±im·od` in the plane normal to
  `axis` (`:x`, `:y` or `:z`; any other axis throws `ArgumentError`), and `1` on
  the gyration axis. The sign convention of the off-diagonal entries is fixed:
  - `axis=:z`: entries `(1,2)` and `(2,1)` are `+im·od` and `−im·od`.
  - `axis=:x`: entries `(2,3)` and `(3,2)` are `+im·od` and `−im·od`.
  - `axis=:y`: entries `(1,3)` and `(3,1)` are `+im·od` and `−im·od`.
  In each case the tensor is Hermitian, the gyration-axis diagonal entry is `1`,
  and the remaining diagonal entries are `d`.
- `polder_permeability(; f0, fm, linewidth=0.0, axis=:z)` — returns a callable
  `f -> 3×3 tensor` giving the Polder permeability, `μ = 1 + f0·fm/(f0² − f²)`
  and off-diagonal `κ = f·fm/(f0² − f²)`; a nonzero `linewidth` introduces loss.
  It places the off-diagonal `±im·κ` entries with exactly the same handedness
  (sign and index placement for each axis) as `gyrotropic_tensor`, so that
  `polder_permeability(...; axis)(f)` equals `gyrotropic_tensor(μ, κ; axis)` at
  the computed `μ` and `κ` when `linewidth = 0`.

A per-layer scalar or tensor `mu` must reduce to the existing scalar-`μ`
behavior when the tensor is `μ·I` (regression: a `μ·I` tensor layer reproduces
the scalar-`μ` result to machine precision), and `sweep_thickness` must preserve
the swept layer's `mu` at every swept thickness.
