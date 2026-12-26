#!/usr/bin/env python3
"""Generate Starkits machine-readable ecosystem data (Module E: STAR-34/35/36/38/39).

Reads authoritative release-tag files from GitHub (cached under _website/scripts/.cache/)
and emits:
  - _website/demo/public/catalog.json      (STAR-34 / E1)
  - _website/demo/public/ecosystem.json    (STAR-35 / E2)
  - _website/demo/public/llms.txt          (STAR-36 / E3 index)
  - _website/demo/public/llms-full.txt     (STAR-36 + STAR-39 full offline reference)
  - _website/demo/public/skills/index.json (STAR-38 skill index seed)

Also runs the DOC-01 open-source boundary scan across all generated files and
reference sources, exiting non-zero if any forbidden internal term appears.
"""

from __future__ import annotations

import base64
import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_DIR = ROOT / "public"
CACHE_DIR = ROOT / "scripts" / ".cache"
REF_PATH = ROOT / "docs" / "starkits-scripting-reference.md"

INTERPRETER_PIN = "v0.0.0-20260324133313-ffb3f39dd27a"
GENERATED_DATE = "2026-12-26"

# Authoritative published release inventory (verified 2026-11-18..20 & 2026-12-26)
CORE_REPOS = [
    {
        "id": "starlark-go",
        "name": "go.starlark.net",
        "layer": "L0",
        "repo": "google/starlark-go",
        "import_path": "go.starlark.net",
        "version": INTERPRETER_PIN,
        "status": "pinned-upstream",
        "role": "Upstream Starlark-in-Go interpreter (pinned, never forked)",
        "highlights": [
            "Pinned across every Star* repository for reproducible dialect and bytecode compatibility",
            "Explicit FileOptions per run (never process-global dialect mutation)",
        ],
    },
    {
        "id": "starlight",
        "name": "starlight",
        "layer": "L1",
        "repo": "1set/starlight",
        "import_path": "github.com/1set/starlight",
        "version": "v0.2.3",
        "status": "published",
        "role": "Bidirectional Go <-> Starlark value bridge (foundation)",
        "highlights": [
            "No host panics from script input; checked numeric narrowing",
            "Deterministic sorted Go map iteration and value-comparable keys (including *big.Int)",
            "Bounded type caches and cycle-safe string/value conversion",
        ],
    },
    {
        "id": "starlet",
        "name": "starlet",
        "layer": "L2",
        "repo": "1set/starlet",
        "import_path": "github.com/1set/starlet",
        "version": "v0.2.5",
        "status": "published",
        "role": "Machine runner + 21 stdlib-style builtin modules + dataconv",
        "highlights": [
            "21 builtin modules classified by host capability (Pure/Log/Process/FileSystem/Network)",
            "Read-only expression eval/try_eval in go_idiomatic, strict JSON/Schema, RE2 regex, lossless serial",
            "Per-run step & print byte budgets and fail-fast concurrent SharedDict output",
        ],
    },
    {
        "id": "base",
        "name": "starpkg/base",
        "layer": "L3",
        "repo": "starpkg/base",
        "import_path": "github.com/starpkg/base",
        "version": "v0.1.4",
        "status": "published",
        "role": "Shared plumbing for starpkg domain modules (config, host-only/secret options, Starlark test harness)",
        "highlights": [
            "Unified ConfigOption system with SetSecret (write-only) and SetHostOnly (immutable by scripts)",
            "Arbitrary-precision big.Int conversion and path/retry/context helpers",
        ],
    },
    {
        "id": "starbox",
        "name": "starbox",
        "layer": "L4",
        "repo": "1set/starbox",
        "import_path": "github.com/1set/starbox",
        "version": "v0.2.1",
        "status": "published",
        "role": "Host embedding runtime: module-set policies, execution budgets, typed errors, static Check",
        "highlights": [
            "Four capability tiers (Empty / Safe / Network / Full) + default-deny Policy",
            "Per-run step & output-entry caps preserved across Reset; typed ClassifyRunError",
            "Opt-in single-request worker isolation prototype in progress (PR #39 / STAR-101)",
        ],
    },
    {
        "id": "starcli",
        "name": "starcli",
        "layer": "L5",
        "repo": "1set/starcli",
        "import_path": "github.com/1set/starcli",
        "version": "v0.1.4",
        "status": "published",
        "role": "Turnkey CLI, REPL, web runner, Homebrew distribution, and reusable Go kit API",
        "highlights": [
            "Wires Starbox + 21 starlet builtins + 14 published starpkg domain modules",
            "Six native platform archives (Linux/macOS/Windows x amd64/arm64) + Homebrew tap (1set/tap/starcli)",
            "Capability-gated CLI tiers (--caps safe|network|full|open, --allow-cmd, --dangerously-allow-all)",
        ],
    },
]

