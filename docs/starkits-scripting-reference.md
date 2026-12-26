# StarKits Scripting Reference

> **One file, everything you need to write correct scripts for the Star\* / StarKits ecosystem.**
> Audience: an AI or a human who will author `.star` scripts — typically by embedding **StarBox** (the host runtime) in a Go program. Read this once and you can write idiomatic, capability-correct scripts without trial and error.
>
> The ecosystem embeds Google's **Starlark-in-Go** (`go.starlark.net`, pinned `ffb3f39`). Starlark is a *Python-like but deliberately restricted* configuration/scripting language. **It is not Python.** The single most common mistake — especially by language models — is to write Python and assume it runs. It won't. Start with the box below.
>
> **Scope note.** This document describes the *ecosystem's modules* — what each one does, how to `load()` it, and what capability it carries. It does **not** assume any particular front-end binary; the runtime that decides which modules you may load and which language features are on is the **host** (a Go program built on StarBox). Where a behavior depends on the runtime, that is called out explicitly.

---

## ⚠️ 0. This is NOT Python — read this first

Starlark *looks* like Python and reuses much of its syntax, but it is a different, smaller language. These are the rules that bite hardest. Internalize them before writing a line.

| You might reach for (Python) | In Starlark you must | Why |
|---|---|---|
| `import os` / `from x import y` | **`load("module", "name")`** | There is **no `import`**. `import` does not exist and will be a syntax error. Modules are pulled in with `load()`. |
| `try: ... except: ...` | **No exceptions.** Let it fail, or call **`fail("msg")`** to abort deliberately | Starlark has **no `try`/`except`/`raise`** and no exception objects. A runtime error aborts the whole script; a script cannot catch it. |
| `class Foo: ...` / `self` | Use a **`dict`**, a **`struct(...)`**, functions, and closures | There are **no classes, no methods, no `self`, no inheritance**. |
| `f"{name}"` | `"%s" % name` or `"{}".format(name)` | **No f-strings.** |
| `if x is None:` / `x is not None` | `if x == None:` / `x != None` | **No `is` / `is not` operator** — `is` is a reserved word that is *not* in the grammar, so `x is None` is a syntax error. Use `==` / `!=` (`None` equals only itself, so `== None` is exact). |
| `x ** 2` | `math.pow(x, 2)` or `x * x` | **No `**` operator.** |
| a recursive function | rewrite with a **`for` loop** or comprehension | **Recursion is disabled** in this ecosystem (a function may not call itself — static error). |
| `yield` / generators | build a `list` / comprehension | **No generators, no `yield`.** |
| `with open(...) as f:` | use the `file` module functions directly | **No `with` / context managers.** |
| `async` / `await` / threads | write straight-line code | Scripts are **single-threaded and deterministic**. |
| `global x` / `nonlocal x` | pass values explicitly | **No `global`/`nonlocal` keywords.** |
| mutating a module's values after import | treat loaded values as **read-only** | Everything a module exports is **frozen** after it loads; mutation is a runtime error. |
| relying on `dict` insertion randomness / set order | assume **deterministic** order | Dicts iterate in insertion order; host maps are exposed in **sorted** order. No nondeterminism. |

**What features are enabled is decided by the host runtime.** Several Starlark constructs are *optional* and the host turns them on or off. The common host, **StarBox**, enables by default: **top-level `if`/`for`/`while`**, **reassigning globals** (`x = 1; x = 2`), **`while` loops**, and the **`set`** type — but **recursion stays OFF**. A bare `starlet.Machine` is stricter (only `set` is on by default). See §2.5 for the exact per-runtime table; this guide's examples assume the StarBox default.

If you remember one thing: **`load()` not `import`, `fail()` not `raise`, loops not recursion.**

---

## 1. The ecosystem in one picture

You write a `.star` script. A **host** runs it. The ecosystem is a layered set of repos — a DAG, not a single chain:

```
L0  go.starlark.net      the Starlark interpreter (pinned baseline)
L1  └─ starlight         Go ⇄ Starlark value conversion (the bridge)            →  §3
L2     └─ starlet        the runtime (Machine) + the 21-module standard library  →  §4
            ├─ starpkg/* (L3)  domain modules — sqlite, web, llm, gum, …          →  §5
            │                  each its own repo, layered on starlet; a host
            │                  registers the ones it wants
            └─ starbox   (L4)  the host sandbox: which modules may load, budgets,
                               capability gating; on the host side it also wraps    →  §6
                               and constrains starpkg's side-effect modules
```

- **You only write Starlark.** You `load()` modules and call their functions.
- **starpkg/\*** (the domain modules in §5) and **starbox** (the host) are *siblings* on top of starlet — starbox does not contain starpkg. A Go program (the host) wires the two together: it embeds StarBox, then registers the starpkg modules it wants to expose.
- The host decides **which modules you may load** (module sets / policy — §7) and the **budgets** (steps, output). The script you write is identical regardless of host.

---

## 2. The language (Starlark — the Go dialect)

### 2.1 A taste

```python
load("math", "math")              # pull in a module
load("string", "truncate")        # or import one name

def greet(name, excited=False):    # default args allowed
    msg = "Hello, %s" % name       # %-interpolation (no f-strings)
    if excited:
        msg += "!"
    return msg

names = ["Ada", "Linus", "Grace"]
for n in names:                    # top-level for (enabled by the host — §2.5)
    print(greet(n, excited=True))

squares = [x * x for x in range(5)]            # comprehension
evens = {x: x % 2 == 0 for x in range(4)}      # dict comprehension
print(squares, math.floor(3.7), truncate("a long sentence", 8))
```

### 2.2 Types

| Type | `type()` | Notes |
|---|---|---|
| `None` | `"NoneType"` | absence; falsy; equal only to itself |
| `bool` | `"bool"` | `True` / `False` |
| `int` | `"int"` | **arbitrary precision** (bignum) — never assume machine-word size |
| `float` | `"float"` | IEEE-754 double |
| `string` | `"string"` | immutable **byte** string (UTF-8); index/iterate by byte, use `.elems()`/`.codepoints()` for chars |
| `bytes` | `"bytes"` | `b"..."` literal |
| `list` | `"list"` | mutable `[1, 2, 3]` |
| `tuple` | `"tuple"` | immutable `(1, 2, 3)` |
| `dict` | `"dict"` | insertion-ordered mapping `{"k": v}` |
| `set` | `"set"` | **enabled by default**; no literal — build via `set([1, 2])`; supports `| & ^` |
| `function` / `builtin_function_or_method` | … | Starlark-defined / host builtins |

**Numbers:** `/` always yields a `float` (`3 / 2 == 1.5`); `//` is floored integer division; `%` remainder takes the **divisor's** sign. Hashable (dict-key/set-element) types: `None`, `bool`, `int`, `float`, `string`, and `tuple`-of-hashables. `list`/`dict`/`set` are **never** hashable.

### 2.3 Syntax essentials

```python
# variables & unpacking
a, b = 1, 2
a, b = b, a                 # swap
total = 0
total += 5                  # augmented: += -= *= /= //= %= &= |= ^= <<= >>=

# operators: + - * / // %   | & ^ ~ << >>   == != < <= > >=   and or not   in
#   no `is`/`is not` — use == / != (write `x != None`, never `x is not None`)
x = 5 if a > 0 else -5      # conditional expression
"ab" * 3                    # "ababab"   (repeat);  "a" + "b" concatenates

# strings (common methods)
"a,b,c".split(",")          # ["a", "b", "c"]
"-".join(["a", "b"])        # "a-b"
"Hi {}".format("there")     # "Hi there"
"  x  ".strip()             # "x"
# also: capitalize count endswith find format index isalpha isdigit lower upper
#       lstrip partition replace rfind rsplit rstrip splitlines startswith title

# control flow (if/for/while at top level — enabled by the host; see §2.5)
for i in range(10):
    if i % 2 == 1: continue
    if i > 6: break
    print(i)

n = 3
while n > 0:                # while — enabled by the host
    n -= 1

# comprehensions (list & dict; NO set comprehension — use set([...]))
[x*x for x in range(5) if x % 2 == 0]
{k: v for k, v in [("a", 1), ("b", 2)]}

# functions
def f(a, b=2, *args, c, d=4, **kwargs):   # c is keyword-only (after *args)
    return a + b                          # bare `return` → None; multiple → tuple
g = lambda x: x * 2                        # lambda body is ONE expression

# the only "import": load — TOP LEVEL ONLY, names with leading _ are private
load("json", "json")                       # namespaced: json.encode(...)
load("json", dumps="dumps")                # rename on import
```

Core builtins always available: `abs any all bool chr dict dir enumerate fail float getattr hasattr hash int len list max min ord print range repr reversed set sorted str tuple type zip`.

### 2.4 ⚠️ Python → Starlark differences (the full list)

Every item is a hard rule of the language (verified against the spec). The last column says whether this ecosystem's host (StarBox) changes the default.

