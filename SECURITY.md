# Security Policy

## Reporting a vulnerability

**Do not open a public issue for a security problem.**

Report privately through GitHub's private vulnerability reporting:

👉 https://github.com/Luigi-R/synthetic-translator/security/advisories/new

If that is unavailable to you, open a public issue containing only the
words "security contact request" and no details, and we will arrange a
private channel.

### What to include

- Affected version (`synthgen --version`)
- Reproduction steps or a proof-of-concept
- Impact as you assess it
- Whether you intend to disclose publicly, and on what timeline

### What to expect

| Stage | Target |
|---|---|
| Acknowledgement of your report | 3 business days |
| Initial assessment + severity | 10 business days |
| Fix or documented mitigation | 30 days for High/Critical; best-effort otherwise |
| Public advisory | After a fix ships, or 90 days, whichever is first |

This project is maintained by one person. Those targets are honest
intentions, not a contractual SLA. If a deadline slips you will hear
why rather than hearing nothing.

Credit is given in the advisory unless you ask otherwise.

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x | ✅ |
| < 0.1 | ❌ |

Only the latest minor release receives fixes. There are no long-term
support branches.

## Scope

**In scope**

- Code execution triggered by parsing an untrusted schema or OpenAPI spec
- Any outbound network request made without explicit opt-in
- Secrets, credentials, or host information leaking into output files
  or manifests
- A policy gate that can be bypassed without the user opting in
- Dependency vulnerabilities reachable from our code paths

**Out of scope**

- Vulnerabilities in `sqlglot`, `faker`, `click`, or `pyyaml` that we do
  not reach — report those upstream (tell us anyway and we will track
  and pin)
- The absence of a feature (e.g. "the manifest is not cryptographically
  signed"). That is a documented limitation, not a vulnerability — see
  the Security posture section of the README
- Social-engineering, physical access, or compromised-developer-machine
  scenarios
- Typosquatting of similar PyPI names that we do not control

## Threat model

**What this software does.** Reads a schema you supply, generates
synthetic rows locally, writes files to a directory you choose.

**Trust boundaries.**

1. **Your schema file is untrusted input.** It is parsed by `sqlglot`
   (SQL) or `pyyaml`'s safe loader (OpenAPI). A malicious schema should
   only ever cause a parse error, never code execution. The SQL parser
   is fuzz-tested against random and mutated input; see
   `tests/test_sql_fuzz.py` in the development repo.
2. **Output is written where you point it.** We create the directory
   and write files; we do not read other files in it or alter anything
   outside it.
3. **No network.** See the Security posture section of the README for
   the exact claim and how to verify it.

**What we do not defend against.** An attacker who can already write to
your output directory can modify the generated data or the manifest.
Nothing in this edition is tamper-evident.

## Supply chain

- **Dependencies:** four runtime packages, all widely used. Faker is
  upper-bounded (`>=24.0,<27.0`) because its seeded output changes
  across majors, which would break reproducibility.
- **Build:** standard `python -m build`; wheel and sdist published to
  PyPI with `twine`.
- **Verification:** compare the PyPI artifact against a build from the
  tagged source. Signed releases (Sigstore) are on the roadmap, not yet
  in place — if you need them before adopting, say so in an issue and
  it will move up the list.

## Hardening tips for cautious environments

```bash
# Install into an isolated venv rather than system Python
python3 -m venv .venv && . .venv/bin/activate
pip install schema-to-synth

# Pin the exact version in CI
pip install schema-to-synth==0.1.1

# Mirror internally rather than pulling from PyPI at build time
pip download schema-to-synth==0.1.1 -d ./vendor
```

Running under a network-blocking sandbox (`unshare -n`, a seccomp
profile, or a no-egress container) is supported and is the right way to
*enforce* what the policy gate merely *defaults to*. We encourage it.
