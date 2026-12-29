"""Closed, versioned capability argument validation (R03).

The same validator is used by proposal ingestion now and by the typed graph
compiler (B15) later. A schema must declare `flowforge.arg/1`; every object is
closed, an integer is never a boolean, money is an integer minor-unit pair, and a
value that names a field is a typed reference rather than free text. A literal is
accepted only where the schema allows one, and a reference must point at a
validated proposal field whose origin the schema permits.

The dialect is a small subset of JSON Schema plus `x-` annotations:
  type, properties, required, additionalProperties, items, minItems, maxItems,
  enum, minLength, maxLength, pattern, minimum, maximum
  x-money            integer minor units; a sibling `currency` is required
  x-value-sources    allowed field origins for a `$ref`
  x-reference-only   the leaf must be a `$ref`, never a literal
  x-allow-url        URL-looking strings are permitted (off by default)
"""
from __future__ import annotations

import re
from typing import Any, Mapping

SCHEMA_VERSION = "flowforge.arg/1"
TRACKS = frozenset({"visual", "text", "speech"})
EXPRESSION = re.compile(
    r"(\$\{|\{\{|^\s*eval\s*\(|javascript:|data:|file://|https?://)", re.IGNORECASE
)
CURRENCY = re.compile(r"^[A-Z]{3}$")
REFERENCE_NAME = re.compile(r"^[a-z][a-z0-9_]{0,60}(?:\.[a-z][a-z0-9_]{0,60}){0,4}$")


class SchemaError(Exception):
    """A card schema is not the documented closed dialect (an internal refusal)."""


def issue(code: str, path: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"code": code, "path": path, "message": message, **extra}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _reference(value: object) -> str | None:
    if isinstance(value, Mapping) and set(value) == {"$ref"} and isinstance(value["$ref"], str):
        return value["$ref"]
    return None


def _types(schema: Mapping[str, Any]) -> list[str]:
    declared = schema.get("type")
    if isinstance(declared, str):
        return [declared]
    if isinstance(declared, list) and declared and all(isinstance(item, str) for item in declared):
        return list(declared)
    raise SchemaError("every schema node needs a type")


def _closed(schema: Mapping[str, Any]) -> None:
    if schema.get("additionalProperties") is not False:
        raise SchemaError("every object schema must set additionalProperties to false")