| Feature | Status | Use instead | Default in StarBox? |
|---|---|---|---|
| `try`/`except`/`raise`, exceptions | **absent** | `fail(msg)` to abort on purpose; otherwise let the error abort | — (cannot be enabled) |
| `class`, methods, `self`, inheritance | **absent** | `dict`, `struct(...)`, functions, closures | — |
| `import`, `from … import …` | **absent** | `load("module", "name")` | — |
| f-strings `f"{x}"` | **absent** | `"%s" % x` or `"{}".format(x)` | — |
| `is` / `is not` operators | **absent** (`is` is reserved but not in the grammar) | `==` / `!=` (e.g. `x != None`) | — |
| `**` power operator | **absent** | `math.pow(x, y)` / repeated `*` | — |
| recursion (fn calling itself) | **disabled** | `for` / comprehension / explicit work-list | **OFF** (both runtimes) |
| `yield`, generators, coroutines | **absent** | build lists/comprehensions | — |
| `with`, context managers | **absent** | call functions directly | — |
| `async`/`await`, threads in-script | **absent** | straight-line code | — |
| `global` / `nonlocal` | **absent** | pass values explicitly | — |
| `while` loop | optional | — | **ON** (raw starlet: off) |
| top-level `if`/`for`/`while` | optional | — | **ON** (raw starlet: off) |
| reassigning a global / shadowing a builtin | optional | — | **ON** (raw starlet: off) |
| `set` type + `set([...])` + `| & ^` | optional | — | **ON** (raw starlet: on too) |
| mutating values after a module loads | **forbidden — frozen** | copy what you need before exporting | — |
| nondeterministic dict/map order | **forbidden** | rely on insertion / sorted order | — |

**The error model (since there is no `try`/`except`):** errors are either **static** (caught before running: syntax errors, undefined names, `break` outside a loop, recursion) or **dynamic** (abort at runtime: wrong types, missing dict key, division by zero, calling `fail()`, mutating a frozen value). The host receives the error; the script cannot recover. **`fail(*args, sep=" ")`** is the only intentional-abort primitive (`fail("bad input:", n)`). Many library functions offer a **`try_*` twin** (e.g. `json.try_decode`) that returns a `(value, error)` tuple instead of aborting — that is the idiomatic "handle the failure" pattern (see §4).

### 2.5 The exact dialect — and who decides it

The dialect is **not fixed by the language**; the host runtime selects it via Starlark `FileOptions`. Two reference points — write for the StarBox column:

| Option | raw `starlet.Machine` | **StarBox** (the host) | Effect |
|---|---|---|---|
| `Set` | **on** | **on** | `set(...)`, set methods, `| & ^` set operators |
| `GlobalReassign` | off | **on** | top-level names may be rebound; builtins may be shadowed |
| `TopLevelControl` | off | **on** | `if`/`for`/`while` allowed at module top level (not only inside `def`) |
| `While` | off | **on** | `while` loops permitted |
| `Recursion` | **off** | **off** | a function may **not** call itself |

> **Two things to memorize.**
> 1. **`GlobalReassign`, `TopLevelControl`, and `While` travel together** — in starlet they are flipped by a single host switch (enable-global-reassign). You get all three or none. StarBox flips it **on** by default, so every example in this guide works; a *bare* `starlet.Machine` leaves it **off**, where a top-level `for` or a `while` is a syntax error until the host enables it. If you target a custom host, confirm it enabled global-reassign.
> 2. **`while` is allowed, recursion is not.** Recursion is a *separate* switch and is **off in both** runtimes. Express repetition with `for`/`while`/comprehensions, never by a function calling itself.

---

## 3. Go ⇄ Starlark values (the starlight bridge)

When a host injects Go values as globals (e.g. via StarBox `AddKeyValue`) or your script returns values to the host, **starlight** converts them. What a script author needs to know:

**Go → Starlark (host data in your script):**

| Go | In script | Use |
|---|---|---|
| bool / ints / floats / string | same | native |
| `map[K]V` | dict-like | `m["k"]`, `m.keys()`, iterate — **keys come out sorted (deterministic)** |
| slice / array | list-like | `s[0]`, `len(s)`, iterate |
| struct | attribute access | `obj.Field`, `obj.Field = ...` (Go exported field names) |
| func | callable | `fn(arg)` |
| `[]byte` | **list of ints, NOT `bytes`** | mind this |
| `nil` | `None` | |
| `chan`, `complex` | **error** (unsupported, never a panic) | don't pass these |

**Starlark → Go (your results back to the host):** `None`→nil, `bool/float/string/bytes`→native, `int`→`int64`/`uint64`/`*big.Int` **by magnitude** (large ints never silently truncate), `list`/`tuple`→`[]interface{}`, `dict`→`map`, `set`→`map[..]bool`.

**Gotchas (all hardened — script input can never panic the host):**
1. **Deterministic order** — a Go map is exposed to the script in **sorted** key order, not Go's random order.
2. **Checked conversions** — numeric overflow, `int→string` codepoint, float-truncation **error** rather than corrupt.
3. **`None` only for nullable Go kinds** (pointer/interface/slice/map); using it elsewhere errors.
4. Large-int and tuple/bytes **map keys** compare by value (work correctly).

---

## 4. Standard library (starlet — 21 builtin modules)

These 21 modules ship inside starlet and are the always-available core. **How to read each entry:** the **signature** (with default args), the **return type**, a one-line meaning, and a verified `input → output` example. Object-returning functions list their object's methods/attributes. The examples are read from source — accurate, though abridged to the common cases; each module's own `README.md` is the full contract.

**Loading convention.** Most modules are a single namespaced struct: `load("math", "math")` then `math.floor(x)`; you can also import members directly: `load("math", "floor")`. The **one exception is `go_idiomatic`**, a *flat* module whose members are top-level names: `load("go_idiomatic", "sleep", "nil")`.

**The `try_*` convention.** Across `csv`, `http`, `json`, `path`, `regex`, `serial`, many functions have a `try_`-prefixed twin returning a `(value, error)` tuple (`error` is a string or `None`) instead of aborting — use it when you want to handle failure. (Plain Starlark has no `try`/`except`; this is the idiom.)

**Capability** of each module (pure / log / process / filesystem / network) is noted per entry and governs whether a sandboxed host lets you load it (§7).

---

### Safe set — no network, no filesystem (the StarBox `SafeModuleSet`)

