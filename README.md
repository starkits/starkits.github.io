# Starkits Portal (`starkits.github.io`)

The public portal and AI-readable documentation layer for the **Star\*** (`1set/star*` + `starpkg/*`) Starlark-in-Go ecosystem.

## Published Machine-Readable Endpoints

- [`/llms.txt`](https://starkits.github.io/llms.txt) — Concise ecosystem index (`llmstxt.org` format)
- [`/llms-full.txt`](https://starkits.github.io/llms-full.txt) — Complete offline Starlark scripting reference + release & function index
- [`/catalog.json`](https://starkits.github.io/catalog.json) — Machine-readable inventory of all 21 `starlet` builtins + 14 published `starpkg/*` modules (capabilities, Go floors, function signatures, examples)
- [`/ecosystem.json`](https://starkits.github.io/ecosystem.json) — Verified L0–L5 dependency DAG extracted from published `go.mod` files
- [`/skills/index.json`](https://starkits.github.io/skills/index.json) — Per-module Skill metadata feeding the selective `SKILL.md` exporter

## Local Development

```bash
# Regenerate catalog.json, ecosystem.json, llms.txt, llms-full.txt (requires gh CLI or GITHUB_TOKEN)
python3 scripts/build_starkits_data.py

# Build static site
npm ci
npm run build
```

## Automation

- `.github/workflows/deploy.yml`: runs the DOC-01 open-source boundary scan, builds Astro, and deploys to GitHub Pages on every push to `main`.
- `.github/workflows/sync-catalog.yml`: weekly/manual catalog & `llms.txt` refresh against published GitHub release tags, opening a reviewable PR when upstream docs or tags change.

## License

MIT — see [LICENSE](LICENSE).
