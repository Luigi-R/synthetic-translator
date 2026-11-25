"""OpenAPI / Swagger ingester.

Parses an OpenAPI 3.x document (or Swagger 2.0) into Schema-IR. Each named
schema under `components/schemas` (OpenAPI 3) or `definitions` (Swagger 2)
becomes a Table in the IR. Object properties become columns. `$ref`
relationships between schemas become ForeignKeys.

Modes
-----
Mode A — Schema-only (this file today). No API calls. We read a spec file
    (or a URL *to a spec*) and translate structure into Schema-IR. The
    policy must allow network to fetch a URL-hosted spec; otherwise only
    local files work.

Mode B — Live probe (future work; seams reserved below). The same spec
    tells us which GET endpoints return collections and how to authenticate
    against them. `discover_probe_endpoints()` surfaces that list without
    making any requests, so Mode B can be bolted on without changing
    anything in the IR path.

Scope note
----------
We handle the overwhelmingly common 80%: object schemas, arrays, scalar
types with `format`, `enum`, `required`, inline `properties`, `$ref` to
sibling schemas, and nullable fields (both OpenAPI 3.1 `type: [X, "null"]`
and 3.0 `nullable: true`). We don't yet handle `allOf`/`oneOf`/`anyOf`
composition (TODO), external `$ref`, or `discriminator`.
"""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Optional

import yaml

from synthgen.ingest.base import Ingester
from synthgen.ir.heuristics import (
    infer_semantic_hint,
    pick_primary_key,
)
from synthgen.ir.models import (
    Column,
    DataType,
    ForeignKey,
    Schema,
    SemanticHint,
    Table,
)
from synthgen.policy import Policy


# ----------------------------------------------------------------------
# Type mapping: JSON Schema → canonical DataType
# ----------------------------------------------------------------------
# JSON Schema uses (type, format) pairs. We prefer the format when it
# tightens the type (e.g. "string + date-time" → DATETIME). Fallback is
# the raw type.
_FORMAT_MAP: dict[tuple[str, Optional[str]], DataType] = {
    ("integer", None):      DataType.INTEGER,
    ("integer", "int32"):   DataType.INTEGER,
    ("integer", "int64"):   DataType.BIGINT,
    ("number", None):       DataType.DOUBLE,
    ("number", "float"):    DataType.FLOAT,
    ("number", "double"):   DataType.DOUBLE,
    ("number", "decimal"):  DataType.DECIMAL,
    ("boolean", None):      DataType.BOOLEAN,
    ("string", None):       DataType.VARCHAR,
    ("string", "byte"):     DataType.BYTES,
    ("string", "binary"):   DataType.BYTES,
    ("string", "date"):     DataType.DATE,
    ("string", "date-time"): DataType.TIMESTAMP,
    ("string", "time"):     DataType.TIME,
    ("string", "uuid"):     DataType.UUID,
    ("string", "email"):    DataType.VARCHAR,
    ("string", "uri"):      DataType.VARCHAR,
    ("string", "url"):      DataType.VARCHAR,
    ("string", "hostname"): DataType.VARCHAR,
    ("string", "ipv4"):     DataType.VARCHAR,
    ("string", "ipv6"):     DataType.VARCHAR,
    ("string", "password"): DataType.VARCHAR,
}


# Format-based semantic hints: these win over column-name inference,
# since the spec author explicitly declared the shape.
_FORMAT_HINTS: dict[str, SemanticHint] = {
    "email":    SemanticHint.EMAIL,
    "uri":      SemanticHint.URL,
    "url":      SemanticHint.URL,
    "ipv4":     SemanticHint.IP_ADDRESS,
    "ipv6":     SemanticHint.IP_ADDRESS,
}


# Column-name hint inference lives in synthgen.ir.heuristics now; keep
# the local alias so the rest of this file reads cleanly.
_name_hint = infer_semantic_hint


# ----------------------------------------------------------------------
# Mode B seam — endpoints discovered in the spec, no requests made.
# ----------------------------------------------------------------------
@dataclass
class ProbeEndpoint:
    """A GET endpoint that could be probed to collect sample data.

    `response_schema_name` names the Schema-IR table that would receive the
    sample. `auth` describes the authentication scheme in the spec (API key,
    HTTP bearer, etc.) so Mode B knows how to attach credentials.

    This dataclass is populated in Mode A (schema-only) and consumed in
    Mode B (live probe). Nothing in this file ever uses it to make a call.
    """

    path: str
    method: str = "GET"
    response_schema_name: Optional[str] = None
    # One of: "apiKey", "http", "oauth2", "openIdConnect", or None.
    auth: Optional[str] = None
    # For apiKey: {"name": "...", "in": "header"|"query"|"cookie"}
    # For http:   {"scheme": "bearer"|"basic", "bearerFormat": "JWT"}
    auth_detail: dict[str, Any] = field(default_factory=dict)