These 15 modules carry **no network and no filesystem reach**, so a locked-down host keeps them loadable. Most are pure computation; the one exception is **`go_idiomatic`**, classified **log + process** (its `eprint`/`pprint` write the host's stderr and `sleep`/`exit` touch run control) — it stays in Safe because the hard line Safe never crosses is network or disk, not stderr.

#### `go_idiomatic`  *(flat module; capability: log + process)*
Go-flavored globals, constructors, and helpers. Members are **top-level names** (no namespace): `load("go_idiomatic", "length", "hex")`.

Constants: **`true`** / **`false`** / **`nil`** — aliases for `True` / `False` / `None`.

- **`eval(source, vars={})`** → `value` — evaluate a single read-only Starlark expression against an explicit copy of `vars` (no implicit caller locals or outer host capabilities; frozen native values only). *e.g.* `eval("price * qty", vars={"price": 12, "qty": 3})` → `36`.
- **`try_eval(source, vars={})`** → `(value, error_info)` — Go-style value/error twin of `eval`; `error_info == None` on success, otherwise a 6-field dict (`phase`, `message`, `line`, `column`, `kind`, `code`). *e.g.* `try_eval("price")` → `(None, {"phase": "resolve", …})`.
- **`length(obj)`** → `int` — Unicode code-points for `str`, byte count for `bytes`, else element count. *e.g.* `length("水光肌")` → `3` (vs builtin `len(...)` → `9`).
- **`sum(iterable, start=0)`** → `int`/`float` — left-to-right sum; `None` items count as 0. *e.g.* `sum([1,2,3])` → `6`; `sum([1,2,4], start=8)` → `15`.
- **`distinct(iterable)`** → `list`/`tuple`/`set` — dedup, first-seen order. *e.g.* `distinct([1,2,2,3,3,3])` → `[1, 2, 3]`.
- **`hex(x)`** / **`oct(x)`** / **`bin(x)`** → `str` — base-16/8/2 string with `0x`/`0o`/`0b` prefix (arbitrary precision, sign before prefix). *e.g.* `hex(255)` → `0xff`; `oct(255)` → `0o377`; `bin(-255)` → `-0b11111111`.
- **`bytes_hex(bytes, sep="", bytes_per_sep=1)`** → `str` — two hex digits per byte, optional grouping separator. *e.g.* `bytes_hex(b"123456")` → `313233343536`; `bytes_hex(b"123456", "_", 4)` → `3132_33343536`.
- **`is_nil(x)`** → `bool` — `True` for `None` or a nil Go wrapper (it is **not** a truthiness test). *e.g.* `is_nil(None)` → `True`.
- **`sleep(secs)`** → `None` *(Process)* — block the thread `secs` (int/float) seconds; cancellable via the run context.
- **`exit(code=0)`** / **`quit(code=0)`** → *halts* *(Process)* — stop the script with exit code 0–255.
- **`module(name, **kv)`** → `module` — named, **non-comparable** namespace. *e.g.* `module("rose", a=100)` prints `<module "rose">`.
- **`struct(**kv)`** → `struct` — anonymous, field-comparable record; `str()` sorts fields. *e.g.* `struct(rose="red", lily="white")` → `struct(lily = "white", rose = "red")`.
- **`make_struct(name, **kv)`** → `struct` — like `struct` but with a named constructor used in `str()` + equality. *e.g.* `make_struct("rose", color="red")` → `rose(color = "red")`.
- **`shared_dict()`** / **`make_shared_dict(name="", data=None)`** → `shared_dict` — thread-safe dict (for concurrent hosts). *e.g.* `make_shared_dict("d", {"a": 1})` → `d({"a": 1})`.
- **`to_dict(v)`** → `dict` — convert a `dict`/`module`/`struct`/`GoStruct`/`shared_dict` to a plain dict. *e.g.* `to_dict(struct(name="Alice", age=30))` → `{"age": 30, "name": "Alice"}`.
- **`eprint(*args, sep=" ")`** → `None` *(Log)* — `print` to **stderr**, bypassing the print handler.
- **`pprint(*args, sep=" ")`** → `None` *(Log)* — print args as 4-space-indented JSON.

**`shared_dict`** object (thread-safe top-level access; **not** iterable — use `.len()`, not `len()`): inherits dict methods (`get`/`items`/`keys`/`pop`/`setdefault`/`update`/`values`/`clear`) plus `.len()` → `int`, `.perform(fn)` → `None` (atomic read-modify-write under lock), `.to_dict()` → `dict` (clone), `.to_json()` → `str`, `.from_json(s)` → `None` (merge a JSON object in). Default formatting and JSON export fail fast on busy owner locks rather than racing unlocked; cross-owner mutable aliases still require application-level synchronization.

```python
load("go_idiomatic", "struct", "make_shared_dict")
print(struct(b=2, a=1))               # → struct(a = 1, b = 2)
sd = make_shared_dict("counts", {"x": 1})
def bump(d): d["x"] += 1
sd.perform(bump)                       # atomic under lock
print(sd.to_json())                    # → {"x":2}
```

#### `math`  *(pure; upstream go.starlark.net)*
Math constants + functions; all args accept int or float. `load("math", "math")` or import a name. Constants: **`e`** = `2.718281828459045`, **`pi`** = `3.141592653589793`.

> ⚠️ **Return-type asymmetry:** `ceil` / `floor` return **`int`**, but `round` returns **`float`**.

- **`ceil(x)`** → `int` — smallest integer ≥ x. *e.g.* `ceil(3.2)` → `4`.
- **`floor(x)`** → `int` — largest integer ≤ x. *e.g.* `floor(3.7)` → `3`.
- **`round(x)`** → `float` — nearest integer, half away from zero. *e.g.* `round(2.5)` → `3.0`.
- **`fabs(x)`** → `float` — absolute value. *e.g.* `fabs(-3)` → `3.0`.
- **`pow(x, y)`** → `float` — x to the y. *e.g.* `pow(2, 10)` → `1024.0`.
- **`sqrt(x)`** → `float`, **`exp(x)`** → `float`. *e.g.* `sqrt(9)` → `3.0`.
- **`log(x, base=e)`** → `float` — logarithm (natural by default). *e.g.* `log(8, 2)` → `3.0`.
- **`mod(x, y)`** → `float` (sign of x); **`remainder(x, y)`** → `float` (IEEE 754); **`copysign(x, y)`** → `float`.
- Trig (→ `float`, radians): `sin cos tan asin acos atan atan2(y, x) hypot(x, y)`.
- Hyperbolic (→ `float`): `sinh cosh tanh asinh acosh atanh`.
- **`degrees(x)`** / **`radians(x)`** → `float` — convert. *e.g.* `degrees(pi)` → `180.0`. · **`gamma(x)`** → `float`.

(No `**` operator, no `inf`/`nan` constants.)

#### `string`  *(pure)*
Rune-aware string helpers (operate by Unicode codepoint, not byte). `load("string", "truncate")`. Constants: `ascii_lowercase ascii_uppercase ascii_letters digits hexdigits octdigits punctuation whitespace printable`.

- **`length(v)`** → `int` — rune count (str) / byte length (bytes) / element count. *e.g.* `length("héllo")` → `5`.
- **`reverse(v)`** → `str`/`bytes` — reverse by rune/byte. *e.g.* `reverse("abc")` → `"cba"`.
- **`escape(s)`** / **`unescape(s)`** → `str`/`bytes` — HTML escape/unescape. *e.g.* `escape("a<b")` → `"a&lt;b"`.
- **`quote(s)`** / **`unquote(s)`** → `str`/`bytes` — Go-style quote / robust unquote. *e.g.* `unquote('"hi"')` → `"hi"`.
- **`index(s, sub)`** → `int` — rune index of first `sub`, **errors** if absent; **`find(s, sub)`** → `int` returns `-1` if absent. *e.g.* `find("abc", "z")` → `-1`.
- **`rindex(s, sub)`** / **`rfind(s, sub)`** → `int` — last occurrence (errors / `-1`).
- **`substring(s, start, end=len)`** → `str` — rune slice (negatives wrap). *e.g.* `substring("héllo", 1, 3)` → `"él"`.
- **`codepoint(s, index)`** → `str` — single char at rune `index`. *e.g.* `codepoint("héllo", 1)` → `"é"`.
- **`head(s, n)`** / **`tail(s, n)`** → `str` — first/last `n` runes (never splits a char). *e.g.* `head("hello", 2)` → `"he"`.
- **`head_lines(s, n)`** / **`tail_lines(s, n)`** → `str` — first/last `n` lines. *e.g.* `head_lines("a\nb\nc", 2)` → `"a\nb"`.
- **`truncate(s, length, suffix="...")`** → `str` — shorten to ≤`length` runes incl. suffix. *e.g.* `truncate("hello world", 8)` → `"hello..."`.

(Complements the built-in `str` methods, which are byte-oriented.)

#### `struct`  *(pure; upstream — surfaced via `go_idiomatic`)*
An immutable, comparable record. In starlet it is loaded through `go_idiomatic`: `load("go_idiomatic", "struct", "make_struct", "module")` (there is no standalone `struct` module to `load`, though `struct` is also a member name registered in the builtin set).

- **`struct(**kwargs)`** → `struct` — fields by attribute; `str()` prints sorted; equal iff same constructor + fields; hashable iff all fields are. *e.g.* `struct(a=1, b=2)` → `struct(a = 1, b = 2)`; `struct(a=1) == struct(a=1)` → `True`.
- **`make_struct(name, **kwargs)`** → `struct` — named constructor in `str()`/equality. *e.g.* `make_struct("rose", color="red", price=100)` → `rose(color = "red", price = 100)`.
- **`module(name, **kwargs)`** → `module` — like a struct but `str()` hides fields (`<module "name">`) and it is **not** comparable.

Structs are immutable (no field assignment after construction). Use `go_idiomatic.to_dict(s)` for a mutable/serializable copy.

#### `time`  *(pure; upstream)*
Time/duration values, parsing, formatting, and time↔duration arithmetic. **Load: `load("time", "time")`** — the module is namespaced `time`, its constructor is the member `time.time`.

- **`now()`** → `time.time` — current time (host may pin a deterministic clock).
- **`time(year=, month=, day=, hour=, minute=, second=, nanosecond=, location=)`** → `time.time` — all keyword-optional; default UTC. *e.g.* `time(year=2021, month=3, day=22)`.
- **`from_timestamp(sec, nsec=0)`** → `time.time` — from Unix seconds.
- **`parse_time(x, format=RFC3339, location="UTC")`** → `time.time`. *e.g.* `parse_time("2021-03-22T23:20:50Z")`.
- **`parse_duration(d)`** → `time.duration`. *e.g.* `parse_duration("90m")` → `1h30m0s`.
- **`is_valid_timezone(loc)`** → `bool`. *e.g.* `is_valid_timezone("UTC")` → `True`.
- Duration constants (`time.duration`): `nanosecond microsecond millisecond second minute hour`.

**`time.time`** object — attrs (`int`): `.year .month .day .hour .minute .second .nanosecond .unix .unix_nano`. Methods: `.format(layout)` → `str` (Go reference layout, e.g. `"2006-01-02"`), `.in_location(name)` → `time.time`. *e.g.* `time(year=2021, month=3, day=22).format("2006-01-02")` → `"2021-03-22"`.

**`time.duration`** object — attrs: `.hours`/`.minutes`/`.seconds` → `float`; `.milliseconds`/`.microseconds`/`.nanoseconds` → `int`. *e.g.* `parse_duration("90m").hours` → `1.5`.

**Arithmetic** (type-checked, both types totally ordered): `duration + duration` → `duration`; `duration * int` → `duration`; `duration / duration` → `float`; `time + duration` → `time`; **`time - time` → `duration`**. *e.g.* `now() - parse_time("...")` → a `duration`.

#### `json`  *(pure)*
JSON encode/decode + pretty-print, JSONPath query/eval, LLM-output repair, JSON-Schema validation. `load("json", "json")`. Extends the upstream stdlib `json`.

- **`encode(x)`** → `str` — compact JSON text. *e.g.* `encode({"a":10,"b":20})` → `'{"a":10,"b":20}'`.
- **`decode(x, default?)`** → `value` — parse (integral numbers→`int`, else `float`); returns `default` on bad input if given, else errors. *e.g.* `decode('{"a":10}')` → `{"a": 10}`.
- **`indent(str, *, prefix="", indent="\t")`** → `str` — re-format valid JSON text (keyword-only opts). *e.g.* `indent('{"a":1}', indent="  ")` → `'{\n  "a": 1\n}'`.
- **`dumps(obj, indent=0)`** → `str` — encode (also handles host struct/module); `indent` = spaces per level, `0` = compact. *e.g.* `dumps({"a":1}, indent=2)` → `'{\n  "a": 1\n}'`.
- **`path(data, path)`** → `list` — JSONPath query → list of matches. *e.g.* `path('{"a":[1,2]}', "$.a[*]")` → `[1, 2]`.
- **`eval(data, expr)`** → `value` — evaluate a JSONPath expression. *e.g.* `eval({"value":10}, "$.value > 5")` → `True`.
- **`repair(text)`** → `str` — recover valid JSON *text* from messy/LLM output (strips fences, fixes quotes/trailing commas). *e.g.* `repair('{"a": 1,}')` → `'{"a": 1}'`.
- **`validate(data, schema)`** → `None` — JSON-Schema check; `None` if conforming, else errors. External `$ref` rejected (stays pure).

`try_*` twins (→ `(value, None)` / `(None, error_str)`): `try_dumps try_encode try_decode try_indent try_path try_eval try_repair`. **`try_validate(data, schema)`** is three-way: `(True, None)` conforms / `(False, details)` invalid / `(None, error)` could-not-run. *e.g.* validating `{"age": -3}` against `minimum: 0` → `(False, "at /age: must be >= 0 but found -3")`.

```python
load("json", "json")
print(json.dumps({"a": 1}, indent=2))          # → {\n  "a": 1\n}
print(json.path('{"x":[1,2,3]}', "$.x[*]"))    # → [1, 2, 3]
print(json.decode(json.repair("{'a': 1,}")))    # → {"a": 1}
```

#### `regex`  *(pure — the modern regex; prefer over `re`)*
Python-`re`-style regex on Go's RE2 (linear-time; no backtracking/lookaround/backreferences). `load("regex", "compile")`. **Flags are integer constants** (OR-able): `I`/`IGNORECASE`=2, `M`/`MULTILINE`=8, `S`/`DOTALL`=16.

- **`compile(pattern, flags=0)`** → `regex.Pattern`. *e.g.* `compile(r"\d+")` → a Pattern.
- **`search(pattern, string, flags=0)`** → `regex.Match`/`None` — first match anywhere. *e.g.* `search(r"\d+", "ab12cd").group()` → `"12"`.
- **`match(...)`** → `regex.Match`/`None` — anchored at start; **`fullmatch(...)`** → whole-string.
- **`findall(pattern, string, flags=0)`** → `list` — full matches (no group), the group (1 group), or a tuple per match (≥2 groups). *e.g.* `findall(r"\d", "a1b2")` → `["1", "2"]`.
- **`finditer(...)`** → `tuple` of `regex.Match`.
- **`sub(pattern, repl, string, count=0, flags=0)`** → `str` — `repl` is a template (`\1`/`\g<name>`, **Python** syntax) or a callable taking a Match. *e.g.* `sub(r"\d", "#", "a1b2")` → `"a#b#"`.
- **`subn(...)`** → `(str, int)` (text + count). *e.g.* `subn(r"\d", "#", "a1b2")` → `("a#b#", 2)`.
- **`split(pattern, string, maxsplit=0, flags=0)`** → `list` — capture-group text **is** included (Python semantics). *e.g.* `split(r",", "a,b,c")` → `["a", "b", "c"]`.
- **`escape(pattern)`** → `str` — quote metacharacters. *e.g.* `escape("a.b")` → `"a\.b"`.

`try_compile`, `try_search` are the `try_*` twins.

**`regex.Pattern`** — attrs `.pattern`→`str`, `.flags`→`int`, `.groups`→`int`. Methods mirror the module fns without the pattern arg: `.search/.match/.fullmatch/.findall/.finditer/.split/.sub/.subn`.
**`regex.Match`** — attrs `.string`→`str`, `.re`→`regex.Pattern`. Methods: `.group(*idx)`→`str`/`None`/`tuple`, `.groups(default=None)`→`tuple`, `.groupdict(default=None)`→`dict`, `.start(g=0)`/`.end(g=0)`→`int`, `.span(g=0)`→`(int,int)`, `.expand(template)`→`str`. *e.g.* for `search(r"(\d)(\d)", "x12")`: `.group(1)`→`"1"`, `.groups()`→`("1","2")`, `.span()`→`(1, 3)`.

```python
load("regex", "compile")
m = compile(r"(?P<word>\w+)").search("hello world")
print(m.group("word"))   # → hello
```

#### `re`  *(pure — legacy/frozen; use `regex` for new code)*
Older Python-`re` subset on the same RE2 engine. `load("re", "re")`. **Flags are NOT supported** — a non-zero `flags` errors; use inline `(?i)`/`(?m)`/`(?s)`. No `try_*` twins.

- **`compile(pattern, flags=0)`** → `regexp` object (`str()` is the pattern).
- **`search(pattern, string, flags=0)`** → `list`/`None` — the `[start, end]` byte-index pair, or `None`. *e.g.* `search(r"\d+", "ab12")` → `[2, 4]`.
- **`match(pattern, string, flags=0)`** → `list` — `[(full, g1, …)]` or `[]`. *e.g.* `match(r"(\d)(\d)", "12x")` → `[("12", "1", "2")]`.
- **`findall(pattern, string, flags=0)`** → `tuple`. *e.g.* `findall(r"\d", "a1b2")` → `("1", "2")`.
- **`split(pattern, string, maxsplit=0, flags=0)`** → `tuple` — capture-group text **NOT** included (differs from `regex`). *e.g.* `split(r",", "a,b,c")` → `("a", "b", "c")`.
- **`sub(pattern, repl, string, count=0, flags=0)`** → `str` — `repl` uses **Go** template syntax (`$1`/`${name}`/`$$`), not Python `\1`; no callable repl. *e.g.* `sub(r"\d", "#", "a1b2")` → `"a#b#"`.

#### `hashlib`  *(pure)*
One-shot digests of `str`/`bytes`, returned as lowercase hex `str` (a string and its `bytes` hash identically). `load("hashlib", "sha256")`. No streaming/hasher object.

- **`md5(data)`** → `str` (32 hex). *e.g.* `md5("Aloha!")` → `de424bf3e7dcba091c27d652ada485fb`.
- **`sha1(data)`** → `str` (40 hex). · **`sha256(data)`** → `str` (64 hex). · **`sha512(data)`** → `str` (128 hex). *e.g.* `sha256("")` → `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`.

#### `base64`  *(pure)*
Base64 encode/decode; alphabets `standard` (default), `standard_raw` (unpadded), `url`, `url_raw`. `load("base64", "encode")`.

- **`encode(data, encoding="standard")`** → `str` — encode a `str`/`bytes`. *e.g.* `encode("hello")` → `aGVsbG8=`; `encode("hello", encoding="standard_raw")` → `aGVsbG8`.
- **`decode(data, encoding="standard")`** → `str` — decode (the dialect must match). *e.g.* `decode("aGVsbG8=")` → `hello`.

#### `csv`  *(pure)*
Parse/emit CSV text (string in / string out, no file I/O). `load("csv", "read_all")`.

- **`read_all(source, comma=",", comment="", lazy_quotes=False, trim_leading_space=False, fields_per_record=0, skip=0, limit=0)`** → `list` of `list` of `str`. *e.g.* `read_all("a,b\n1,2")` → `[["a", "b"], ["1", "2"]]`.
- **`read_dict(source, …, skip=0, limit=0)`** → `list` of `dict` — first row = header → row dicts. *e.g.* `read_dict("a,b\n1,2")` → `[{"a": "1", "b": "2"}]`.
- **`write_all(data, comma=",")`** → `str` — rows → CSV text (bool→`true`/`false`, None→empty cell). *e.g.* `write_all([["a","b"],[1,2]])` → `"a,b\n1,2\n"`.
- **`write_dict(data, header, comma=",")`** → `str` — dicts → CSV using `header` for column order. *e.g.* `write_dict([{"a":1,"b":2}], ["a","b"])` → `"a,b\n1,2\n"`.

`try_*` twins: `try_read_all try_read_dict try_write_all try_write_dict`.

#### `random`  *(pure; OS CSPRNG, no seeding — output is non-deterministic by design)*
Cryptographically-random values. `load("random", "randint")`.

- **`randbytes(n=10)`** → `bytes`. · **`randstr(chars, n=10)`** → `str` (each char from `chars`). · **`randb32(n=10, sep=0)`** → `str` (base32).
- **`randint(a, b)`** → `int` — inclusive `a ≤ N ≤ b`. *e.g.* `randint(1, 1)` → `1`.
- **`random()`** → `float` in `[0.0, 1.0)`. · **`uniform(a, b)`** → `float`.
- **`choice(seq)`** → element — one random item. *e.g.* `choice((3,3,3))` → `3`.
- **`choices(population, weights=None, cum_weights=None, k=1)`** → `list` — `k` draws **with replacement**. *e.g.* `choices([1,2,3], weights=[0,1,0])` → `[2]`.
- **`shuffle(seq)`** → `None` — Fisher-Yates in place (needs a list).
- **`uuid()`** → `str` — RFC 4122 v4 (36 chars). *e.g.* `len(uuid())` → `36`.

#### `stats`  *(pure)*
Statistics over iterables of int/float (ints promoted to float). Scalars → `float`, vectors → `list`. `load("stats", "mean")`. All deterministic **except `sample`**.

- Central tendency (→ `float`): **`mean`/`average`**, **`median`**, **`geometric_mean`/`harmonic_mean`/`trimean`/`midrange`**; **`mode(data)`** → `list` (most-frequent value(s)). *e.g.* `mean([1,2,3,4])` → `2.5`; `mode([1,1,2,3,3])` → `[1.0, 3.0]`.
- Spread (→ `float`): **`variance`/`population_variance`**, **`sample_variance`** (n−1), **`standard_deviation`/`stddev`**, **`stddev_sample`**, **`percentile(data, p)`** (p in 0–100). *e.g.* `variance([1,2,3,4,5])` → `2.0`; `percentile([1,2,3,4,5], 50)` → `2.5`.
- Correlation (→ `float`): **`covariance`/`covariance_population`**, **`correlation`/`pearson`**. *e.g.* `pearson([1,2,3], [1,2,3])` → `1.0`.
- Vectors: **`euclidean_distance`/`manhattan_distance(d1, d2)`** → `float`; **`softmax(data)`/`sigmoid(data)`** → `list`. *e.g.* `euclidean_distance([3,4],[0,0])` → `5.0`.
- **`sample(data, take, replace=False)`** → `list` — random draw (the one non-deterministic fn).

#### `atom`  *(pure)*
Lock-free atomic cells for concurrent hosts (int64 / float64 / string). `load("atom", "new_int")`. Cells are hashable, ordered, truthy-when-nonzero.

- **`atom.new_int(value=0)`** → `atom_int`. · **`atom.new_float(value=0.0)`** → `atom_float`. · **`atom.new_string(value="")`** → `atom_string`.
- **`atom_int`** methods: `.get()`→`int`, `.set(v)`→`None`, `.cas(old, new)`→`bool`, `.add(d)`/`.sub(d)`→`int`, `.inc()`/`.dec()`→`int`.
- **`atom_float`** methods: `.get`/`.set`/`.cas`/`.add`/`.sub` (float; no inc/dec).
- **`atom_string`** methods: `.get`/`.set`/`.cas`.

```python
load("atom", "new_int")
x = new_int()
x.inc(); x.set(20)
print(x.add(5), x.cas(25, 100), x.get())   # → 25 True 100
```

#### `serial`  *(pure)*
Lossless round-trip of Starlark values that plain JSON drops — `bytes`, `set`, `tuple`, big `int`, `time`, non-string-keyed dicts. `load("serial", "dumps")`. Either lossless or a clear error (never silently lossy); output is deterministic (usable as a cache key).

- **`dumps(value)`** → `str` — deterministic JSON-envelope text. *e.g.* `dumps({"b": 2, "a": 1})` → `'{"a":1,"b":2}'`. Rejects functions/structs/host objects/non-finite floats/cycles.
- **`loads(s)`** → `value` — reconstruct a fresh, **unfrozen** value. *e.g.* `loads('[1,2,3]')` → `[1, 2, 3]`.
- **`try_dumps(value)`** / **`try_loads(s)`** → `(value, None)` / `(None, error_str)`.

*e.g.* `loads(dumps(x)) == x` preserves type for `set`/`tuple`/`bytes`/big-int (`type(loads(dumps((1,2))))` → `tuple`).

---

### Log / process — runtime info & output (not in Safe; in Network/Full sets)

#### `log`  *(capability: log)*
Five-level logging (zap-backed). `load("log", "info")`. Every fn is `(msg, *misc, **fields)`: required string `msg`, extra positionals appended as text, kwargs attached as structured fields.

- **`debug(msg, *misc, **fields)`** / **`info(...)`** / **`warn(...)`** → `None`. *e.g.* `info("started", port=8080)` logs `INFO started {"port": 8080}`.
- **`error(msg, *misc, **fields)`** → `None` — logs at ERROR but **does not** halt the script.
- **`fatal(msg, *misc, **fields)`** → *halts* — logs (no `os.Exit`) then raises an error that stops the script.

#### `runtime`  *(capability: process)*
Host/process info + env read/write. `load("runtime", "getenv")`. Constants captured once at first load. (Not in Safe or Network; only in the Full set.)

- **`uptime()`** → `time.duration` — since app start.
- **`getenv(key, default=None)`** → `str`/`default`. *e.g.* `getenv("NOPE", 1000)` → `1000`.
- **`putenv(key, value)`** / **`setenv(key, value)`** → `None` — set an env var (value coerced to string; mutates the **host process**).
- **`unsetenv(key)`** → `None`.
- Constants: `hostname workdir homedir tempdir` (`str`), `os arch gover` (`str`, e.g. `darwin`/`arm64`/`go1.19`), `pid ppid uid gid` (`int`), `app_start` (`time.time`).

---

### Filesystem / network — gated; only in the Full (fs) or Network (net) sets

#### `file`  *(capability: filesystem)*
Read/write/append files and stream lines, plus stat/copy. `load("file", "read_file")`. Operates on the real OS filesystem.

- **`read_file(name)`** → `str` (whole file). · **`read_bytes(name)`** → `bytes`. · **`read_string(name)`** → `str` (trailing newline trimmed).
- **`write_file(name, data)`** / **`write_bytes(name, data)`** → `int` (bytes written, truncating). · **`append_file`/`append_bytes`** → `int`.
- **`read_lines(name)`** → `list` of `str`. · **`write_lines`/`append_lines(name, lines)`** → `int`. · **`readlines(name)`** → lazy line iterator.
- **`count_lines(name)`** → `int`. · **`head_lines(name, n)`** / **`tail_lines(name, n)`** → `list` of `str`.
- **`copyfile(src, dst)`** / **`copytree(src, dst)`** → `None`. · **`exists(name)`** → `bool`. · **`getsize(name)`** → `int`. · **`trim_bom(data)`** → strips a UTF-8 BOM.
- **`stat(name)`** → `file.stat` object — attrs include `.name`/`.path` (`str`), `.size` (`int`), `.type` (`str`), `.is_dir` (`bool`), `.modtime`, `.perm`.

#### `path`  *(capability: filesystem + process)*
Lexical (posix-string) path ops + filesystem ops. `load("path", "join")`.

> ⚠️ **`chdir` changes the working directory of the WHOLE PROCESS** — not just your script. This is **by design, not a bug**: Go has no per-goroutine working directory (`os.Chdir` is inherently process-global), so the effect leaks across every machine/goroutine in the host, races with concurrent scripts, and persists after your script ends. It is deliberately kept honest (rather than faking a per-script CWD) and gated behind the `filesystem` capability — **do not call it from multi-tenant or untrusted scripts**; prefer absolute paths. The *lexical* functions are unaffected: they never touch the process CWD, and `relpath` even **errors** on mixing an absolute path with a relative `start` rather than silently resolving it against the process CWD (use `abs()` first if you want that).

Lexical (pure string, same on every OS):
- **`join(*paths)`** → `str`. *e.g.* `join("a", "b", "c")` → `"a/b/c"`; `join("a", "/b")` → `"/b"`.
- **`basename(path)`** / **`dirname(path)`** → `str`. *e.g.* `basename("a/b.txt")` → `"b.txt"`.
- **`normpath(path)`** → `str` — collapse `//`, `.`, `..`. *e.g.* `normpath("a/c/../b")` → `"a/b"`.
- **`split(path)`** → `(head, tail)`; **`splitext(path)`** → `(root, ext)`. *e.g.* `splitext("a.tar.gz")` → `("a.tar", ".gz")`.
- **`isabs(path)`** → `bool`; **`expanduser(path)`** → `str`; **`relpath(path, start=".")`** → `str`. *e.g.* `relpath("a/b/c", "a/b")` → `"c"`.

Filesystem (real OS):
- **`abs(path)`** → `str`; **`getcwd()`** → `str`; **`chdir(path)`** → `None` (global side effect — see warning); **`mkdir(path, mode=0o755)`** → `None`.
- **`exists`/`is_file`/`is_dir`/`is_link(path)`** → `bool`.
- **`listdir(path, recursive=False, filter=None)`** → `list` of `str` — entries (full paths), optional recursion + `filter(path)->bool`.

`try_abs`, `try_relpath` are the `try_*` twins.

#### `http`  *(capability: network)*
A `requests`-like HTTP **client** (outbound). `load("http", "http")`. Default timeout 30s.

- **`get(url, params=None, headers=None, body=None, json_body=None, form_body=None, auth=(), timeout=30.0, allow_redirects=True, verify=True, raise_for_status=False)`** → `http.response` — same signature for **`put post delete head patch options postForm`**. (`body`/`json_body`/`form_body` are mutually exclusive.) *e.g.* `get("https://httpbin.org/get").status_code` → `200`.
- **`call(method, url, …)`** → `http.response`. · **`set_timeout(t)`** → `None`; **`get_timeout()`** → `float`.
- `try_*` twins: `try_get try_post try_postForm try_put try_delete try_head try_patch try_options try_call` (→ `(response, None)` / `(None, error_str)`).

**`http.response`** — attrs `.url`→`str`, `.status_code`→`int`, `.ok`→`bool` (200–299), `.headers`→`dict`, `.encoding`→`str`. Methods: `.body()`→`str` (re-readable), `.json()`→`value` (`None` on parse error), `.try_body()`/`.try_json()`→`(value, None)`/`(None, err)`.

```python
load("http", "http")
res = http.get("https://api.example.com", params={"q": "x"})
print(res.status_code, res.ok, res.json())
```

#### `net`  *(capability: network)*
Network diagnostics — DNS + TCP/HTTP connect pings (round-trips in ms). `load("net", "tcping")`.

- **`nslookup(domain, dns_server=None, timeout=10)`** → `list` of `str` (IP strings). *e.g.* `nslookup("8.8.8.8")` → `["8.8.8.8"]`.
- **`tcping(hostname, port=80, count=4, timeout=10, interval=1)`** → `statistics`.
- **`httping(url, count=4, timeout=10, interval=1)`** → `statistics` (GET, measures connect time; 3xx counts as success).

**`statistics`** struct — `.address`→`str`, `.total`/`.success`→`int`, `.loss`→`float` (0–100), `.min`/`.avg`/`.max`/`.stddev`→`float` (ms). *e.g.* `tcping("127.0.0.1").success > 0` → `True`.

---

## 5. Domain modules (starpkg)

The higher-level libraries — sqlite, web, llm, gum, … Each is **its own repo** under the `starpkg` org. Important loading facts:

- **They are NOT part of any starlet/StarBox module set.** A Go host must register each one's loader explicitly (StarBox `AddModuleLoader(name, loader)` or `AddNamedModules` for builtins won't include them). If a host hasn't registered, say, `cache`, then `load("cache", …)` fails with a withheld-module error — that is expected, not a bug.
- **Config-bearing modules** auto-expose `get_<key>()` / `set_<key>(v)` accessors and read `NAME_<KEY>` env vars; **secrets are set-only** (e.g. `set_openai_api_key`, never read back).
- **The per-function lists below are an abridged quick reference** for the common path. Each module's `README.md` / `docs/API.md` is the complete, authoritative signature set (some functions — e.g. `llm.chat`, the `web` response builders — take more options than shown).

