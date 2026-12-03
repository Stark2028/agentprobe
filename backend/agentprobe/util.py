import hashlib
import json
import re
from datetime import UTC, datetime

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

SECRET_KEY = re.compile(
    r"authorization|cookie|password|secret|credential|api[-_]?key|access[-_]?token|refresh[-_]?token",
    re.I,
)
SECRET_TEXT = re.compile(r"(?i)\bBearer\s+[\w.+/=-]+|\bsk-[A-Za-z0-9_-]{12,}")


def redact(data):
    if isinstance(data, dict):
        return {key: "[REDACTED]" if SECRET_KEY.search(key) else redact(value)
                for key, value in data.items()}
    if isinstance(data, (list, tuple)):
        return [redact(value) for value in data]
    if isinstance(data, str):
        return SECRET_TEXT.sub("[REDACTED]", data)
    return data


def digest(data) -> str:
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def utc() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def path_value(value, path, default=None):
    for key in path.split("."):
        if not isinstance(value, dict) or key not in value:
            return default
        value = value[key]
    return value


def check_schema(schema):
    def inspect(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in {"$ref", "$dynamicRef", "$recursiveRef", "$schema", "pattern", "patternProperties"}:
                    raise ValueError(f"Schema keyword {key} is unavailable.")
                inspect(item)
        elif isinstance(value, list):
            for item in value:
                inspect(item)

    inspect(schema)
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise ValueError("Invalid JSON Schema definition.") from exc