# ----------------------------------------------------------------------
# Ingester
# ----------------------------------------------------------------------
class OpenAPIIngester(Ingester):
    """Parse an OpenAPI 3.x or Swagger 2.0 document into Schema-IR."""

    name = "openapi"

    def __init__(self, policy: Optional[Policy] = None) -> None:
        super().__init__(policy=policy)
        # Populated as a side-effect of ingest() — Mode B reads this later.
        self.probe_endpoints: list[ProbeEndpoint] = []
        # Named security schemes from the spec, keyed by scheme name.
        self.security_schemes: dict[str, dict[str, Any]] = {}

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------
    def ingest(self, source: str) -> Schema:
        """Parse a .yaml/.json file path, a URL, or an inline string."""
        spec = self._load_source(source)

        # Record security schemes before walking schemas so endpoints can
        # name them without us re-walking the document.
        self.security_schemes = _extract_security_schemes(spec)

        raw_schemas = _extract_named_schemas(spec)
        schema = Schema(source=self.name)

        # Build tables for each object schema. Non-object schemas (plain
        # scalars, pure arrays) are skipped — they don't model table-shape data.
        for name, raw in raw_schemas.items():
            table = self._schema_to_table(name, raw, raw_schemas)
            if table is not None:
                schema.tables.append(table)

        # Discover probe-worthy endpoints — Mode B seam.
        self.probe_endpoints = _discover_probe_endpoints(spec, raw_schemas)
        return schema

    # ------------------------------------------------------------------
    # Mode B helper
    # ------------------------------------------------------------------
    def discover_probe_endpoints(self) -> list[ProbeEndpoint]:
        """Return endpoints Mode B could probe. Populated by ingest()."""
        return list(self.probe_endpoints)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _load_source(self, source: str) -> dict[str, Any]:
        """Read spec from a local path, URL, or inline string.

        URL fetching requires `policy.allow_api_calls=True` — reading the
        spec is itself a network call, even though no API data is fetched.
        """
        parsed = urllib.parse.urlparse(source)
        if parsed.scheme in ("http", "https"):
            if not self.policy.allow_api_calls:
                raise PermissionError(
                    f"Fetching OpenAPI spec from {source!r} requires "
                    f"policy.allow_api_calls=True. Either download the spec "
                    f"locally first, or re-run with --allow-api-calls."
                )
            # SSRF guard — refuse private/metadata hosts unless opted in.
            from synthgen.probe.safety import UnsafeURLError, check_url_safety
            try:
                check_url_safety(
                    source, allow_private=self.policy.allow_private_urls,
                )
            except UnsafeURLError as e:
                raise PermissionError(
                    f"OpenAPI spec URL refused by safety guard: {e}"
                ) from e
            with urllib.request.urlopen(source, timeout=10) as resp:  # noqa: S310
                body = resp.read().decode("utf-8")
            return _parse_spec_text(body)

        if os.path.isfile(source):
            with open(source, "r", encoding="utf-8") as fh:
                return _parse_spec_text(fh.read())

        # Treat as inline YAML/JSON text.
        return _parse_spec_text(source)

    def _schema_to_table(
        self,
        name: str,
        raw: dict[str, Any],
        all_schemas: dict[str, dict[str, Any]],
    ) -> Optional[Table]:
        """Turn one named object schema into a Table, or None if non-object."""
        schema_type = raw.get("type")
        # OpenAPI 3.1 allows arrays like `type: ["object","null"]`
        if isinstance(schema_type, list):
            schema_type = next((t for t in schema_type if t != "null"), None)

        # If no type is declared but there are properties, treat it as object.
        if schema_type is None and "properties" in raw:
            schema_type = "object"

        if schema_type != "object":
            return None

        required = set(raw.get("required") or [])
        properties: dict[str, Any] = raw.get("properties") or {}
        columns: list[Column] = []
        foreign_keys: list[ForeignKey] = []
        pk_candidate: Optional[str] = None

        for prop_name, prop_schema in properties.items():
            col, fk = self._property_to_column(
                prop_name=prop_name,
                prop_schema=prop_schema,
                required=prop_name in required,
                parent_table=name,
                all_schemas=all_schemas,
            )
            columns.append(col)
            if fk is not None:
                foreign_keys.append(fk)

        # PK promotion lives in synthgen.ir.heuristics now; we feed the
        # declared FK columns in so a FK isn't accidentally picked as PK.
        fk_cols = {fk.columns[0] for fk in foreign_keys}
        pk_candidate = pick_primary_key(list(properties.keys()), name, fk_cols)

        if pk_candidate is not None:
            for col in columns:
                if col.name == pk_candidate:
                    col.primary_key = True
                    col.nullable = False
                    break

        return Table(
            name=name,
            columns=columns,
            foreign_keys=foreign_keys,
            comment=raw.get("description"),
        )

    def _property_to_column(
        self,
        prop_name: str,
        prop_schema: dict[str, Any],
        required: bool,
        parent_table: str,
        all_schemas: dict[str, dict[str, Any]],
    ) -> tuple[Column, Optional[ForeignKey]]:
        """Translate one JSON Schema property into a Column (+ optional FK).

        Scalar $ref to an object schema (`customer: $ref: ...Customer`) is
        treated as a foreign-key reference: the column holds the referent's
        primary-key value, its DataType matches that PK, and we emit a
        ForeignKey so the generator maintains referential integrity.

        Array-of-$ref is modeled as JSON (one-to-many stays in the FK of
        the child table rather than being flattened into the parent).
        """
        ref_target: Optional[str] = None
        is_scalar_ref = False
        if "$ref" in prop_schema:
            ref_target = _ref_name(prop_schema["$ref"])
            inlined = all_schemas.get(ref_target, {}) if ref_target else {}
            # If the referent is an object, this property acts as a FK to it.
            # Replace the schema with the type of the referent's PK so the
            # column stores a scalar (int/string) rather than a JSON blob.
            if ref_target and inlined and _is_object_schema(inlined):
                is_scalar_ref = True
                pk_name = _guess_pk(inlined)
                pk_schema = (inlined.get("properties") or {}).get(pk_name, {})
                # Carry forward nullable/required semantics from the parent property.
                prop_schema = {**pk_schema, "description": inlined.get("description")}
            else:
                prop_schema = inlined

        # Array handling. Array-of-$ref: track the referent so Mode B can
        # see it; type stays JSON (we don't flatten one-to-many here).
        if prop_schema.get("type") == "array":
            items = prop_schema.get("items") or {}
            if "$ref" in items:
                ref_target = _ref_name(items["$ref"])
            canonical = DataType.JSON
            return self._make_column(
                prop_name, prop_schema, canonical, required, ref_target, parent_table
            ), None

        enum_values = prop_schema.get("enum")

        # Nullable detection: required-set wins; OpenAPI 3.1 `type: [X, "null"]`
        # and 3.0 `nullable: true` both override to allow NULL.
        nullable_31 = (
            isinstance(prop_schema.get("type"), list)
            and "null" in prop_schema["type"]
        )
        nullable_30 = bool(prop_schema.get("nullable"))
        nullable = (not required) or nullable_31 or nullable_30

        canonical = _resolve_type(prop_schema)

        col = self._make_column(
            prop_name, prop_schema, canonical, required, ref_target, parent_table,
            allowed_values=enum_values,
            nullable_override=nullable,
        )

        fk: Optional[ForeignKey] = None
        if is_scalar_ref and ref_target and ref_target in all_schemas:
            # The column holds the referenced entity's PK value.
            fk = ForeignKey(
                columns=[prop_name],
                ref_table=ref_target,
                ref_columns=[_guess_pk(all_schemas[ref_target])],
            )

        return col, fk

    def _make_column(
        self,
        prop_name: str,
        prop_schema: dict[str, Any],
        canonical: DataType,
        required: bool,
        ref_target: Optional[str],
        parent_table: str,
        allowed_values: Optional[list[Any]] = None,
        nullable_override: Optional[bool] = None,
    ) -> Column:
        """Build a Column, applying hint inference and length/numeric bounds."""
        # Format wins over name for hinting (spec authors are explicit).
        fmt = prop_schema.get("format")
        hint = _FORMAT_HINTS.get(fmt or "") or _name_hint(prop_name)

        max_length = prop_schema.get("maxLength")

        # Numeric bounds: honor minimum/maximum, and OpenAPI exclusive variants.
        min_value = prop_schema.get("minimum")
        max_value = prop_schema.get("maximum")
        if "exclusiveMinimum" in prop_schema and isinstance(prop_schema["exclusiveMinimum"], (int, float)):
            min_value = prop_schema["exclusiveMinimum"]
        if "exclusiveMaximum" in prop_schema and isinstance(prop_schema["exclusiveMaximum"], (int, float)):
            max_value = prop_schema["exclusiveMaximum"]

        bounds_comment = _format_bounds_comment(prop_schema)

        nullable = (
            nullable_override if nullable_override is not None else (not required)
        )

        return Column(
            name=prop_name,
            type=canonical,
            nullable=nullable,
            primary_key=False,  # set at table-build time for "id"-like fields
            max_length=max_length,
            # Keep int vs float arm — important for BIGINT bounds that would
            # lose precision through a float round-trip.
            min_value=_coerce_bound(min_value, canonical),
            max_value=_coerce_bound(max_value, canonical),
            allowed_values=[str(v) for v in allowed_values] if allowed_values else None,
            semantic_hint=hint,
            comment=bounds_comment or prop_schema.get("description"),
        )