### Roster & status

| Module | `load` name | Capability | Status | Notes |
|---|---|---|---|---|
| `sqlite` | `sqlite` | filesystem + network | published (`v0.2.2`) | SQLite + remote libSQL; host `HostPolicy` gates UDFs |
| `web` | `web` | network + filesystem | published (`v0.1.1`) | inbound HTTP **server**; `static_dir` bound to host root |
| `llm` | `llm` | network + filesystem | published (`v0.1.1`) | OpenAI-compatible chat + image (`image_file` uses fs); `HostPolicy` |
| `email` | `email` | network + filesystem | published (`v0.1.1`) | send via Resend (`attachment_file` uses fs) |
| `cmd` | `cmd` | process (**disabled until host enables**) | published (`v0.1.2`) | run host commands; host `Policy.EnvKeys` allowlist |
| `markdown` | `markdown` | pure | published (`v0.1.1`) | Markdown → HTML (input & deadline caps) |
| `gum` | `gum` | process (interactive needs a TTY) | published (`v0.2.1`) | terminal UI (Charm v2; depth/area/editor host controls) |
| `qrcode` | `qrcode` | pure | published (`v0.1.1`) | QR codes (host output size cap) |
| `liquid` | `liquid` | pure | published (`v0.1.1`) | Shopify Liquid templates (render deadline & binding isolation) |
| `toml` | `toml` | pure | published (`v0.1.1`) | TOML decode/encode (input/depth/node caps) |
| `yaml` | `yaml` | pure | published (`v0.1.1`) | YAML decode/encode (exact big ints, alias/merge caps) |
| `totp` | `totp` | pure | published (`v0.1.1`) | TOTP one-time passwords (code length & host `max_skew`) |
| `cache` | `cache` | pure | published (`v0.1.1`) | in-process TTL cache |
| `emoji` | `emoji` | pure | published (`v0.1.1`) | emoji/symbol conversion (input/length/bigint guards) |

