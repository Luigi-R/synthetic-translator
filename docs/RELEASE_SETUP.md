# Release setup (one time, ~10 minutes)

After this, releasing is: `git tag v0.1.1 && git push origin v0.1.1`.
GitHub Actions tests, builds, publishes to PyPI, signs with Sigstore,
and attaches everything to a GitHub Release.

**You will no longer store a PyPI API token anywhere.** Trusted
Publishing uses OIDC — GitHub proves the workflow's identity to PyPI
directly. This is strictly more secure than a long-lived token and is
what PyPI now recommends.

---

## Step 1 — Create the PyPI Trusted Publisher

1. Go to https://pypi.org/manage/project/schema-to-synth/settings/publishing/
2. Under **Add a new publisher**, choose **GitHub**.
3. Fill in exactly:

   | Field | Value |
   |---|---|
   | Owner | `Luigi-R` |
   | Repository name | `synthetic-translator` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

4. Click **Add**.

The environment name must match the `environment: name: pypi` block in
the workflow. If they differ, PyPI rejects the upload.

## Step 2 — Create the GitHub Environment

1. Go to https://github.com/Luigi-R/synthetic-translator/settings/environments
2. **New environment** → name it exactly `pypi` → **Configure**.
3. Optional but recommended: under **Deployment protection rules**,
   tick **Required reviewers** and add yourself. This makes every
   publish pause for your explicit approval — a useful guard against an
   accidental tag push shipping a release.

## Step 3 — Remove the stored token (optional cleanup)

Once a Trusted-Publishing release succeeds, the API token in
`~/.pypirc` is no longer needed for CI. Keep it only if you still
publish manually from your Mac; otherwise revoke it at
https://pypi.org/manage/account/token/

---

## Cutting a release

```bash
# 1. Bump the version in pyproject.toml AND synthgen/__init__.py
#    (the workflow fails the build if the tag and pyproject disagree)

# 2. Update CHANGELOG.md

# 3. Commit
git add -A && git commit -m "Release 0.1.1"
git push

# 4. Tag and push the tag — this is what triggers everything
git tag v0.1.1
git push origin v0.1.1
```

Watch it at
https://github.com/Luigi-R/synthetic-translator/actions

The workflow will:

1. **build** — verify tag matches `pyproject.toml` version, run the
   test suite, build sdist + wheel, `twine check` both
2. **publish** — upload to PyPI via OIDC (pauses for your approval if
   you enabled required reviewers)
3. **sign** — Sigstore-sign both artifacts, attach artifacts plus
   `.sigstore.json` bundles to a GitHub Release with generated notes

## How a security-conscious user verifies a signed release

```bash
pip install sigstore

# Download the wheel and its bundle from the GitHub Release, then:
sigstore verify github \
    --repository Luigi-R/synthetic-translator \
    --bundle schema_to_synth-0.1.1-py3-none-any.whl.sigstore.json \
    schema_to_synth-0.1.1-py3-none-any.whl
```

A successful verification proves the artifact was built by *that
workflow* in *that repository* — not merely that someone with a token
uploaded it. This is the answer to "how do we know the PyPI artifact
matches your source?" in a vendor review.

Add that snippet to `SECURITY.md` once your first signed release is
out, and update the questionnaire entry **5.4** from ⚠️ gap to ✅.

---

## Troubleshooting

**"Trusted publishing exchange failure"**
The four fields in Step 1 must match the workflow exactly — including
`release.yml` (not `.github/workflows/release.yml`) and the environment
name.

**"Tag vX.Y.Z does not match pyproject version"**
The guard is working. Bump `pyproject.toml`, commit, delete and re-push
the tag:
```bash
git tag -d v0.1.1 && git push origin :refs/tags/v0.1.1
# fix the version, commit, then re-tag
```

**Workflow doesn't trigger**
It fires on tags matching `v*`. `0.1.1` won't trigger it; `v0.1.1` will.