def _reference_value(
    schema: Mapping[str, Any], name: str, path: str, fields: Mapping[str, Any]
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    sources = schema.get("x-value-sources")
    if not isinstance(sources, list) or not sources:
        return None, [issue("reference_not_allowed", path, "That argument cannot name a field.")]
    if REFERENCE_NAME.fullmatch(name) is None:
        return None, [issue("invalid_reference", path, "That field reference is not a safe name.")]
    field = fields.get(name)
    if field is None:
        return None, [issue("reference_missing", path, "The referenced field is not declared.", reference=name)]
    origin = str(field.get("origin") or "unresolved")
    if origin in {"unresolved", "question"}:
        return None, [
            issue(
                "reference_unresolved",
                path,
                "That field is still a question, so the step cannot run.",
                reference=name,
            )
        ]
    if origin not in sources:
        return None, [
            issue(
                "value_source_not_allowed",
                path,
                "That origin is not allowed for this argument.",
                reference=name,
                origin=origin,
                allowed=sources,
            )
        ]
    value = field.get("value")
    types = _types(schema)
    if "integer" in types and value is not None and not _is_int(value):
        return None, [issue("wrong_type", path, "The referenced value is not an integer.", reference=name)]
    if "string" in types and value is not None and not isinstance(value, str):
        return None, [issue("wrong_type", path, "The referenced value is not a string.", reference=name)]
    if schema.get("x-money"):
        if value is not None and (not _is_int(value) or value < 0):
            return None, [issue("invalid_money", path, "Money must be a non-negative integer.", reference=name)]
        currency = field.get("currency")
        if not isinstance(currency, str) or CURRENCY.fullmatch(currency) is None:
            return None, [
                issue("money_currency_missing", path, "The referenced money has no valid currency.", reference=name)
            ]
    return {"$ref": name}, []


def _object_value(
    schema: Mapping[str, Any], value: Mapping[str, Any], path: str, fields: Mapping[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    _closed(schema)
    properties = schema.get("properties") or {}
    if not isinstance(properties, Mapping):
        raise SchemaError("properties must be an object")
    required = schema.get("required") or []
    issues: list[dict[str, Any]] = []
    clean: dict[str, Any] = {}
    for name in required:
        if name not in value:
            issues.append(issue("missing_argument", f"{path}.{name}", "A required argument is missing.", argument=name))
    for key, item in value.items():
        child = properties.get(key)
        if child is None:
            issues.append(
                issue("unknown_argument", f"{path}.{key}", "That argument is not part of this operation.", argument=key)
            )
            continue
        clean_value, child_issues = _value(child, item, f"{path}.{key}", fields)
        issues.extend(child_issues)
        clean[key] = clean_value
    for name, child in properties.items():
        if not isinstance(child, Mapping):
            raise SchemaError("each property must be a schema")
        if child.get("x-money") and name in clean:
            currency = clean.get("currency")
            valid_currency = (
                isinstance(currency, str) and CURRENCY.fullmatch(currency) is not None
            ) or (isinstance(currency, Mapping) and "$ref" in currency)
            if not valid_currency:
                issues.append(
                    issue(
                        "money_currency_missing",
                        f"{path}.currency",
                        "Money needs a sibling currency in the same object.",
                    )
                )
    return clean, issues


def _array_value(
    schema: Mapping[str, Any], value: list, path: str, fields: Mapping[str, Any]
) -> tuple[list[Any], list[dict[str, Any]]]:
    item_schema = schema.get("items")
    if not isinstance(item_schema, Mapping):
        raise SchemaError("array schemas need an items schema")
    minimum = schema.get("minItems")
    maximum = schema.get("maxItems")
    issues: list[dict[str, Any]] = []
    if isinstance(minimum, int) and len(value) < minimum:
        issues.append(issue("out_of_bounds", path, f"At least {minimum} item(s) are required."))
    if isinstance(maximum, int) and len(value) > maximum:
        issues.append(issue("out_of_bounds", path, f"At most {maximum} item(s) are allowed."))
    clean: list[Any] = []
    for index, item in enumerate(value):
        clean_item, child_issues = _value(item_schema, item, f"{path}[{index}]", fields)
        issues.extend(child_issues)
        clean.append(clean_item)
    return clean, issues


def _string_value(
    schema: Mapping[str, Any], value: str, path: str
) -> tuple[str | None, list[dict[str, Any]]]:
    issues: list[dict[str, Any]] = []
    enum = schema.get("enum")
    if isinstance(enum, list) and value not in enum:
        issues.append(issue("invalid_enum", path, "That value is not one of the allowed options.", allowed=enum))
    minimum = schema.get("minLength")
    maximum = schema.get("maxLength")
    if isinstance(minimum, int) and len(value) < minimum:
        issues.append(issue("out_of_bounds", path, f"At least {minimum} character(s) are required."))
    if isinstance(maximum, int) and len(value) > maximum:
        issues.append(issue("out_of_bounds", path, f"At most {maximum} character(s) are allowed."))
    pattern = schema.get("pattern")
    if isinstance(pattern, str) and re.search(pattern, value) is None:
        issues.append(issue("invalid_pattern", path, "That value does not match the required format."))
    if not schema.get("x-allow-url") and EXPRESSION.search(value):
        issues.append(issue("untrusted_expression", path, "That value looks like code or a link, not a literal."))
    sources = schema.get("x-value-sources")
    if isinstance(sources, list) and "literal" not in sources:
        issues.append(
            issue("value_source_not_allowed", path, "A literal is not allowed here; reference a confirmed field.")
        )
    return (None if issues else value), issues


def _integer_value(
    schema: Mapping[str, Any], value: int, path: str
) -> tuple[int | None, list[dict[str, Any]]]:
    issues: list[dict[str, Any]] = []
    minimum = schema.get("minimum")
    maximum = schema.get("maximum")
    if isinstance(minimum, int) and value < minimum:
        issues.append(issue("out_of_bounds", path, f"The value must be at least {minimum}."))
    if isinstance(maximum, int) and value > maximum:
        issues.append(issue("out_of_bounds", path, f"The value must be at most {maximum}."))
    if schema.get("x-money") and value < 0:
        issues.append(issue("invalid_money", path, "Money must not be negative."))
    sources = schema.get("x-value-sources")
    if isinstance(sources, list) and "literal" not in sources:
        issues.append(
            issue("value_source_not_allowed", path, "A literal is not allowed here; reference a confirmed field.")
        )
    return (None if issues else value), issues


def _value(
    schema: Mapping[str, Any], value: Any, path: str, fields: Mapping[str, Any]
) -> tuple[Any, list[dict[str, Any]]]:
    if not isinstance(schema, Mapping):
        raise SchemaError("each schema node must be an object")
    if isinstance(value, Mapping) and isinstance(schema.get("x-predicate"), list) and len(value) != 1:
        return None, [issue("invalid_predicate", path, "A predicate needs exactly one operator.")]
    if isinstance(value, Mapping) and len(value) == 1:
        key, inner = next(iter(value.items()))
        if key in {"ref", "$ref"} and isinstance(inner, str):
            return _reference_value(schema, inner, path, fields)
        if key == "literal":
            base = {
                name: item
                for name, item in schema.items()
                if name not in {"x-reference-only", "x-value-sources", "x-expression", "x-predicate"}
            }
            return _value(base, inner, path, fields)
        if key in {"concat", "money_2dp"}:
            allowed = schema.get("x-expression")
            if not isinstance(allowed, list) or key not in allowed:
                return None, [issue("expression_not_allowed", path, "That expression is not allowed here.")]
            return _expression_value(schema, key, inner, path, fields)
        if key in {"gt", "gte", "lt", "lte", "eq"} and isinstance(schema.get("x-predicate"), list):
            if key not in schema["x-predicate"]:
                return None, [issue("expression_not_allowed", path, "That predicate is not allowed here.")]
            return _predicate_value(schema, key, inner, path, fields)
    reference = _reference(value)
    if reference is not None:
        return _reference_value(schema, reference, path, fields)
    if schema.get("x-reference-only"):
        return None, [
            issue("literal_not_allowed", path, "This argument must reference a confirmed field, not a literal.")
        ]
    types = _types(schema)
    if isinstance(value, Mapping) and "object" in types:
        return _object_value(schema, value, path, fields)
    if isinstance(value, list) and "array" in types:
        return _array_value(schema, value, path, fields)
    if isinstance(value, str) and "string" in types:
        return _string_value(schema, value, path)
    if _is_int(value) and "integer" in types:
        return _integer_value(schema, value, path)
    if isinstance(value, bool) and "boolean" in types:
        return value, []
    return None, [
        issue(
            "wrong_type",
            path,
            "That argument has the wrong type.",
            expected=types,
            received=type(value).__name__,
        )
    ]


def _operand_schema(schema: Mapping[str, Any]) -> Mapping[str, Any]:
    operand = schema.get("x-operands")
    if isinstance(operand, Mapping):
        return operand
    return {
        "type": ["integer", "string"],
        "x-value-sources": ["observed_fact", "confirmed_literal", "confirmed_answer", "literal"],
    }


def _expression_value(
    schema: Mapping[str, Any], kind: str, inner: Any, path: str, fields: Mapping[str, Any]
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    if kind == "concat":
        if not isinstance(inner, list) or not inner or len(inner) > 20:
            return None, [issue("invalid_expression", path, "concat needs between 1 and 20 parts.")]
        parts: list[Any] = []
        issues: list[dict[str, Any]] = []
        part_schema = {
            "type": "string",
            "x-expression": ["money_2dp"],
            "x-value-sources": ["confirmed_literal", "literal", "observed_fact", "variable_source"],
        }
        for index, part in enumerate(inner):
            clean, child = _value(part_schema, part, f"{path}.concat[{index}]", fields)
            issues.extend(child)
            parts.append(clean)
        return (None if issues else {"concat": parts}), issues
    if kind == "money_2dp":
        clean, issues = _value(_operand_schema(schema), inner, f"{path}.money_2dp", fields)
        if issues:
            return None, issues
        if isinstance(clean, dict) and "$ref" in clean:
            return {"money_2dp": clean}, []
        if isinstance(clean, int) and not isinstance(clean, bool):
            return {"money_2dp": {"literal": clean}}, []
        return None, [issue("wrong_type", f"{path}.money_2dp", "money_2dp needs a money reference or integer.")]
    return None, [issue("expression_not_allowed", path, "Unknown expression.")]


def _numeric_field(field: Mapping[str, Any]) -> bool:
    kind = field.get("type")
    if isinstance(kind, str):
        return kind in {"money_minor", "integer"}
    value = field.get("value")
    if value is None:
        return True
    return _is_int(value)


def _predicate_value(
    schema: Mapping[str, Any], operator: str, inner: Any, path: str, fields: Mapping[str, Any]
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    if not isinstance(inner, list) or len(inner) != 2:
        return None, [issue("invalid_predicate", path, "A predicate needs exactly two operands.")]
    operand = _operand_schema(schema)
    ordering = operator in {"gt", "gte", "lt", "lte"}
    cleaned: list[Any] = []
    issues: list[dict[str, Any]] = []
    for index, item in enumerate(inner):
        part = f"{path}.{operator}[{index}]"
        clean, child = _value(operand, item, part, fields)
        issues.extend(child)
        if child:
            continue
        if ordering:
            if isinstance(clean, dict) and "$ref" in clean:
                field = fields.get(clean["$ref"])
                if isinstance(field, Mapping) and not _numeric_field(field):
                    issues.append(
                        issue(
                            "wrong_type",
                            part,
                            "A numeric comparison needs integer operands.",
                            reference=clean["$ref"],
                        )
                    )
                    continue
            elif not _is_int(clean):
                issues.append(issue("wrong_type", part, "A numeric comparison needs integer operands."))
                continue
        cleaned.append(clean)
    return (None if issues else {operator: cleaned}), issues


def validate_arguments(
    schema: Mapping[str, Any], args: Mapping[str, Any], *, fields: Mapping[str, Any], path: str
) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    """Validate one step's arguments; return (clean args, issues, executable)."""
    if not isinstance(schema, Mapping):
        raise SchemaError("a capability needs an object schema")
    if schema.get("schema_version") != SCHEMA_VERSION:
        return {}, [
            issue("schema_upgraded", path, "This operation still uses a legacy schema and needs confirmation.")
        ], False
    if schema.get("type") != "object":
        raise SchemaError("a capability schema must describe an object")
    _closed(schema)
    if not isinstance(args, Mapping):
        return {}, [issue("wrong_type", path, "Arguments must be an object.")], False
    clean, issues = _object_value(schema, args, path, fields)
    return clean, issues, not issues