> **Not in the default scope:** `s3` (object storage) exists as an **untagged Beta** repo and is currently deferred. `mq`, `excel`, and `regex` repos under `starpkg` are **archived** (`regex` lives in `starlet` stdlib). (`base` `v0.1.4` is shared config plumbing, not a script-loadable module.)

### `sqlite`  *(capability: filesystem; + network for remote)*
SQLite (file / in-memory) and remote libSQL (Turso). `load("sqlite", "connect")`.

- **`connect(database=":memory:", timeout?, foreign_keys?, journal_mode?, …)`** → `connection` — open/create a DB (`":memory:"` for ephemeral).
- **`connect_remote(url, auth_token?)`** → `connection` *(adds network)* — Turso/libSQL.
- **`register_function(name, func, num_args?, deterministic?)`** → `None` — expose a Starlark fn as a SQL function.

**`connection`** object:
- **`execute(query, params?)`** → `int` — run a statement, returns affected rowcount. *e.g.* `db.execute("INSERT …", [a, b])` → `1`.
- **`query(query, params?)`** → `list` of `dict` — **rows as dicts** keyed by column. *e.g.* `db.query("SELECT name FROM t")` → `[{"name": "Ada"}, …]`.
- **`query_one(query, params?)`** → `dict`/`None` — first row or `None`.
- **`batch(queries)`** → executes several statements. · **`prepare(query)`** → prepared **statement** (write side); **`prepare_query(query)`** → prepared **query** (read side); **`begin()`** → `transaction`.
- Helpers: **`create_table(name, schema)`** / **`drop_table(name)`** / **`table_exists(name)`**→`bool`; **`insert(table, values)`**→`int` (new rowid); **`insert_many(table, rows)`**; **`update(table, values, where)`**; **`upsert(table, values, conflict_columns)`**; **`delete(table, where)`**; **`select(table, columns?, where?, order_by?, limit?, offset?)`**→`list` of `dict`; **`count(table, where?)`**→`int`; **`tables()`**→`list` of `str`; **`table_info(t)`**→`list` of `dict`; **`attach`/`detach`**; **`close()`**.

