# Publishing schema-to-synth to PyPI (macOS)

**One-way action.** Publishing to PyPI permanently claims the name
`schema-to-synth`. The version you ship as `0.1.0` is the public face of
the project forever — nobody can delete it. Read this entire document
before the final `twine upload`.

Note: users install as `pip install schema-to-synth`, but import and run
the CLI as `synthgen`. This is a common PyPI pattern (`pip install
Pillow` → `import PIL`); the distribution name and import name can differ.

**What's being published.** This edition only: SQL/OpenAPI ingest,
schema-only generation, FK integrity, CSV/JSON output, basic overrides,
100-row cap, Elastic License 2.0. **Nothing from the full codebase is
bundled** — the wheel contains only the ~20 files listed below. The
private full edition stays entirely private.

## What's in the wheel (verified)

```
synthgen/
    __init__.py          cli.py              py.typed
    provenance.py
    generate/
        __init__.py      base.py             correlations.py
        hints.py         schema_only.py
    ingest/
        __init__.py      base.py             openapi.py       sql.py
    ir/
        __init__.py      heuristics.py       models.py
    overrides/
        __init__.py      config.py
    policy/
        __init__.py
```

No `calibrate.py`, `calibration.py`, `streaming.py`, `presets/*.yaml`,
`probe/`, `sample_based.py`, `copula.py`, `joint_correlation.py`, or
`ui/` — all paid features stay out of the public wheel.

## One-time Mac setup

If you've never built or published a Python package on this Mac before,
do these once. If you already have Python 3 + `build` + `twine`, skip
to "Final checklist".

### Python

Use Python 3.10 or newer. Check what you have:

```bash
python3.12 --version
```

If that prints `Python 3.12.x`, you're set. If it says "command not
found", install Homebrew Python:

```bash
# Install Homebrew first if you don't have it (one-time, takes a few minutes)
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# Then install Python
brew install python@3.12
```

Note: this guide uses `python3.12` explicitly (not plain `python3`)
because macOS ships its own `python3` at `/usr/bin/python3` (stuck at
3.9.6), and your shell's PATH usually picks the system one first. Using
`python3.12` sidesteps the whole PATH issue — it always points at the
Homebrew install.

### build + twine (via pipx)

`build` and `twine` are command-line apps, not libraries. Homebrew
Python 3.12 is "externally managed" (PEP 668) and refuses direct
`pip install` into itself, so install them with pipx instead — it
puts each tool in its own tiny isolated venv and exposes a bare
command on your PATH.

```bash
brew install pipx
pipx ensurepath
```

**Close Terminal and reopen it** after `pipx ensurepath` — that's
what puts pipx's bin folder on your PATH. Then:

```bash
pipx install build
pipx install twine
```

Verify:

```bash
pyproject-build --version
twine --version
```

Both should print version numbers. Note: pipx installs the `build`
package but exposes its command as `pyproject-build` (there is no bare
`build` on your PATH). From now on, whenever this guide says
`pyproject-build` or `twine`, you can type just that command — pipx
handles the rest.

### PyPI accounts

- **Real PyPI**: https://pypi.org/account/register/
- **TestPyPI** (separate account, highly recommended as a dry run):
  https://test.pypi.org/account/register/

After registering, verify your email on both.

### API tokens

PyPI uses API tokens instead of passwords for uploads.

1. Open the token page: https://pypi.org/manage/account/token/
2. Click "Add API token". Name it `schema-to-synth-upload`. Scope: "Entire
   account" (you need this for the first-ever upload; you can create a
   project-scoped token after `schema-to-synth` exists on PyPI).
3. **Copy the token immediately** — PyPI shows it exactly once. It looks
   like `pypi-AgEIcH...` (long).
4. Repeat on https://test.pypi.org/manage/account/token/ for TestPyPI.

Store the tokens somewhere safe. The two easy options on Mac:

**Option A: `~/.pypirc` file** (simple, plain-text; fine for personal
machines):

```bash
# Create the file with a template already filled in, lock it down,
# then open in TextEdit so you can paste your real tokens.
cat > ~/.pypirc <<'ENDOFFILE'
[distutils]
index-servers =
    pypi
    testpypi

[pypi]
username = __token__
password = PASTE_YOUR_REAL_PYPI_TOKEN_HERE

[testpypi]
repository = https://test.pypi.org/legacy/
username = __token__
password = PASTE_YOUR_TESTPYPI_TOKEN_HERE
ENDOFFILE
chmod 600 ~/.pypirc
open -a TextEdit ~/.pypirc
```

In TextEdit, replace the two `PASTE_YOUR_..._TOKEN_HERE` lines with
your actual tokens, save (Cmd-S), and close.

**Option B: macOS Keychain** (safer; no plain-text tokens on disk):

```bash
pipx install keyring

# Store TestPyPI token in Keychain
keyring set https://test.pypi.org/legacy/ __token__
# → it prompts for the password; paste your TestPyPI token

# Store real PyPI token in Keychain
keyring set https://upload.pypi.org/legacy/ __token__
# → prompts; paste your real PyPI token
```

When twine runs the upload, it'll pull the token from Keychain
automatically — you won't be prompted.

## Final checklist (do this every release)

- [ ] **`schema-to-synth` is still available on PyPI.**
      Run: `open https://pypi.org/project/schema-to-synth/`
      If Safari shows a 404, you're good. If it shows a real project,
      stop — someone took the name.
- [ ] **Edition is correct.** A fresh install of the wheel must report
      `synthgen (community), version 0.1.0`.
- [ ] **Row cap works.** `synthgen generate --schema <any> --rows 500`
      must refuse with "caps generation at 100 rows per table".
