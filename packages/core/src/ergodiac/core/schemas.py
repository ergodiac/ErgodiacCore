"""JSON Schema documents for the messages and file formats, for readers in any language.

`scripts/write_schemas.py` writes them into `protocol/schemas/`.

A document is strict or lenient as a whole. What Ergodiac receives is strict: unknown fields are
refused. What others read is lenient at every depth, even where it holds a strict type such as
`Outcome`. Otherwise an old reader would refuse a file from a newer version.
"""

import inspect
import re
from collections.abc import Mapping
from typing import Annotated, TypeAliasType, cast, get_args, get_origin, override

from pydantic import BaseModel, JsonValue, TypeAdapter
from pydantic.json_schema import GenerateJsonSchema, JsonSchemaValue
from pydantic_core import core_schema

from ergodiac.core.clock import Clock
from ergodiac.core.legal import LegalAction
from ergodiac.core.messages import BotMessage, EngineMessage
from ergodiac.core.models import InputModel, OutputModel
from ergodiac.core.outcome import Outcome
from ergodiac.core.replay import Record

__all__ = ["SCHEMAS", "document", "documents", "split_docstring"]

SCHEMAS: Mapping[str, object] = {
    "bot-to-engine": BotMessage,
    "clock": Clock,
    "engine-to-bot": EngineMessage,
    "legal-action": LegalAction,
    "outcome": Outcome,
    "replay-record": Record,
}
"""The published types, by file name without `.json`."""

_ATTRIBUTES = re.compile(r"^Attributes:\n((?:(?: +.*)?(?:\n|\Z))+)", re.MULTILINE)
_ATTRIBUTE = re.compile(r"^    (\w+)(?: \([^)]*\))?: *(.*(?:\n(?: {5,}.*)?)*)", re.MULTILINE)


def split_docstring(docstring: str) -> tuple[str, dict[str, str]]:
    """Separate a Google-style docstring from its `Attributes:` section.

    Args:
        docstring: The docstring of a class.

    Returns:
        The text without that section, and the description of each attribute on one line.
    """
    text = inspect.cleandoc(docstring)
    section = _ATTRIBUTES.search(text)
    if section is None:
        return text, {}
    found: list[tuple[str, str]] = _ATTRIBUTE.findall(section[1])
    rest = f"{text[: section.start()].rstrip()}\n\n{text[section.end() :].lstrip()}"
    return rest.strip(), {name: " ".join(words.split()) for name, words in found}


def _field_descriptions(model: type[BaseModel]) -> dict[str, str]:
    # Parents first, so that a class can describe an inherited field again.
    descriptions: dict[str, str] = {}
    for parent in reversed(model.__mro__):
        if issubclass(parent, BaseModel) and parent is not BaseModel:
            descriptions |= split_docstring(parent.__doc__ or "")[1]
    return {name: _in_json_words(text) for name, text in descriptions.items()}


def _in_json_words(text: str) -> str:
    # Docstrings say "or None if", which is Python. The files are JSON.
    return text.replace("or None ", "or null ")


def _require_names(result: JsonSchemaValue, fields: dict[str, JsonSchemaValue]) -> None:
    # `type` has a default in Python, but it is always written, and a message without it is refused.
    names = {name for name, field in fields.items() if "const" in field}
    required = cast("list[str]", result.get("required", []))
    if names:
        result["required"] = [name for name in fields if name in names or name in required]
    for name in names:
        fields[name].pop("default", None)


class _Strict(GenerateJsonSchema):
    """Pydantic's generator, with the docstrings' descriptions of the fields."""

    @override
    def field_title_should_be_set(self, schema: object) -> bool:
        return False  # "Per Move Ms" says no more than `per_move_ms`.

    @override
    def model_schema(self, schema: core_schema.ModelSchema) -> JsonSchemaValue:
        model: type[BaseModel] = schema["cls"]
        result = super().model_schema(schema)
        if text := split_docstring(model.__doc__ or "")[0]:
            result["description"] = _in_json_words(text)
        fields = cast("dict[str, JsonSchemaValue]", result.get("properties", {}))
        for name, description in _field_descriptions(model).items():
            if name in fields:
                # `Field(description=...)` adds to the docstring, such as a list of known values.
                texts = (description, cast("str", fields[name].get("description", "")))
                fields[name] = fields[name] | {"description": " ".join(filter(None, texts))}
        _require_names(result, fields)
        return result

    @override
    def tagged_union_schema(self, schema: core_schema.TaggedUnionSchema) -> JsonSchemaValue:
        result = super().tagged_union_schema(schema)
        # An OpenAPI word that some JSON Schema validators refuse. `const` says the same.
        result.pop("discriminator", None)
        return result


class _Lenient(_Strict):
    """The same, but every object may have unknown fields."""

    @override
    def model_schema(self, schema: core_schema.ModelSchema) -> JsonSchemaValue:
        result = super().model_schema(schema)
        result.pop("additionalProperties", None)
        return result


def _models(kind: object) -> list[object]:
    """List the types that a whole document can be: one, or the members of a union."""
    if isinstance(kind, TypeAliasType):
        return _models(cast("object", kind.__value__))
    members: tuple[object, ...] = get_args(kind)
    if get_origin(kind) is Annotated:
        return _models(members[0])
    if members:
        return [model for member in members for model in _models(member)]
    return [kind]


def _generator(name: str, kind: object) -> type[_Strict]:
    models = _models(kind)
    for base, generator in ((InputModel, _Strict), (OutputModel, _Lenient)):
        if all(isinstance(model, type) and issubclass(model, base) for model in models):
            return generator
    message = f"{name} must be made only of InputModel types, or only of OutputModel types"
    raise TypeError(message)


def document(name: str, kind: object) -> dict[str, JsonValue]:
    """Build one JSON Schema document.

    Args:
        name: The name of the file, without `.json`.
        kind: The type: a model, or a union of models that are all input or all output.

    Returns:
        The document, as plain data in a stable order.

    Raises:
        TypeError: If the type is neither input nor output, or a mixture.
    """
    adapter = TypeAdapter(cast("type[object]", kind))
    body: dict[str, JsonValue] = adapter.json_schema(schema_generator=_generator(name, kind))
    definitions = body.pop("$defs", None)
    head: dict[str, JsonValue] = {
        "$schema": GenerateJsonSchema.schema_dialect,
        "$id": f"urn:ergodiac:schema:{name}:1",
    }
    result = head | body | {"title": f"Ergodiac {name.replace('-', ' ')}"}
    return result if definitions is None else result | {"$defs": definitions}


def documents() -> dict[str, dict[str, JsonValue]]:
    """Build every published document.

    Returns:
        The documents by file name, such as `outcome.json`.
    """
    return {f"{name}.json": document(name, kind) for name, kind in SCHEMAS.items()}