```python
load("sqlite", "connect")
db = connect(":memory:")
db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, score INTEGER)")
id = db.insert("users", {"name": "Alice", "score": 95})   # → 1
for row in db.query("SELECT name, score FROM users WHERE score > ?", [90]):
    print(row["name"], row["score"])                       # → Alice 95
print(db.count("users"))                                    # → 1
db.close()
```

### `web`  *(capability: network; + filesystem for static/file responses)*
A Flask-style HTTP **server** (inbound). `load("web", "create_server", "json_response")`.

- **`create_server(host?, port?, server_header?)`** → `server`.
- Response builders → a response value: **`response(body, status?, headers?)`**, **`json_response(data, …)`**, **`html_response(content, …)`**, **`text_response(text, …)`**, **`file_response(path, …)`** *(fs)*, **`send_file(path, …)`** *(fs)*, **`send_data(data, filename, …)`**, **`redirect(location, status?)`**, **`error_response(status, message?)`**.
- Static: **`static_dir(root, index?, spa?, cache_control?)`**. Auth: **`api_key_auth`/`bearer_auth`/`basic_auth`**. Middleware: **`cors_middleware`/`logging_middleware`/`security_headers_middleware`/`json_middleware`/`rate_limit_middleware`**.

**`server`** methods: **`get/post/put/delete/patch/options/head(path, handler)`**, **`route(...)`**, **`group(prefix)`**, **`static(...)`**, **`use(middleware)`**, **`error_handler(...)`**, **`start()`** (non-blocking), **`stop()`**, **`run()`** (blocking).
**`request`** (passed to handlers) — attrs `.method`/`.path`/`.query`/`.headers`/`.client_ip`; methods `.body()`→`str`, `.json()`→`value`, `.form()`→`dict`, `.files()`, `.param(name)`→`str`, `.cookie(name)`→`str`.

```python
load("web", "create_server", "json_response", "html_response")
srv = create_server(host="localhost", port=8080)
srv.get("/", lambda req: html_response("<h1>Hi</h1>"))
srv.get("/users/{id}", lambda req: json_response({"id": req.param("id")}))
srv.run()   # blocking
```
> For **outbound** HTTP use the stdlib `http` module; `web` is the inbound **server**. Config: `WEB_*` env, with an `allow_public_bind` guardrail against binding `0.0.0.0` unintentionally.

### `llm`  *(capability: network + filesystem for `image_file`)*
OpenAI / OpenAI-compatible chat + image. `load("llm", "chat", "draw")`. Config: `openai_provider openai_endpoint_url openai_gpt_model openai_dalle_model api_version`; the key is **set-only** (`set_openai_api_key`, never read back). Hosts running untrusted scripts should use `llm.NewModuleWithHostPolicy(...)` to bind credentials, endpoint, and local image access. In `starcli v0.1.4`, loading `llm` requires both network and filesystem grants (`--caps full`, or `--caps network --allow-fs`). *(The function signatures below are abridged — see `starpkg/llm/docs/API.md` for every parameter.)*

- **`message(role?, text?, image?, image_file?, image_url?)`** → `dict` — build a chat message (multimodal). *e.g.* `message(role="user", text="hi")` → `{"role": "user", "content": "hi"}`.
- **`chat(text?, messages?, model?, max_tokens?, temperature?, response_format?, stream?, stream_callback?, …)`** → `str` (or a `list`/`struct` with `response_format`) — a completion. *e.g.* `chat(text="Explain quantum computing simply.", max_tokens=100)` → `"…"`.
- **`draw(prompt, model?, size?, quality?, style?, n?, …)`** → `str` (image URL) or `bytes`. *e.g.* `draw(prompt="A cute robot", size="1024x1024")` → an image URL.