- [ ] **Paid stubs refuse cleanly.** `synthgen calibrate`,
      `synthgen probe`, `synthgen presets` must each exit non-zero
      with a "not included in this edition" message.
- [ ] **LICENSE is Elastic 2.0.** `pyproject.toml` must say
      `license = "Elastic-2.0"`. Do NOT publish under MIT — that would
      let anyone resell your work.
- [ ] **(Optional) Author email.** If you want contact info on the
      PyPI page, edit `pyproject.toml`:
      `authors = [{ name = "Luigi", email = "you@example.com" }]`

## Publish flow

### 1. Build the artifacts fresh

```bash
# Replace this path with wherever synthgen-community lives on your Mac.
cd "~/Documents/Synthetic translator/synthgen-community"

# Clean any previous build state.
rm -rf build/ dist/ *.egg-info/

# Build sdist (.tar.gz) and wheel (.whl).
pyproject-build

# Sanity-check both artifacts render correctly on PyPI.
twine check dist/*
```

Both lines of the `twine check` output must say `PASSED`. If one says
`FAILED`, read the error — usually a README markdown issue. Fix it and
rebuild.

Inspect the artifacts:

```bash
ls -lh dist/
# → schema_to_synth-0.1.0.tar.gz    (~45 KB)
# → schema_to_synth-0.1.0-py3-none-any.whl  (~50 KB)
```

### 2. Stage on TestPyPI first (recommended)

TestPyPI is a staging mirror. Upload fails and reruns here are
harmless; on real PyPI, the version is burned.

```bash
twine upload --repository testpypi dist/*
```

If you used the `~/.pypirc` or Keychain setup above, this uploads
without prompting. Otherwise it asks for username (`__token__`) and
password (paste your TestPyPI token).

Then install from TestPyPI in a throwaway venv and smoke-test:

```bash
# Fresh venv in /tmp (gets cleaned on reboot)
python3.12 -m venv /tmp/synthdata_test
source /tmp/synthdata_test/bin/activate

# Install from TestPyPI, with real PyPI as a fallback for dependencies
pip install \
    --index-url https://test.pypi.org/simple/ \
    --extra-index-url https://pypi.org/simple/ \
    schema-to-synth

# Smoke tests
synthgen --version
synthgen presets          # should exit 2 with "not included in this edition"
synthgen calibrate        # same

# Generate 100 rows against any .sql file you have handy
synthgen generate --schema "/path/to/any.sql" --rows 100 --out /tmp/t --format json
ls /tmp/t

# Done — leave the venv
deactivate
```

If any of those fail or print weird output, **do not proceed to real
PyPI**. Fix the issue, bump the version to `0.1.1`, rebuild, re-upload
to TestPyPI, re-test.

### 3. Publish to real PyPI (irreversible)

Only after TestPyPI smoke-test succeeded:

```bash
# From the project folder, still in ~/Documents/Synthetic translator/synthgen-community
twine upload dist/*
```

Wait ~30 seconds for PyPI's index to update, then verify from a clean
venv:

```bash
python3.12 -m venv /tmp/synthdata_real
source /tmp/synthdata_real/bin/activate
pip install schema-to-synth
synthgen --version
synthgen generate --schema "/path/to/any.sql" --rows 100 --out /tmp/t2 --format json
deactivate
```

Open the PyPI page in Safari to confirm the README renders:

```bash
open https://pypi.org/project/schema-to-synth/
```

### 4. After the first upload

- **Create a project-scoped token.** Now that `schema-to-synth` exists on
  PyPI, go to https://pypi.org/manage/account/token/ and make a new
  token scoped to just this project. Replace the account-wide token in
  `~/.pypirc` (or Keychain) with this safer one.
- **Add a repo URL** to `pyproject.toml → [project.urls]` for the next
  release so users can find your source / issues.

## Future releases

PyPI rejects re-uploads of the same version. Every change ships as a
new version string. Guideline:

| Change type | Version bump | Example |
|---|---|---|
| Bug fix in community only | patch | `0.1.0 → 0.1.1` |
| New community feature (backwards-compatible) | minor | `0.1.0 → 0.2.0` |
| Breaking change to community CLI or API | major | `0.1.0 → 1.0.0` |

Update `version` in `pyproject.toml`, rebuild, repeat the flow. Skip
the "one-time setup" and "final checklist" steps — they stay valid.

## Rollback

There isn't one. If a published version is broken, you can "yank" it
from PyPI's UI — new `pip install` requests stop offering it, but
anyone who pinned the exact version keeps getting it. The real fix is
always: bump the version, publish the fix, yank the broken one.

## Common macOS gotchas

- **`python` vs `python3` vs `python3.12`.** On recent macOS, `python`
  alone often doesn't exist, and `python3` points at the old system
  Python 3.9.6. Use the version-specific `python3.12` to be sure you're
  hitting the Homebrew install.
- **`pip` vs `pip3`.** Same deal. Prefer `python3.12 -m pip` to be sure
  you're hitting the right Python.
- **"Externally-managed environment" error (PEP 668).** Homebrew
  Python refuses direct global `pip install`. For command-line apps
  (like `build`, `twine`, `keyring`), use `pipx install <name>`.
  For libraries you'll import in code, create a venv first
  (`python3.12 -m venv /path/to/venv; source /path/to/venv/bin/activate`)
  then `pip install` inside it.
- **Terminal doesn't see newly-installed commands.** Restart Terminal
  after `pip install --user ...`, or run `hash -r` in the current
  shell.
- **Homebrew Python on Apple Silicon** lives at
  `/opt/homebrew/bin/python3`; on Intel Macs it's
  `/usr/local/bin/python3`. If you have multiple Pythons installed,
  check with `which -a python3`.