# 21 starlet builtin modules: load_name -> (lib_dir_or_none, summary_fallback, capabilities)
STARLET_BUILTINS = [
    ("atom", "lib/atom", ["pure"], "Atomic counters and values for single-host coordination."),
    ("base64", "lib/base64", ["pure"], "Standard, URL-safe, and raw Base64 encoding/decoding."),
    ("csv", "lib/csv", ["pure"], "CSV reading and writing with configurable delimiters."),
    ("file", "lib/file", ["filesystem"], "Read/write files, list directories, and inspect filesystem metadata."),
    ("go_idiomatic", "lib/goidiomatic", ["log", "process"], "Go-flavored flat helpers: eval/try_eval, struct, shared_dict, length, distinct, hex, eprint/pprint, sleep/exit."),
    ("hashlib", "lib/hashlib", ["pure"], "MD5, SHA-1, SHA-256, SHA-512, and HMAC cryptographic digests."),
    ("http", "lib/http", ["network"], "Outbound HTTP client (get/post/put/delete/patch/head/call) with RequestGuard."),
    ("json", "lib/json", ["pure"], "JSON encode/decode, JSONPath queries, LLM output repair, and JSON Schema validation (with try_* twins)."),
    ("log", "lib/log", ["log"], "Structured logging routed to the host's configured logger sink."),
    ("math", None, ["pure"], "Upstream Starlark math functions and constants (pi, e, ceil, floor, round, pow, trig, log)."),
    ("net", "lib/net", ["network"], "Network lookup and connectivity helpers (DNS lookup, HTTP/TCP probes)."),
    ("path", "lib/path", ["filesystem", "process"], "OS path manipulation (join, base, dir, ext, clean, glob) and cwd helpers."),
    ("random", "lib/random", ["pure"], "Pseudo-random numbers, choices, shuffling, and deterministic seeding."),
    ("re", "lib/re", ["pure"], "Legacy regular expression module (frozen for compatibility; prefer regex)."),
    ("regex", "lib/regex", ["pure"], "Python-aligned regular expressions on Go RE2 (Match objects, named groups, linear-time ReDoS-safe, try_* twins)."),
    ("runtime", "lib/runtime", ["process"], "Host OS/arch metadata and process environment access (requires explicit grant in StarCLI)."),
    ("serial", "lib/serial", ["pure"], "Lossless deterministic Starlark serialization (JSON + type tags for bytes/set/tuple/bigint/time)."),
    ("stats", "lib/stats", ["pure"], "Descriptive statistics (mean, median, percentile, variance, stdev, correlation)."),
    ("string", "lib/string", ["pure"], "Extended string helpers (trim, case conversions, truncate, slug/word utilities)."),
    ("struct", None, ["pure"], "Upstream immutable comparable records (struct(...) and make_struct)."),
    ("time", None, ["pure"], "Upstream Starlark time, duration parsing, formatting, and timezone helpers."),
]