```python
load("llm", "chat", "draw")
print(chat(text="One-sentence summary of Starlark."))
print(draw(prompt="A cute robot", size="1024x1024"))
```

### `email`  *(capability: network + filesystem for `attachment_file`)*
Send mail via Resend. `load("email", "send")`. Config: `resend_api_key` (set-only), `sender_domain`. Attachments are bounded by a host-configurable total read-byte limit; in `starcli v0.1.4`, loading `email` requires both network and filesystem grants (`--caps full`, or `--caps network --allow-fs`).

- **`send(subject, html?, text?, to, cc?, bcc?, sender?, from_id?, reply_to?, attachment_file?, attachment?)`** → `struct` with `.success`→`bool`, `.id`→`str`, `.error`→`str`. `to`/`cc`/`bcc` accept a string or list.

```python
load("email", "send")
r = send(subject="Hi", html="<p>Hello</p>", to="r@example.com", sender="s@example.com")
print(r.id if r.success else r.error)
```

### `cmd`  *(capability: process — ships DISABLED)*
Run host commands. `load("cmd", "run", "which")`. **No shell — argv only.**

> **Execution is off until the Go host turns it on, and a script can never turn it on.** The module ships disabled. The host enables it in Go one of two ways: `cmd.NewModuleWithAllow("git", "ls", …)` for a **deny-by-default allowlist** (an empty allowlist runs nothing; only commands whose canonical argv matches an allowlist prefix execute), or `cmd.NewModuleWithAllowAll()` for the explicit **run-anything** escape hatch (bypasses the allowlist — for a fully trusted caller). Either way it stays **argv-only and input-hardened** (control/zero-width characters rejected; never a shell), and the enable/policy decision is **Go-host-only** — no script or environment variable can set or widen it. Calling `run(...)` on a disabled module returns the error `cmd: command execution is disabled; construct the module with cmd.NewModuleWithAllow(...) to enable it with an allowlist`. So do not assume `run("echo", "hi")` will execute — in many embeddings it returns the disabled error.

- **`run(command, cwd?, env?, stdin?, timeout?, combine_output?, capture_output?)`** → `struct` with `.success`→`bool`, `.exit_code`→`int`, `.stdout`/`.stderr`/`.output`→`str`, `.duration`→`float` (only when enabled + allowlisted). *e.g.* (host allowed `go`) `run("go version").stdout` → `"go version go1.25 …"`.
- **`which(command)`** → `str`/`None` — resolve a binary path; **never executes**, so it works regardless of the enable flag. *e.g.* `which("go")` → `"/usr/local/go/bin/go"`.

### `markdown`  *(capability: pure)*
Markdown → HTML (goldmark). `load("markdown", "convert")`. Raw HTML is stripped unless `unsafe=True`.

- **`convert(text, unsafe?, heading_id?, linkify?, table?, task_list?, strikethrough?, footnote?, typograph?, emoji?, hard_wraps?)`** → `str` (HTML). *e.g.* `convert(text="# Hello\n\n**bold**")` → `"<h1>Hello</h1>\n<p><strong>bold</strong></p>\n"`.
- **`create_converter(...)`** → a reusable converter callable; **`custom_converter(...)`** similar.
- **`get_max_input_bytes()`** / **`set_max_input_bytes(n)`** → config.

> For **terminal** Markdown use `gum.md` (ANSI); `markdown` is for HTML (web/email/storage).

### `gum`  *(capability: process; interactive builtins need a TTY)*
Terminal UI / TUI (Charm v2). `load("gum", "style", "confirm")`. 18 builtins, split by whether they need a terminal:

**Headless / non-interactive (safe without a TTY)** — render to a string:
- **`md(text)`** → `str` — Markdown → ANSI. · **`colorize(text, …)`** → `str`. · **`code_block(text, lang=, …)`** → `str`.
- **`style(text, fg=, bg=, bold=, border=, padding=, …)`** → `str`. *e.g.* `style("Hello", fg="212", bold=True, border="rounded")` → a boxed, colored string.
- **`table(headers, rows, …)`** → `str`. *e.g.* `table(["Name","Age"], [["Ada","36"]])` → an ASCII table.
- **`tree(data, …)`** → `str`. · **`compose(blocks, dir="h"|"v", …)`** → `str` (lay blocks out).

**Interactive (need a terminal)** — prompt the user:
- **`input(prompt=, placeholder=, password=, …)`** → `str`. · **`write(…)`** → `str` (multiline). · **`select(options, …)`** → `str`. · **`multi_select(options, limit=, …)`** → `list`. · **`filter(items, …)`** → `str` (fuzzy). · **`confirm(prompt, …)`** → `bool`. · **`file_pick(…)`** → `str`. · **`note(title, description, …)`** / **`md_note(...)`** → `None`. · **`spin(title, …)`** → runs work with a spinner. · **`set_theme(theme)`** → `None`.

```python
load("gum", "style", "table", "confirm")
print(style("Hello", fg="212", bold=True, border="rounded"))     # headless
print(table(["Name", "Age"], [["Ada", "36"], ["Linus", "54"]]))  # headless
if confirm("Proceed?"):                                          # needs a TTY
    print("go")
```

### `qrcode`  *(capability: pure)*
Generate QR codes. `load("qrcode", "encode")`. Returns strings/bytes (no file writes).

- **`encode(content, level?, quiet_zone?)`** → `QR` object. *e.g.* `encode("https://example.com")`.
- **`template(kind, level?, quiet_zone?, **params)`** → `QR` — structured payloads (e.g. `kind="wifi"`).

**`QR`** object — attr `.size`→`int` (module count); methods `.ascii(quiet_zone?)`→`str`, `.pure_ascii(quiet_zone?, on?, off?)`→`str`, `.svg(quiet_zone?, module_size?)`→`str`, `.bmp(quiet_zone?, scale?)`→`bytes`.

```python
load("qrcode", "encode")
qr = encode("https://example.com")
print(qr.size)        # → e.g. 21
print(qr.ascii())     # → an ASCII-art QR code
```

### `liquid`  *(capability: pure)*
Shopify Liquid templates (48 Shopify filters supported). `load("liquid", "render")`.

- **`render(source, vars?)`** → `str` — render a template with variables. *e.g.* `render("Hello {{ name }}!", {"name": "Ada"})` → `"Hello Ada!"`.
- **`parse(source)`** → `Template` — reusable compiled template (`.render(vars)`).
- Config: `get_/set_max_output_size` (default 256 KiB), `get_/set_strict` (default false).

### `toml` / `yaml`  *(capability: pure)*
Config-format decode/encode. `load("yaml", "decode", "encode")` (same shape for `toml`).

- **`decode(text)`** → `value` — parse to dicts/lists/scalars (dates/times surface as RFC 3339 strings; yaml resolves anchors/aliases/merge keys). *e.g.* `decode("name: Ada\ntags: [a, b]")` → `{"name": "Ada", "tags": ["a", "b"]}`.
- **`encode(value)`** → `str`. *e.g.* `encode({"x": 1})` → `"x = 1\n"` (toml) / `"x: 1\n"` (yaml).
- Hardened decoders: `max_depth` (64), `max_nodes` (100000), `max_input_bytes` (5 MiB).

### `totp`  *(capability: pure)*
Time-based one-time passwords (RFC 6238). `load("totp", "new_secret", "generate_code", "validate")`.

