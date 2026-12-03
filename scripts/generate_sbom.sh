#!/usr/bin/env bash
# Generate a CycloneDX SBOM for schema-to-synth's RUNTIME dependencies.
#
# Builds a throwaway venv containing only the runtime deps (no dev,
# test, or build tooling), then describes that environment. This is the
# tree an end user actually installs — dev dependencies would inflate
# the SBOM with things that never ship.
#
# Usage:   ./scripts/generate_sbom.sh
# Output:  sbom/schema-to-synth-<version>.cdx.json
#
# Requires: cyclonedx-bom  (pipx install cyclonedx-bom)

set -euo pipefail

cd "$(dirname "$0")/.."

VERSION=$(python3 -c "import re,pathlib;print(re.search(r'^version = \"(.*)\"', pathlib.Path('pyproject.toml').read_text(), re.M).group(1))")
OUT="sbom/schema-to-synth-${VERSION}.cdx.json"
VENV=$(mktemp -d)/sbom-env

echo "Building isolated runtime environment…"
python3 -m venv "$VENV"
# Keep this list in sync with [project].dependencies in pyproject.toml.
"$VENV/bin/pip" install -q \
    "sqlglot>=23.0" \
    "faker>=24.0,<27.0" \
    "click>=8.1" \
    "pyyaml>=6.0"

mkdir -p sbom
echo "Generating CycloneDX SBOM…"
if command -v cyclonedx-py >/dev/null 2>&1; then
    CDX=(cyclonedx-py)
elif python3 -c "import cyclonedx_py" >/dev/null 2>&1; then
    CDX=(python3 -m cyclonedx_py)
else
    echo "ERROR: cyclonedx-py not found." >&2
    echo "Install it with:  pipx install cyclonedx-bom" >&2
    exit 1
fi

"${CDX[@]}" environment "$VENV" \
    --of JSON \
    --sv 1.5 \
    --output-reproducible \
    -o "$OUT"

rm -rf "$(dirname "$VENV")"

echo
echo "Wrote $OUT"
python3 - "$OUT" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
comps = [c for c in d.get("components", []) if c["name"] not in ("pip", "setuptools")]
print(f"  CycloneDX {d['specVersion']} — {len(comps)} components")
for c in sorted(comps, key=lambda x: x["name"].lower()):
    lic = c.get("licenses") or []
    name = ""
    if lic:
        L = lic[0]
        name = L.get("license", {}).get("id") or L.get("license", {}).get("name") or L.get("expression", "")
    print(f"    {c['name']:<18} {c['version']:<10} {name[:38]}")
PY