STARPKG_DOMAINS = [
    ("cache", "v0.1.1", ["pure"], "published", "In-process TTL key/value cache with size limits."),
    ("cmd", "v0.1.2", ["process"], "published", "Argv-only host command execution (disabled by default; host allowlist + Policy.EnvKeys)."),
    ("email", "v0.1.1", ["network", "filesystem"], "published", "Send transactional email via Resend with host-capped local attachments."),
    ("emoji", "v0.1.1", ["pure"], "published", "Emoji and Unicode symbol conversion with input/length guards."),
    ("gum", "v0.2.1", ["process"], "published", "Interactive and headless terminal UI components (Charm v2) with depth/area/editor host controls."),
    ("liquid", "v0.1.1", ["pure"], "published", "Shopify Liquid template rendering with render deadlines and isolated per-call bindings."),
    ("llm", "v0.1.1", ["network", "filesystem"], "published", "OpenAI-compatible chat completions and image generation with HostPolicy credential binding."),
    ("markdown", "v0.1.1", ["pure"], "published", "Goldmark Markdown-to-HTML conversion with input and deadline caps."),
    ("qrcode", "v0.1.1", ["pure"], "published", "Deterministic QR code generation (ASCII, SVG, BMP) with host output size caps."),
    ("sqlite", "v0.2.2", ["filesystem", "network"], "published", "Local SQLite and remote libSQL/Turso client with connection pooling, cancellation, and HostPolicy UDF gating."),
    ("toml", "v0.1.1", ["pure"], "published", "TOML decode/encode with input, depth, and node limits."),
    ("totp", "v0.1.1", ["pure"], "published", "RFC 6238 TOTP code generation and verification with host max_skew limits."),
    ("web", "v0.1.1", ["network", "filesystem"], "published", "Inbound Flask-style HTTP server with host-root static file binding, request caps, and auth/middleware."),
    ("yaml", "v0.1.1", ["pure"], "published", "YAML decode/encode preserving exact arbitrary-precision integers, timestamps, and alias/merge caps."),
    ("s3", "untagged", ["network", "filesystem"], "beta", "S3-compatible object storage (Beta, untagged, currently deferred from main release batch)."),
]

STARPKG_ARCHIVED = [
    ("mq", "archived", "Archived message queue prototype (superseded by planned MQLite evaluation STAR-114)."),
    ("excel", "archived", "Archived placeholder repository."),
    ("regex", "archived", "Archived; canonical regex module lives in 1set/starlet/lib/regex."),
]

FORBIDDEN_TERMS = [
    r"\bsolo\b",
    r"\bordo\b",
    r"\bsoloinc\b",
    r"\bcums\b",
    r"\bprism\b",
    r"\bjobman\b",
    r"\bauthman\b",
    r"\bmailman\b",
    r"\brunman\b",
    r"\bpenman\b",
    r"\btickman\b",
    r"\boutman\b",
]