- **`new_secret(...)`** → `struct` with `.secret`→`str` (base32), `.url`→`str` (otpauth:// URL).
- **`generate_code(secret, time=?)`** → `str` — the current 6-digit code.
- **`validate(code, secret, time=?)`** → `bool`. *e.g.* `validate(generate_code(k.secret), k.secret)` → `True`.

### `cache`  *(capability: pure)*
In-process key/value cache (FIFO eviction; serializable snapshots). `load("cache", "new_cache")`.

- **`new_cache(max_entries=128, ttl=0)`** → `Cache`.

**`Cache`** object: **`.set(key, value, ttl?)`** → `None`, **`.get(key, default?)`** → value, **`.has(key)`** → `bool`, **`.delete(key)`** → `bool`, **`.clear()`** → `None`, **`.keys()`** → `list`, **`.size()`** → `int`.

```python
load("cache", "new_cache")
c = new_cache(max_entries=1000, ttl=60)
c.set("token", "abc", ttl=10)
print(c.get("token"), c.has("token"), c.size())   # → abc True 1
```

### `emoji`  *(capability: pure)*
Emoji & symbol conversion. `load("emoji", "emojize")`.

- **`emojize(text)`** → `str` — `:name:` → emoji. *e.g.* `emojize("Hi :wave:")` → `"Hi 👋"`.
- **`demojize(text, delimiters?)`** → `str` — emoji → `:name:`.
- **`get(name)`** → `str` (emoji), **`name(emoji)`** → `str`, **`describe(emoji)`** → `str`, **`info()`** → metadata, **`convert(value, kind?)`** → `str`.
- Number/time/letter helpers: **`number_to_emoji(value, keycap_ten?)`** (*e.g.* `number_to_emoji(2026)` → `"2️⃣0️⃣2️⃣6️⃣"`), **`emoji_to_number(text)`**, **`time_to_emoji(value, minute?)`**, **`letter_to_emoji(text, style?)`**, **`symbol_to_emoji(text)`**.

---

## 6. Running a script — embed StarBox in a Go program

A host program is a few lines of Go: build a box, pick modules, run a `.star`. This is the path for "start from StarBox". The script you write is identical no matter which host runs it.

```go
package main

import (
	"fmt"
	"github.com/1set/starbox"
)

func main() {
	box := starbox.New("demo")
	box.SetModuleSet(starbox.SafeModuleSet)  // the 15 Safe modules (no net/fs)
	box.AddNamedModules("math", "random")     // make these load()-able
	box.AddKeyValue("factor", 7)              // inject a global (Go→Starlark)

	out, err := box.Run(`
load("math", "math")
result = math.floor(2.9) * factor          # uses the injected global
`)
	if err != nil {
		fmt.Println("error:", starbox.ClassifyRunError(err)) // typed: syntax/compile/eval/…
		return
	}
	fmt.Println("result =", out["result"])     // read a script global back
}
```

Host API essentials:
- **Construct:** `starbox.New(name)` (trusted) or `starbox.NewWithPolicy(name, Policy{...})` (untrusted — a default-deny *load gate* the script can't read or widen).
- **Configure** (all setters must precede the first run): `SetModuleSet(SafeModuleSet|NetworkModuleSet|FullModuleSet|EmptyModuleSet)`, `AddNamedModules(...)`, `AddModuleLoader(name, loader)` (**this is how a domain module from §5 gets exposed**), `AddModuleScript(name, src)` (inline `.star`), `AddKeyValue/AddKeyValues` (globals), `SetMaxExecutionSteps(n)`, `SetMaxOutputEntries(n)`, `SetPrintFunc`, `EnableConsoleCapture()`. Recursion/reassign live on `GetMachine()` (`EnableRecursionSupport()` to allow recursion; global-reassign is on by default — §2.5).
- **Run:** `Run(script)` / `RunFile(file)` / `REPL()`, or the fluent `CreateRunConfig().Script(...).Timeout(...).KeyValue(...).Execute()`. Results are the script's top-level globals (`out["x"]`); or register `AddResultBuiltin("output")` and read `GetResult()`.
- **Inspect without running:** `Check(script)` → `[]Diagnostic` (syntax/resolve errors under the same dialect), `DescribeSurface()` → what's exposed.
- **Errors:** `ClassifyRunError(err)` → `*RunError{Kind}` with kinds `Syntax Compile ModuleWithheld MaxSteps OutputLimit Eval`.

> StarBox gates **which modules load**, not **what a loaded module does** internally. The domain modules (`sqlite`, `web`, …) are not part of StarBox — the host registers them via `AddModuleLoader`. And some modules carry their own internal gate on top of that — most notably `cmd`, which stays execution-disabled until the host builds it with an allowlist (§5).

---

## 7. Capabilities & module sets (two separate things)

There are two distinct concepts; conflating them leads to wrong safety assumptions.

### 7.1 starlet capability classes — what a module *does*

Every starlet builtin is classified by its real-world effect (from `config.go`):

| Capability | Modules | Effect |
|---|---|---|
| **pure** | `atom base64 csv hashlib json math random re regex serial stats string struct time` | compute only — no host effects |
| **log** | `log` (and `go_idiomatic`'s `eprint`/`pprint`) | writes the host's stderr / log sink |
| **process** | `runtime` (and `go_idiomatic`'s `sleep`/`exit`, `path`'s `chdir`/`getcwd`) | host identity, env, run control, process CWD |
| **filesystem** | `file`, `path` | reads/writes the real disk |
| **network** | `http`, `net` | opens sockets |

The domain modules (§5) carry their own capability (noted per entry): `markdown/qrcode/liquid/toml/yaml/totp/cache/emoji` are pure; `gum` is process; `llm`/`email`/`web`/`sqlite` are **network + filesystem** (each crosses the net↔fs line); `cmd` is process **and** ships disabled until host-enabled (and restricted constructors require explicit host `Policy.EnvKeys` for script env overrides). In `starcli v0.1.4`, `gum`/`runtime`/`cmd` execution require `--allow-cmd` or `--dangerously-allow-all`, and SQLite custom UDFs require `--dangerously-allow-all`.

### 7.2 StarBox module sets — what a script may *load*

A host picks a **module set** (the load gate). These cover the **21 starlet builtins only**:

| Set | Members | Use |
|---|---|---|
| `EmptyModuleSet` | (none) | hand-pick every module via `AddNamedModules` |
| `SafeModuleSet` | `atom base64 csv go_idiomatic hashlib json math random re regex serial stats string struct time` (15) | untrusted scripts — no network, no filesystem |
| `NetworkModuleSet` | Safe **+** `http log net` (18) | scripts that may reach the network |
| `FullModuleSet` | all 21 (adds `file path runtime`) | trusted scripts |

Beyond the set, a host can `AddNamedModules(...)` to add specific builtins and `AddModuleLoader(...)` to register **domain modules** (§5) — those are never in a set and must be added by name. `NewWithPolicy(...)` adds a default-deny **load gate** on top (the script cannot read or widen it). Remember the layering: the module set / policy decides *whether `load()` succeeds*; the module's own capability (and any internal gate like `cmd`'s) decides *what happens when you call it*.

**Guidance for script authors:** prefer pure / Safe modules; reach for network/filesystem/process modules only when needed, and **document which modules your script requires** so a host can provision them. A `Check()` under the host's intended set tells you up front whether your `load()`s will resolve.

---

## 8. Worked example

A self-contained script that counts words in some text, caches a summary, and renders a table — written to run under a host that exposes the Safe set plus the `cache` and `gum` domain modules. The text comes in as a host-injected global (`source`), so the script needs no filesystem.

```python
# tally.star — count words, cache the result, render a table.
# The host injects `source` (a string) via AddKeyValue and registers
# the cache + gum module loaders via AddModuleLoader.
load("regex", "findall")
load("json", "json")
load("cache", "new_cache")
load("gum", "table")

counts = {}
for line in source.split("\n"):            # `source` is a host-injected global
    for w in findall(r"[a-zA-Z']+", line.lower()):
        counts[w] = counts.get(w, 0) + 1

c = new_cache()
c.set("counts", counts, ttl=300)

top = sorted(counts.items(), key=lambda kv: kv[1])[-5:]   # no recursion needed
rows = [[w, str(n)] for w, n in reversed(top)]
print(table(["word", "count"], rows))      # headless gum render
output = json.dumps({"unique": len(counts)})  # a top-level global the host can read back
```

The Go host that runs it:

```go
box := starbox.New("tally")
box.SetModuleSet(starbox.SafeModuleSet)        // regex + json come from Safe
box.AddModuleLoader("cache", cache.LoadModule) // register the domain modules
box.AddModuleLoader("gum", gum.LoadModule)
box.AddKeyValue("source", text)                // inject the input
out, err := box.Run(scriptSrc)
// out["output"] holds the JSON summary string
```

Every `.star` line above is dialect-correct for the StarBox default (top-level `for`, no recursion). Swap the host and the same source runs unchanged.

---

## 9. Cheat sheet — the rules that catch you

1. **`load("mod", "name")`, never `import`.** `import` does not exist.
2. **No `try`/`except`.** Use `fail("msg")` to abort; use a library's `try_*` twin (e.g. `json.try_decode`) to get `(value, error)` instead of aborting.
3. **No classes/`self`.** Use `dict`, `struct(...)`, functions, closures.
4. **No recursion.** Use `for`/`while`/comprehensions. (Top-level `if`/`for`/`while`, `while`, and global reassignment are enabled by the StarBox host; recursion is off in every runtime.)
5. **No f-strings, no `**`, no `is`/`is not`.** Use `"%s" % x` / `"{}".format(x)`, `math.pow`, and `==`/`!=` (write `x != None`, never `x is not None`).
6. **Loaded/returned values are frozen** — copy before exporting if you need to mutate.
7. **`int` is bignum**, `/` is float division, `//` is floored. (And `math.ceil`/`floor` return `int`, but `math.round` returns `float`.)
8. **`set` exists** (build with `set([...])`) but has no literal; **no set comprehension**.
9. **Strings are byte strings** — use `.elems()`/`.codepoints()` or the `string` module for char-level work.
10. **Determinism is guaranteed** — dicts keep insertion order; host maps come sorted; no nondeterministic iteration. (`random` and `time.now` are the deliberate exceptions.)
11. **The host decides what you can load** — Safe modules are always available; network/filesystem/process modules and every domain module (§5) must be provisioned by the host. Document what your script needs.
12. **Prefer `regex` over `re`; use `gum.*` for terminal UI, `markdown` for HTML, `http` for outbound and `web` for inbound.** `cmd` ships disabled — don't assume `run(...)` executes.

---

*Sources: all names/signatures calibrated against published release tags — `go.starlark.net@ffb3f39` (spec), `1set/starlight@v0.2.3`, `1set/starlet@v0.2.5` (`lib/` + `config.go`), `starpkg/base@v0.1.4`, the 14 published `starpkg/*` release tags (`cmd@v0.1.2`, `gum@v0.2.1`, `sqlite@v0.2.2`, and `cache/email/emoji/liquid/llm/markdown/qrcode/toml/totp/web/yaml@v0.1.1`), `1set/starbox@v0.2.1`, and `1set/starcli@v0.1.4`. Updated 2026-12-26. This document feeds `llms-full.txt` for the Starkits ecosystem (Module E, AI-readable layer); per-module `README.md` / `docs/API.md` are the authoritative full references.*
