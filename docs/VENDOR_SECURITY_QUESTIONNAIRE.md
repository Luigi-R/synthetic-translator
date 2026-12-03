# Vendor Security Questionnaire — pre-filled

**Product:** schema-to-synth (Community Edition)
**Version:** 0.1.x
**Vendor:** Luigi R. (sole proprietor — see "Company & governance")
**Last updated:** 2026-11-30
**Repo:** https://github.com/Luigi-R/synthetic-translator

---

## How to use this document

This answers the questions that appear on SIG Lite, CAIQ, and most
in-house vendor forms. Answers are written to be **copy-pasteable into
your own form** and to be **honest where the answer is unfavourable** —
flagged with ⚠️ so you can find the gaps fast rather than discovering
them in week three of a review.

If a question you need isn't here, open an issue and it will be added.

---

## 1. Product & data handling

**1.1 What does the product do?**
Generates synthetic (fabricated) tabular data from a database schema or
OpenAPI specification that the user supplies. Runs entirely as a local
CLI.

**1.2 Does the product process, store, or transmit customer data?**
No. It reads a **schema** (structure: table names, column names, types,
constraints) — not data rows. It writes generated files to a local
directory the user specifies.

**1.3 Does it process personal data / PII?**
No. Input is schema metadata. Output is fabricated values. Emails use
the RFC 2606 reserved domain `@example.com`; phone numbers use the NANP
fictional `555-01xx` block. Neither can reach a real person.

**1.4 Where is data stored?**
Nowhere by the vendor. All output is written to the local path the user
passes to `--out`. No vendor-side storage exists.

**1.5 Is data encrypted at rest / in transit?**
Not applicable — the vendor neither stores nor transmits data. Output
file encryption is the user's responsibility (standard disk encryption
applies).

**1.6 Data retention / deletion policy?**
Not applicable. The vendor holds no customer data to retain or delete.

**1.7 Are there sub-processors?**
None. No third party receives any data.

**1.8 Data residency?**
Wherever the user runs the CLI. The vendor has no infrastructure.

---

## 2. Network & telemetry

**2.1 Does the software make outbound network connections?**
No reachable network path exists in this edition. One network code path
exists (fetching an OpenAPI spec by URL) and is hard-gated: all code
paths construct `Policy.strict()`, and the flag that would relax it is
not present in this edition. Attempting it raises `PermissionError`.

Verify:
```bash
synthgen generate --openapi https://example.com/spec.yaml --out /tmp/x
# PermissionError: This edition cannot fetch a spec over the network...
```

**2.2 Is there telemetry, analytics, or usage reporting?**
None. No analytics SDK, no phone-home, no crash reporting.

**2.3 Can the software be run in an air-gapped / no-egress environment?**
Yes, and we recommend it. `unshare -n`, a seccomp profile, or a
no-egress container all work and *enforce* what the policy merely
*defaults to*.

**2.4 What host information is collected?**
The run manifest records Python version and OS platform string.
Hostname is **excluded by default**; set `SYNTHGEN_MANIFEST_HOSTNAME=1`
only if you want host-level provenance.

---

## 3. Authentication, access, secrets

**3.1 Does the product require credentials?**
No. The Community Edition requires no API keys, accounts, or logins.

**3.2 How are secrets handled?**
No secrets are accepted or stored in this edition. (In the commercial
edition, credentials for live-API probing are read from environment
variables only, never written to disk, and are redacted from audit
logs.)

**3.3 Does it require elevated privileges?**
No. Runs as an unprivileged user. Installing into a virtualenv requires
no root.

**3.4 Access control model?**
Not applicable — a local CLI inherits the invoking user's filesystem
permissions.

---

## 4. Software development lifecycle

**4.1 Is there a documented SDLC?**
Changes follow an understand → plan → execute → test → validate loop.
Every change ships with tests; the suite must be green before release.

**4.2 Test coverage?**
62 tests on the community package, covering generation correctness,
foreign-key integrity, composite-key uniqueness, CLI behaviour, policy
gating, and output format round-trips. The shared engine additionally
carries property-based tests (Hypothesis) and fuzz tests against the
SQL parser.

**4.3 Is untrusted input fuzzed?**
Yes. The SQL ingester is fuzz-tested with random text, random bytes,
procedurally composed DDL across seven dialects, and mutated valid DDL.
The contract asserted is that only *expected* parse errors escape —
never an unhandled crash.

**4.4 Static analysis / linting?**
`ruff` is configured in the repo.

**4.5 Code review process?**
⚠️ **Gap.** Single maintainer; no second-reviewer requirement. External
contributions via pull request are reviewed by the maintainer.

**4.6 Branch protection / signed commits?**
⚠️ **Gap.** Not yet enforced.

---

## 5. Supply chain

**5.1 Is an SBOM available?**
Yes. CycloneDX 1.5 JSON, regenerated each release:
`sbom/schema-to-synth-<version>.cdx.json` in the repo. Produced by
`scripts/generate_sbom.sh` from an isolated runtime-only environment.

**5.2 What are the dependencies?**
Four direct, three transitive, all permissive licences:

| Package | Direct? | Licence |
|---|---|---|
| sqlglot | yes | MIT |
| Faker | yes | MIT |
| click | yes | BSD-3-Clause |
| PyYAML | yes | MIT |
| python-dateutil | transitive (Faker) | Apache-2.0 / BSD |
| six | transitive | MIT |
| tzdata | transitive | Apache-2.0 |

No copyleft (GPL/AGPL/LGPL) anywhere in the tree.

**5.3 Are dependency versions pinned?**
Lower bounds on all four; Faker additionally carries an upper bound
(`<27.0`) because its seeded output changes across majors, which would
break output reproducibility. Consumers wanting full determinism should
pin exact versions in their own lockfile.

**5.4 Are release artifacts signed?**
⚠️ **Gap at 0.1.x.** Sigstore signing via GitHub Actions is implemented
in the repo workflow but not yet exercised on a published release. Until
a signed release ships, verify by building from the tagged source and
comparing against the PyPI artifact.

**5.5 Vulnerability scanning of dependencies?**
⚠️ **Partial.** No automated scanner is wired into CI yet. The
dependency surface is four packages; the SBOM makes external scanning
straightforward on your side.

---

## 6. Vulnerability management

**6.1 Is there a security contact / disclosure policy?**
Yes — `SECURITY.md` in the repository. Private reporting via GitHub
Security Advisories.

**6.2 Response targets?**

| Stage | Target |
|---|---|
| Acknowledgement | 3 business days |
| Assessment + severity | 10 business days |
| Fix or mitigation | 30 days (High/Critical) |
| Public advisory | After fix, or 90 days |

⚠️ These are stated intentions from a single maintainer, **not a
contractual SLA**.

**6.3 Has the product had a security incident?**
No. (First public release: 2026-11.)

**6.4 Penetration testing?**
⚠️ **Gap.** No third-party pentest has been performed.

---

## 7. Compliance & certifications

**7.1 SOC 2 / ISO 27001 / HITRUST?**
⚠️ **None.** The vendor holds no certifications.

**7.2 GDPR / CCPA posture?**
The vendor is not a data processor for your data: no customer data is
transmitted to or stored by the vendor. A DPA is typically unnecessary
because no processing relationship exists. Confirm with your own counsel.

**7.3 Can the product support our compliance obligations?**
It can help with controls around **test-data minimisation** — replacing
production extracts in non-production environments. Each output carries
a manifest tagging the data `SYNTHETIC — not personal data` with a
SHA-256 of the source schema.

⚠️ **Important limitation.** The manifest is plain JSON with no
signature. It is supporting evidence, not tamper-evident audit
evidence. Anyone with write access to the output directory can alter
it. Cryptographically signed, append-only audit logging is a commercial
edition feature.

---

## 8. Licensing & legal

**8.1 Licence?**
Elastic License 2.0 (ELv2). **Source-available, not OSI-approved.**

**8.2 What does ELv2 permit?**
Use, copy, modify, and redistribute freely — including unlimited
internal commercial use.

**8.3 What does ELv2 restrict?**
(a) You may not provide the software to third parties as a hosted or
managed service. (b) You may not circumvent licence-key functionality.
(c) You may not remove licensing or copyright notices.

**8.4 Does ELv2 affect typical enterprise internal use?**
No. The hosted-service restriction targets competitors reselling the
software, not internal use. ⚠️ Expect your OSPO/legal team to route
this to review because it is not OSI-approved — typically 2–6 weeks.

**8.5 Indemnification / warranty?**
⚠️ **None.** Provided "as is" with no warranty, per the licence.

---

## 9. Company & governance

**9.1 Legal entity?**
⚠️ **Sole proprietor; no incorporated entity at this time.**

**9.2 Business continuity if the maintainer stops?**
⚠️ **Key-person risk is real.** Mitigations available to you: the source
is available under ELv2, so you can fork and maintain internally; you
can vendor a pinned version into your own artifact store; and the
dependency surface is small (4 packages) if you need to take it over.

**9.3 Insurance (E&O, cyber)?**
⚠️ **None.**

**9.4 Support model?**
Community edition: best-effort via GitHub issues. No SLA.

---

## Summary of gaps

Collected here so you don't have to hunt:

| Gap | Severity for a regulated buyer | Status |
|---|---|---|
| No legal entity | High | Planned |
| No SOC 2 / ISO 27001 | High | Not planned near-term |
| No signed release artifacts | Medium | Workflow written, not yet exercised |
| No third-party pentest | Medium | Not planned |
| Single maintainer, no second reviewer | Medium | Inherent at current scale |
| Manifest not tamper-evident | Medium | Commercial edition feature |
| No automated dependency CVE scanning | Low | SBOM published for your side |
| No indemnification / insurance | Varies | Inherent at current scale |

**Honest framing:** this is early-stage software from an individual
maintainer. It is a good fit for **non-production test-data generation**
where the blast radius of a defect is a broken test suite. It is not
yet appropriate as a control you would cite in an audit without
compensating controls on your side.