# ----------------------------------------------------------------------
# Spec helpers
# ----------------------------------------------------------------------
def _parse_spec_text(text: str) -> dict[str, Any]:
    """Accept either JSON or YAML; return a dict."""
    text = text.strip()
    if not text:
        raise ValueError("Empty OpenAPI spec")
    if text.startswith("{"):
        return json.loads(text)
    return yaml.safe_load(text) or {}


def _extract_named_schemas(spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return the named schemas map, from OpenAPI 3 or Swagger 2."""
    components = spec.get("components") or {}
    openapi3 = components.get("schemas")
    if isinstance(openapi3, dict):
        return openapi3
    swagger2 = spec.get("definitions")
    if isinstance(swagger2, dict):
        return swagger2
    return {}


def _extract_security_schemes(spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return security schemes keyed by name, OpenAPI 3 or Swagger 2."""
    components = spec.get("components") or {}
    if isinstance(components.get("securitySchemes"), dict):
        return components["securitySchemes"]
    if isinstance(spec.get("securityDefinitions"), dict):
        return spec["securityDefinitions"]
    return {}


def _ref_name(ref: str) -> Optional[str]:
    """Extract the final segment of a local $ref pointer. External refs → None."""
    if not isinstance(ref, str) or not ref.startswith("#/"):
        return None
    return ref.rsplit("/", 1)[-1]


def _resolve_type(prop_schema: dict[str, Any]) -> DataType:
    """Map a JSON Schema property to a canonical DataType."""
    t = prop_schema.get("type")
    fmt = prop_schema.get("format")

    # OpenAPI 3.1: type may be a list including "null".
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), None)

    if t is None and prop_schema.get("enum"):
        # Guess by the enum's first value's type.
        first = prop_schema["enum"][0]
        if isinstance(first, bool):
            t = "boolean"
        elif isinstance(first, int):
            t = "integer"
        elif isinstance(first, float):
            t = "number"
        else:
            t = "string"

    if t == "object":
        return DataType.JSON
    if t == "array":
        return DataType.JSON

    return _FORMAT_MAP.get((t, fmt), _FORMAT_MAP.get((t, None), DataType.UNKNOWN))


