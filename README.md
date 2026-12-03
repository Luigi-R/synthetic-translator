# synthgen

[![PyPI](https://img.shields.io/pypi/v/schema-to-synth)](https://pypi.org/project/schema-to-synth/)
[![Python](https://img.shields.io/pypi/pyversions/schema-to-synth)](https://pypi.org/project/schema-to-synth/)
[![License: Elastic-2.0](https://img.shields.io/badge/license-Elastic--2.0-blue)](./LICENSE)
[![CI](https://github.com/Luigi-R/synthetic-translator/actions/workflows/ci.yml/badge.svg)](https://github.com/Luigi-R/synthetic-translator/actions/workflows/ci.yml)

Turn a schema into synthetic data. Point at a `.sql` file or an OpenAPI
spec, get back realistic rows with foreign keys that resolve, semantic
hints (emails stay `@example.com`, phones stay in the NANP fictional
range), and a signed manifest so the output can't be mistaken for real
production data later.

```
pip install schema-to-synth
```

Then:

```bash
# See it work immediately — no schema needed
synthgen demo

# Then point it at your own
synthgen generate --schema schema.sql --rows 100 --out out/
```

## Quickstart

```bash
# Generate 100 rows per table from a SQL DDL file.
synthgen generate --schema schema.sql --rows 100 --out out/

# Same, but JSON output.
synthgen generate --schema schema.sql --rows 100 --out out/ --format json

# From an OpenAPI spec.
synthgen generate --openapi petstore.yaml --rows 50 --out out/

# With per-column overrides (weights, bounds).
synthgen generate --schema schema.sql --overrides my.yaml --rows 100 --out out/
```

Reproducible with `--seed`, strict-by-default policy (no network calls
ever), and a `.synthgen_manifest.json` written to every output directory
carrying the SHA-256 of your schema and a `"SYNTHETIC"` classification
tag.

## What's included

- SQL DDL ingester (every major dialect via sqlglot)
- OpenAPI 3.x / Swagger 2.0 ingester
- Schema-only generation with foreign-key integrity
- Composite primary-key uniqueness
- Semantic hints — emails, phones, addresses rendered in reserved ranges
- CSV / JSON output
- Per-column overrides: weighted values, numeric/date bounds, null rate
- Per-table row counts via overrides
- Signed provenance manifest
- Reproducible with `--seed`
- Capped at 100 rows per table

## What's not in this edition

Features present in the code but reserved for a full edition in
development — invoking them exits cleanly with a "not included in this
edition" message:

- Preset library (`ecommerce`, `saas`, `fintech`)
- Joint groups (coherent `state × country` pairs)
- Reference-CSV joint groups
- Live-API probe modes (fingerprint / sample)
- Streaming output (10M+ rows without OOM)
- Parquet output
- Calibration (per-column KS/TV, cross-column joints, correlation)
- HMAC-signed audit logs
- Row counts above 100 per table

## Security posture

Claims here are written so you can disprove them. If one doesn't hold,
[open an issue](https://github.com/Luigi-R/synthetic-translator/issues).

**No reachable network path.** This edition contains exactly one piece
of network code — fetching an OpenAPI spec by URL in
`ingest/openapi.py`. It is unreachable: the CLI constructs every
generator with `Policy.strict()`, and the `--allow-api-calls` flag that
would relax it **does not exist in this edition**. Attempting a URL
fetch raises `PermissionError`. Verify:

```bash
synthgen generate --openapi https://example.com/spec.yaml --out /tmp/x
# PermissionError: This edition cannot fetch a spec over the network...
```

We say "no reachable network path", not "air-gapped". A pip package on
a networked laptop is not an air gap and we won't claim it is.

**No telemetry.** No analytics, no phone-home, no usage reporting. The
package has four runtime dependencies (`sqlglot`, `faker`, `click`,
`pyyaml`) and adds no network behavior of its own.

**Manifests don't leak your machine.** `.synthgen_manifest.json`
records the Python version, OS platform string, a SHA-256 of your
source schema, row counts, and the policy snapshot. It does **not**
record your hostname by default — set `SYNTHGEN_MANIFEST_HOSTNAME=1`
if you specifically want host-level provenance.

**Synthetic output is labelled.** Every manifest carries
`"classification": "SYNTHETIC — not personal data"` so downstream
pipelines and reviewers can distinguish generated data from a
production extract.

**Generated values stay inside reserved ranges.** Emails use
`@example.com` (RFC 2606). Phones use the `555-01xx` block (NANP
fictional range). Neither can reach a real person.

### What the manifest does NOT give you

Being direct, because a security reviewer will work this out anyway:

- **It is not tamper-evident.** The manifest is a plain JSON file with
  no signature. Anyone with write access to the output directory can
  edit it. The SHA-256 it contains proves which *schema* was used, not
  that the manifest itself is untouched.
- **It is not an audit artifact.** It is useful supporting evidence for
  a data-classification control, but it is not signed by a key your
  organization holds, and it is not written to an append-only log.
- **It does not attest the data is non-identifying.** It attests that
  the generator never read a production source. Whether your *schema*
  plus our generation implies a re-identification risk in your context
  is a judgement only you can make.

Cryptographically signed, append-only audit logging exists in the
commercial edition. If audit-grade provenance is what you need, the
community edition is not sufficient on its own, and we'd rather tell
you that up front.

## Documentation

| Document | What's in it |
|---|---|
| [CHANGELOG.md](./CHANGELOG.md) | What changed in each release and why |
| [SECURITY.md](./SECURITY.md) | Disclosure policy, threat model, supply chain |
| [docs/DECISIONS.md](./docs/DECISIONS.md) | Why the project is shaped the way it is |
| [docs/VENDOR_SECURITY_QUESTIONNAIRE.md](./docs/VENDOR_SECURITY_QUESTIONNAIRE.md) | Pre-filled answers for procurement, gaps flagged |
| [docs/RELEASE_SETUP.md](./docs/RELEASE_SETUP.md) | One-time release automation setup |
| [PUBLISHING.md](./PUBLISHING.md) | Manual publish runbook (macOS) |
| [sbom/](./sbom/) | CycloneDX SBOM, regenerated each release |

## Contributing

Issues and pull requests welcome at
[Luigi-R/synthetic-translator](https://github.com/Luigi-R/synthetic-translator).

For anything security-related, please follow [SECURITY.md](./SECURITY.md)
rather than opening a public issue.

## License

Elastic License 2.0 — see [LICENSE](./LICENSE).

You can read, use, modify, and redistribute this software for your own
purposes. You cannot provide it as a hosted or managed service to third
parties, and you cannot remove or circumvent license-key functionality.
See the license text for the full terms.

## Project status

v0.1.1 — see [CHANGELOG.md](./CHANGELOG.md).
