Track upvalue names in prototypes (for debug.getupvalue / setupvalue)
## Problem

`debug.getupvalue(f, n)` and `debug.setupvalue(f, n, v)` are stubbed to return nil. Implementing them requires knowing the *name* of each upvalue, which the compiler currently does not store on the `%Prototype{}`. As a result `locals.lua` is fully deferred — it expects `debug.getupvalue(load"a=3", 1)` to return `("_ENV", ...)`.

## Scope

1. Extend `%Lua.Compiler.Prototype{}`[HIDDEN].
2. `lib/lua/vm/stdlib/debug.ex`:
   - `debug.getupvalue({:lua_closure, proto, upvalues}, n)`[HIDDEN].
   - `debug.setupvalue(...)`[HIDDEN].
3. The chunk-level prototype's first upvalue is `_ENV`; verify the name is recorded correctly. Suite test `locals.lua:73` asserts exactly this.
4. While here: surface upvalue names in `Lua.VM.Display` / stack traces for better error reporting.

## Acceptance

- `debug.getupvalue(load"a=3", 1) == ("_ENV", _G)`.
- [HIDDEN]
- Unit tests in `test/lua/vm/stdlib/debug_test.exs` (new) covering name lookup, bounds, and the `_ENV` chunk-upvalue case.

### Additional contract requirements

These requirements are part of the observable contract for upvalue tracking and the debug library.

## Upvalue naming and ordering

- Every chunk-level function (any code loaded via `load`) has exactly one upvalue, named `_ENV`, at 1-based upvalue index 1.
- For nested closures, the captured `_ENV` is always upvalue index 1; explicitly captured locals follow as upvalues 2, 3, ... in their declaration order, using the captured variable's name. Example: within `local x = 10; local function outer() return function() return x end end`, the returned inner closure's upvalues are `"_ENV"` at index 1 and `"x"` at index 2.

## `load` with a custom environment

- `load(chunk [, chunkname [, mode [, env]]])` accepts an optional environment table as its fourth argument. That table becomes the loaded chunk's `_ENV` upvalue: `debug.getupvalue(f, 1)` on the loaded function returns `"_ENV"` together with a value that equals (is `==` to) the supplied table.
- Global writes performed by the loaded chunk are routed to the supplied environment: a later read of that name from the environment table returns the assigned value, while the name was absent from the table before the chunk ran. When no environment is supplied, the chunk's `_ENV` is the current global table `_G`.

## `debug.getupvalue(f, n)`

- For a Lua closure, `debug.getupvalue(f, n)` returns the upvalue's name and its current value, e.g. `debug.getupvalue(load"a=3", 1)` returns `"_ENV"` and a value equal to `_G`.
- An index beyond the closure's upvalue count returns `nil`.
- Calling it on a value that is not a Lua closure (e.g. a native function such as `print`, or a number) returns `nil`.

## `debug.setupvalue(f, n, v)`

- For a Lua closure with a valid 1-based upvalue index, `debug.setupvalue(f, n, v)` assigns `v` to that upvalue and returns the upvalue's name; subsequent reads of the upvalue observe the new value (e.g. setting upvalue 2 (`x`) of a closure to `99` makes the closure return `99`).
- An out-of-range index returns `nil` and must not modify any existing upvalue of the closure.
- Calling it on a value that is not a Lua closure returns `nil`.

## Closure display rendering

- Inspecting a returned closure wrapper includes its upvalue names when it has any: a closure with an `_ENV` upvalue renders exactly as `#Lua.Closure<source: "<eval>", line: 1, arity: 2, upvalues: [_ENV]>` (with the actual source and line reported by the evaluation context). The existing rendering fields (`source`, `line`, `arity`, and the `+...` variadic marker) are unchanged.