def _format_bounds_comment(prop_schema: dict[str, Any]) -> Optional[str]:
    """Serialize numeric/string bounds into a one-line comment for the IR."""
    parts: list[str] = []
    for key in ("minimum", "maximum", "minLength", "maxLength", "pattern"):
        if key in prop_schema:
            parts.append(f"{key}={prop_schema[key]}")
    return "; ".join(parts) if parts else None


_INTEGER_TYPES = frozenset({DataType.SMALLINT, DataType.INTEGER, DataType.BIGINT})


def _coerce_bound(v: Any, canonical: DataType) -> Any:
    """Preserve int-ness for integer columns; otherwise float."""
    if v is None:
        return None
    if canonical in _INTEGER_TYPES:
        return int(v)
    return float(v)


def _is_object_schema(doc: dict[str, Any]) -> bool:
    """True when the schema describes an object (has `type: object` or props)."""
    t = doc.get("type")
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), None)
    return t == "object" or "properties" in doc


def _guess_pk(schema_doc: dict[str, Any]) -> str:
    """Best-effort primary-key name for a referenced schema."""
    props = schema_doc.get("properties") or {}
    picked = pick_primary_key(list(props.keys()), "", set())
    if picked is not None:
        return picked
    return next(iter(props), "id")


# ----------------------------------------------------------------------
# Mode B seam: enumerate collection-returning GET endpoints
# ----------------------------------------------------------------------
def _discover_probe_endpoints(
    spec: dict[str, Any],
    schemas: dict[str, dict[str, Any]],
) -> list[ProbeEndpoint]:
    """Walk paths and find GETs whose 2xx response is an array of a named schema.

    This is pure spec reading — no network. Mode B consumes the output
    later to decide which endpoints to actually call.
    """
    out: list[ProbeEndpoint] = []
    security_schemes = _extract_security_schemes(spec)
    global_security = spec.get("security") or []

    for path, path_item in (spec.get("paths") or {}).items():
        if not isinstance(path_item, dict):
            continue
        get = path_item.get("get")
        if not isinstance(get, dict):
            continue

        resp_schema_name = _find_collection_response_schema(get, schemas)
        if resp_schema_name is None:
            continue

        auth_name, auth, auth_detail = _resolve_auth_for_operation(
            get, global_security, security_schemes
        )
        _ = auth_name  # kept for future audit logging
        out.append(
            ProbeEndpoint(
                path=path,
                method="GET",
                response_schema_name=resp_schema_name,
                auth=auth,
                auth_detail=auth_detail,
            )
        )
    return out