def gh_fetch_file(repo: str, path: str, ref: str) -> str | None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    safe = f"{repo}__{ref}__{path}".replace("/", "__")
    cache_file = CACHE_DIR / safe
    if cache_file.exists():
        txt = cache_file.read_text(encoding="utf-8")
        return None if txt == "__404__" else txt
    endpoint = f"repos/{repo}/contents/{path}?ref={ref}"
    proc = subprocess.run(
        ["gh", "api", endpoint, "--jq", ".content"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        cache_file.write_text("__404__", encoding="utf-8")
        return None
    content = base64.b64decode(proc.stdout.strip()).decode("utf-8", errors="replace")
    cache_file.write_text(content, encoding="utf-8")
    return content


def parse_go_mod(mod_text: str | None) -> tuple[str, list[dict[str, str]]]:
    if not mod_text:
        return ("unknown", [])
    go_floor = "unknown"
    m = re.search(r"^go\s+([0-9]+\.[0-9]+(?:\.[0-9]+)?)", mod_text, re.M)
    if m:
        go_floor = m.group(1)
    deps: list[dict[str, str]] = []
    for line in mod_text.splitlines():
        s = line.strip()
        if "// indirect" in s or not s or s.startswith("//"):
            continue
        dm = re.match(r"^(?:require\s+)?(github\.com/(?:1set|starpkg)/[^\s]+|go\.starlark\.net)\s+([^\s]+)", s)
        if dm:
            deps.append({"module": dm.group(1), "version": dm.group(2)})
    return go_floor, deps


def extract_first_code_block(md: str | None) -> str:
    if not md:
        return ""
    for lang in ("python", "starlark", "py"):
        m = re.search(rf"```{lang}\s*\n(.*?)```", md, re.S)
        if m:
            snippet = m.group(1).strip()
            lines = snippet.splitlines()
            if len(lines) > 18:
                snippet = "\n".join(lines[:18]) + "\n# ..."
            return snippet
    return ""


def parse_starlet_functions(md: str | None) -> list[dict[str, str]]:
    if not md:
        return []
    fns: list[dict[str, str]] = []
    seen = set()
    # Parse markdown tables with `func(...)` in first column
    for line in md.splitlines():
        m = re.match(r"^\|\s*`([^`]+)`\s*\|\s*(.+?)\s*\|$", line.strip())
        if m:
            sig = m.group(1).strip()
            desc = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", m.group(2).strip())
            if "(" in sig and sig not in seen:
                seen.add(sig)
                fns.append({"signature": sig, "description": desc})
    # Fallback: headings like ### `fn(...)`
    if not fns:
        for m in re.finditer(r"^###\s+`([^`]+)`\s*\n+([^\n#]+)", md, re.M):
            sig = m.group(1).strip()
            desc = m.group(2).strip()
            if sig not in seen:
                seen.add(sig)
                fns.append({"signature": sig, "description": desc})
    return fns


def parse_starpkg_api(api_md: str | None, readme_md: str | None) -> tuple[list[dict[str, str]], list[str]]:
    fns: list[dict[str, str]] = []
    config_keys: list[str] = []
    seen = set()
    if api_md:
        # Match ### `func(...)` headings with first sentence
        for m in re.finditer(r"^###\s+`([^`]+)`\s*\n+([^\n#]+)", api_md, re.M):
            sig = m.group(1).strip()
            desc = re.sub(r"\s+", " ", m.group(2).strip())
            if sig.startswith(("get_", "set_")):
                key = re.sub(r"^(?:get|set)_([a-zA-Z0-9_]+).*", r"\1", sig)
                if key not in config_keys:
                    config_keys.append(key)
                continue
            if sig not in seen:
                seen.add(sig)
                fns.append({"signature": sig, "description": desc})
        # Also match H2 `fn` sections (e.g., starpkg/email `## \`send\``)
        if not fns:
            for m in re.finditer(r"^##\s+`([a-zA-Z0-9_]+)`\s*\n+([^\n#`]+)", api_md, re.M):
                name = m.group(1).strip()
                desc = re.sub(r"\s+", " ", m.group(2).strip())
                sig_m = re.search(rf"{re.escape(name)}\([^)]*\)", api_md[m.start():m.start() + 600], re.S)
                sig = re.sub(r"\s+", " ", sig_m.group(0)) if sig_m else f"{name}(...)"
                if sig not in seen:
                    seen.add(sig)
                    fns.append({"signature": sig, "description": desc})
        # Also detect config keys listed in markdown tables under Configuration
        cfg_sec = re.split(r"^##\s+Configuration", api_md, maxsplit=1, flags=re.M)
        if len(cfg_sec) == 2:
            for cm in re.finditer(r"^\|\s*`([a-z][a-z0-9_]+)`\s*\|", cfg_sec[1], re.M):
                k = cm.group(1)
                if k not in config_keys:
                    config_keys.append(k)
    if not fns and readme_md:
        fns = parse_starlet_functions(readme_md)
    return fns, config_keys


UPSTREAM_BUILTIN_FUNCTIONS = {
    "math": [
        {"signature": "math.ceil(x) -> int", "description": "Smallest integer >= x."},
        {"signature": "math.floor(x) -> int", "description": "Largest integer <= x."},
        {"signature": "math.round(x) -> float", "description": "Nearest integer (half away from zero), returned as float."},
        {"signature": "math.fabs(x) -> float", "description": "Absolute value of x as float."},
        {"signature": "math.pow(x, y) -> float", "description": "x raised to power y."},
        {"signature": "math.sqrt(x) -> float", "description": "Square root of x."},
        {"signature": "math.exp(x) -> float", "description": "e**x."},
        {"signature": "math.log(x, base=e) -> float", "description": "Logarithm of x to given base (default natural log)."},
        {"signature": "math.mod(x, y) -> float", "description": "Floating-point remainder of x/y."},
        {"signature": "math.remainder(x, y) -> float", "description": "IEEE 754 floating-point remainder."},
        {"signature": "math.copysign(x, y) -> float", "description": "Value with magnitude of x and sign of y."},
        {"signature": "math.sin/cos/tan/asin/acos/atan/atan2(...)", "description": "Trigonometric functions (radians) plus degrees/radians/hypot."},
    ],
    "struct": [
        {"signature": "struct(**kwargs) -> struct", "description": "Construct an immutable, comparable anonymous struct record."},
    ],
    "time": [
        {"signature": "time.now() -> Time", "description": "Current time (host-injectable via thread clock for determinism)."},
        {"signature": "time.parse_time(x, format=..., location=...) -> Time", "description": "Parse a timestamp string into a Time value."},
        {"signature": "time.parse_duration(d) -> Duration", "description": "Parse a Go-style duration string (e.g. '1h30m')."},
        {"signature": "time.from_timestamp(sec, nsec=0) -> Time", "description": "Build a Time value from Unix epoch seconds/nanoseconds."},
        {"signature": "time.time(year=..., month=..., day=..., ...) -> Time", "description": "Construct a Time from calendar components."},
        {"signature": "time.is_valid_timezone(loc) -> bool", "description": "Check whether an IANA timezone name is valid."},
    ],
}


def build_all() -> None:
    PUBLIC_DIR.mkdir(parents=True, exist_ok=True)
    (PUBLIC_DIR / "skills").mkdir(parents=True, exist_ok=True)

    # 1. Fetch go.mod for core repos & starpkg repos to derive exact Go floors and DAG edges
    nodes = []
    edges = []
    import_to_id = {}

    for c in CORE_REPOS:
        node = dict(c)
        if c["layer"] != "L0":
            mod_txt = gh_fetch_file(c["repo"], "go.mod", c["version"])
            go_floor, deps = parse_go_mod(mod_txt)
            node["go_floor"] = go_floor
            node["direct_ecosystem_deps"] = deps
        else:
            node["go_floor"] = "1.19"
            node["direct_ecosystem_deps"] = []
        node["url"] = f"https://github.com/{c['repo']}"
        if c["status"] == "published":
            node["release_url"] = f"https://github.com/{c['repo']}/releases/tag/{c['version']}"
        nodes.append(node)
        import_to_id[c["import_path"]] = c["id"]

    # 2. Build module catalog entries
    catalog_modules = []

    # 2a. 21 starlet builtins
    starlet_node = next(n for n in nodes if n["id"] == "starlet")
    for mod_name, lib_dir, caps, fallback_summary in STARLET_BUILTINS:
        readme = gh_fetch_file("1set/starlet", f"{lib_dir}/README.md", "v0.2.5") if lib_dir else None
        fns = parse_starlet_functions(readme) if lib_dir else UPSTREAM_BUILTIN_FUNCTIONS.get(mod_name, [])
        example = extract_first_code_block(readme)
        if not example:
            if mod_name == "math":
                example = 'load("math", "math")\nprint(math.floor(3.7), math.sqrt(9))'
            elif mod_name == "struct":
                example = 'load("go_idiomatic", "struct")\np = struct(name="Ada", lang="Starlark")\nprint(p.name)'
            elif mod_name == "time":
                example = 'load("time", "time")\nd = time.parse_duration("1h30m")\nprint(d.minutes)'
        # Compute StarBox module set membership
        in_sets = ["Full"]
        if "filesystem" not in caps:
            in_sets.insert(0, "Network")
            if "network" not in caps and mod_name != "log":
                in_sets.insert(0, "Safe")
        if mod_name == "runtime":
            in_sets = ["Full"]
        docs_url = (
            f"https://github.com/1set/starlet/blob/v0.2.5/{lib_dir}/README.md"
            if lib_dir
            else "https://github.com/1set/starlet/blob/v0.2.5/README.md"
        )
        catalog_modules.append(
            {
                "id": f"starlet/{mod_name}",
                "name": mod_name,
                "load_name": mod_name,
                "kind": "builtin",
                "layer": "L2",
                "repo": "1set/starlet",
                "import_path": "github.com/1set/starlet",
                "version": "v0.2.5",
                "go_floor": starlet_node["go_floor"],
                "status": "legacy" if mod_name == "re" else "published",
                "capabilities": caps,
                "starbox_sets": in_sets,
                "summary": fallback_summary,
                "functions": fns,
                "config_keys": [],
                "example": example,
                "docs_url": docs_url,
            }
        )

    # 2b. starpkg domain modules (14 published + 1 beta untagged)
    for mod_name, ver, caps, status, summary in STARPKG_DOMAINS:
        repo = f"starpkg/{mod_name}"
        ref = ver if status == "published" else "master"
        mod_txt = gh_fetch_file(repo, "go.mod", ref)
        go_floor, deps = parse_go_mod(mod_txt)
        readme = gh_fetch_file(repo, "README.md", ref)
        api_md = gh_fetch_file(repo, "docs/API.md", ref)
        fns, cfg_keys = parse_starpkg_api(api_md, readme)
        example = extract_first_code_block(api_md) or extract_first_code_block(readme)

        import_path = f"github.com/{repo}"
        node_id = f"starpkg-{mod_name}"
        import_to_id[import_path] = node_id
        nodes.append(
            {
                "id": node_id,
                "name": mod_name,
                "layer": "L3",
                "repo": repo,
                "import_path": import_path,
                "version": ver,
                "go_floor": go_floor,
                "status": status,
                "role": summary,
                "capabilities": caps,
                "direct_ecosystem_deps": deps,
                "url": f"https://github.com/{repo}",
                "release_url": f"https://github.com/{repo}/releases/tag/{ver}" if status == "published" else None,
            }
        )
        catalog_modules.append(
            {
                "id": f"starpkg/{mod_name}",
                "name": mod_name,
                "load_name": mod_name,
                "kind": "starpkg",
                "layer": "L3",
                "repo": repo,
                "import_path": import_path,
                "version": ver,
                "go_floor": go_floor,
                "status": status,
                "capabilities": caps,
                "starbox_sets": [],
                "summary": summary,
                "functions": fns,
                "config_keys": cfg_keys,
                "example": example,
                "docs_url": (
                    f"https://github.com/{repo}/blob/{ref}/docs/API.md"
                    if api_md
                    else f"https://github.com/{repo}/blob/{ref}/README.md"
                ),
            }
        )

    # Derive exact DAG edges from parsed go.mod files
    for n in nodes:
        for dep in n.get("direct_ecosystem_deps", []):
            tgt = import_to_id.get(dep["module"])
            if tgt and tgt != n["id"]:
                edges.append(
                    {
                        "from": n["id"],
                        "to": tgt,
                        "kind": "go.mod",
                        "version": dep["version"],
                    }
                )
    edges.append(
        {
            "from": "starbox",
            "to": "starpkg",
            "kind": "host-gating",
            "note": "Starbox registers and gates starpkg side-effect modules on the host side",
        }
    )

    catalog = {
        "schema_version": "1.0.0",
        "generated_date": GENERATED_DATE,
        "interpreter_pin": INTERPRETER_PIN,
        "ecosystem_versions": {c["id"]: c["version"] for c in CORE_REPOS},
        "counts": {
            "total_modules": len(catalog_modules),
            "starlet_builtins": sum(1 for m in catalog_modules if m["kind"] == "builtin"),
            "starpkg_published": sum(1 for m in catalog_modules if m["kind"] == "starpkg" and m["status"] == "published"),
            "starpkg_beta": sum(1 for m in catalog_modules if m["kind"] == "starpkg" and m["status"] == "beta"),
            "total_functions_indexed": sum(len(m["functions"]) for m in catalog_modules),
        },
        "archived_repos": [
            {"repo": f"starpkg/{name}", "status": st, "note": note}
            for name, st, note in STARPKG_ARCHIVED
        ],
        "modules": catalog_modules,
    }

    ecosystem = {
        "schema_version": "1.0.0",
        "generated_date": GENERATED_DATE,
        "interpreter_pin": INTERPRETER_PIN,
        "production_sdk": "1.27.4",
        "layers": [
            {"id": "L0", "title": "Interpreter", "description": "Pinned upstream go.starlark.net (never forked)"},
            {"id": "L1", "title": "Value Bridge", "description": "Go <-> Starlark conversion (1set/starlight)"},
            {"id": "L2", "title": "Runtime & Stdlib", "description": "Machine runner + 21 builtins (1set/starlet)"},
            {"id": "L3", "title": "Domain Modules", "description": "Independent third-party-backed modules (starpkg/*)"},
            {"id": "L4", "title": "Host Sandbox", "description": "Capability gating, budgets, typed errors (1set/starbox)"},
            {"id": "L5", "title": "CLI & Kit", "description": "Turnkey CLI, Homebrew, and embeddable kit (1set/starcli)"},
        ],
        "nodes": nodes,
        "edges": edges,
        "archived": [
            {"repo": f"starpkg/{name}", "status": st, "note": note}
            for name, st, note in STARPKG_ARCHIVED
        ],
    }

    # 3. Emit catalog.json and ecosystem.json
    (PUBLIC_DIR / "catalog.json").write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (PUBLIC_DIR / "ecosystem.json").write_text(
        json.dumps(ecosystem, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # 4. Emit llms.txt (standard concise index)
    llms_lines = [
        "# Starkits",
        "",
        "> Embed Starlark (Python-like scripting) in Go — layered, capability-gated, deterministic, and honest by construction.",
        "",
        f"Release snapshot: {GENERATED_DATE} | Interpreter pin: `go.starlark.net@{INTERPRETER_PIN}`",
        "",
        "## Core Stack",
        "",
        "- [starlight v0.2.3](https://github.com/1set/starlight): L1 Go <-> Starlark value conversion (Go 1.19+)",
        "- [starlet v0.2.5](https://github.com/1set/starlet): L2 Machine runner + 21 stdlib-style builtin modules (Go 1.19+)",
        "- [starpkg/base v0.1.4](https://github.com/starpkg/base): L3 shared module/config/testing foundation (Go 1.19+)",
        "- [starbox v0.2.1](https://github.com/1set/starbox): L4 host embedding runtime, capability policies, and execution budgets (Go 1.19+)",
        "- [starcli v0.1.4](https://github.com/1set/starcli): L5 turnkey CLI, REPL, kit API, and six-platform packages (Go 1.26.0+; `brew install 1set/tap/starcli`)",
        "",
        "## Machine-Readable Artifacts",
        "",
        "- [Full Offline Scripting Reference](/llms-full.txt): Complete Starlark dialect rules, StarBox host guide, and module APIs in one file",
        "- [Module Catalog JSON](/catalog.json): Structured inventory of all 21 starlet builtins + 14 published starpkg modules (capabilities, Go floors, signatures, examples)",
        "- [Ecosystem Dependency DAG JSON](/ecosystem.json): L0-L5 nodes, published versions, Go floors, and verified go.mod edges",
        "- [Skills Index JSON](/skills/index.json): Per-module metadata for generating Claude/Cursor/Agent SKILL.md bundles",
        "",
        "## Starlet Builtin Modules (21, L2 — `github.com/1set/starlet@v0.2.5`)",
        "",
    ]
    for m in catalog_modules:
        if m["kind"] == "builtin":
            caps = ", ".join(m["capabilities"])
            tag = " [legacy]" if m["status"] == "legacy" else ""
            llms_lines.append(f"- [`{m['name']}`]({m['docs_url']}) ({caps}){tag}: {m['summary']}")

    llms_lines += [
        "",
        "## Published StarPKG Domain Modules (14, L3)",
        "",
    ]
    for m in catalog_modules:
        if m["kind"] == "starpkg" and m["status"] == "published":
            caps = ", ".join(m["capabilities"])
            llms_lines.append(
                f"- [`{m['name']}` {m['version']}]({m['docs_url']}) ({caps}, Go {m['go_floor']}+): {m['summary']}"
            )

    llms_lines += [
        "",
        "## Optional / Non-Default Status",
        "",
        "- `starpkg/s3`: Beta (untagged, deferred from current release batch)",
        "- `starpkg/mq`, `starpkg/excel`, `starpkg/regex`: Archived (`regex` lives in `starlet/lib/regex`)",
        "",
    ]
    (PUBLIC_DIR / "llms.txt").write_text("\n".join(llms_lines), encoding="utf-8")

    # 5. Emit llms-full.txt (calibrated authoritative reference + auto-generated exact module version/signature appendix)
    ref_text = REF_PATH.read_text(encoding="utf-8").strip()
    appendix = [
        "",
        "---",
        "",
        f"## 10. Auto-Generated Release & Function Index ({GENERATED_DATE})",
        "",
        "Generated directly from published release tags (`go.mod`, `lib/*/README.md`, and `docs/API.md`).",
        "",
        "### Published Module Versions & Go Floors",
        "",
        "| Layer | Module | Version | Go Floor | Capabilities | Status |",
        "|---|---|---|---|---|---|",
    ]
    for n in nodes:
        if n["layer"] in ("L0", "L1", "L2", "L4", "L5") or n["id"] == "base":
            appendix.append(
                f"| {n['layer']} | `{n['import_path']}` | `{n['version']}` | {n['go_floor']} | — | {n['status']} |"
            )
    for m in catalog_modules:
        if m["kind"] == "starpkg":
            appendix.append(
                f"| L3 | `{m['import_path']}` | `{m['version']}` | {m['go_floor']} | {', '.join(m['capabilities'])} | {m['status']} |"
            )

    appendix += ["", "### Indexed Signatures by Module", ""]
    for m in catalog_modules:
        if m["status"] not in ("published", "legacy"):
            continue
        if not m["functions"]:
            continue
        sigs = ", ".join(f"`{f['signature']}`" for f in m["functions"])
        appendix.append(f"- **`{m['name']}`** ({m['repo']}@{m['version']}, {', '.join(m['capabilities'])}): {sigs}")
    appendix.append("")

    (PUBLIC_DIR / "llms-full.txt").write_text(ref_text + "\n" + "\n".join(appendix), encoding="utf-8")

    # 6. Emit starter Skills index (STAR-38 seed)
    skills_index = {
        "schema_version": "1.0.0",
        "generated_date": GENERATED_DATE,
        "description": "Per-module skill metadata derived from catalog.json for selective SKILL.md export",
        "skills": [
            {
                "slug": f"starkits-{m['name'].replace('_', '-')}",
                "module": m["id"],
                "load_name": m["load_name"],
                "version": m["version"],
                "capabilities": m["capabilities"],
                "summary": m["summary"],
                "function_count": len(m["functions"]),
                "docs_url": m["docs_url"],
            }
            for m in catalog_modules
            if m["status"] == "published"
        ],
    }
    (PUBLIC_DIR / "skills" / "index.json").write_text(
        json.dumps(skills_index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # 7. Run DOC-01 open-source boundary scan
    scan_targets = [
        PUBLIC_DIR / "catalog.json",
        PUBLIC_DIR / "ecosystem.json",
        PUBLIC_DIR / "llms.txt",
        PUBLIC_DIR / "llms-full.txt",
        PUBLIC_DIR / "skills" / "index.json",
        REF_PATH,
    ]
    leaks = []
    for p in scan_targets:
        text = p.read_text(encoding="utf-8")
        for pat in FORBIDDEN_TERMS:
            for m in re.finditer(pat, text, re.I):
                line_no = text.count("\n", 0, m.start()) + 1
                leaks.append(f"{p.relative_to(ROOT)}:{line_no}: matched {pat!r} ({m.group(0)!r})")
    if leaks:
        print("DOC-01 BOUNDARY SCAN FAILED:", file=sys.stderr)
        for leak in leaks:
            print("  " + leak, file=sys.stderr)
        sys.exit(1)

    print("Generated Starkits Module E artifacts:")
    for p in scan_targets:
        print(f"  {p.relative_to(ROOT)} ({p.stat().st_size:,} bytes)")
    print("Catalog counts:", json.dumps(catalog["counts"], ensure_ascii=False))
    print("DOC-01 open-source boundary scan: PASS (0 leaks)")


if __name__ == "__main__":
    build_all()