def _find_collection_response_schema(
    operation: dict[str, Any],
    schemas: dict[str, dict[str, Any]],
) -> Optional[str]:
    """If a GET returns an array of SomeSchema, return 'SomeSchema'.

    Handles both OpenAPI 3 (`response.content[media].schema`) and
    Swagger 2.0 (`response.schema` directly). Also peeks one level into
    envelope objects like `{data: [...]}`, `{items: [...]}`, `{products: [...]}`.
    """
    responses = operation.get("responses") or {}
    for status_code, resp in responses.items():
        if not str(status_code).startswith("2"):
            continue
        if not isinstance(resp, dict):
            continue

        # Collect every response-body schema in this operation, OAS 3 or Swagger 2.
        candidates: list[dict[str, Any]] = []
        content = resp.get("content") or {}
        for _media_type, body in content.items():
            s = (body or {}).get("schema")
            if isinstance(s, dict):
                candidates.append(s)
        if "schema" in resp and isinstance(resp["schema"], dict):
            candidates.append(resp["schema"])

        for resp_schema in candidates:
            # Direct array of $ref.
            if resp_schema.get("type") == "array":
                items = resp_schema.get("items") or {}
                ref = items.get("$ref")
                name = _ref_name(ref) if ref else None
                if name and name in schemas:
                    return name
            # Envelope: {wrapper: {type: array, items: {$ref: ...}}}
            if resp_schema.get("type") == "object" or "properties" in resp_schema:
                nested_props = resp_schema.get("properties") or {}
                for _key, nested in nested_props.items():
                    if not isinstance(nested, dict):
                        continue
                    if nested.get("type") == "array":
                        ref = (nested.get("items") or {}).get("$ref")
                        name = _ref_name(ref) if ref else None
                        if name and name in schemas:
                            return name
    return None


def _resolve_auth_for_operation(
    operation: dict[str, Any],
    global_security: list[Any],
    security_schemes: dict[str, dict[str, Any]],
) -> tuple[Optional[str], Optional[str], dict[str, Any]]:
    """Pick an auth scheme for the operation. Prefer apiKey/bearer when present.

    Returns (scheme_name, scheme_type, scheme_detail). Any of them may be
    None if the operation is public.
    """
    sec_list = operation.get("security") or global_security
    if not sec_list:
        return None, None, {}

    # Each entry is a dict mapping scheme name → required scopes. Pick the
    # simplest usable scheme: apiKey first, then http bearer, then anything.
    preference_order = ["apiKey", "http", "oauth2", "openIdConnect"]
    picks: dict[str, tuple[str, dict[str, Any]]] = {}
    for entry in sec_list:
        if not isinstance(entry, dict):
            continue
        for scheme_name in entry:
            scheme_def = security_schemes.get(scheme_name)
            if not isinstance(scheme_def, dict):
                continue
            picks[scheme_def.get("type", "")] = (scheme_name, scheme_def)

    for kind in preference_order:
        if kind in picks:
            name, defn = picks[kind]
            detail: dict[str, Any] = {}
            if kind == "apiKey":
                detail = {"name": defn.get("name"), "in": defn.get("in")}
            elif kind == "http":
                detail = {
                    "scheme": defn.get("scheme"),
                    "bearerFormat": defn.get("bearerFormat"),
                }
            return name, kind, detail
    return None, None, {}


__all__ = ["OpenAPIIngester", "ProbeEndpoint"]
