"""The published JSON Schema documents."""

from typing import Annotated, Any, Literal

import pytest
from pydantic import Field

from ergodiac.core.clock import Clock
from ergodiac.core.models import InputModel, OutputModel, Seat
from ergodiac.core.schemas import SCHEMAS, document, documents, split_docstring
from write_schemas import FOLDER, expected, problems, write


class Inner(InputModel):
    """A shared strict type.

    Attributes:
        size: How big it is.
    """

    size: int = 1


class Reply(InputModel):
    """Something received.

    Attributes:
        type: The name of the message.
        inner: One of them.
    """

    type: Literal["reply"]
    inner: Inner


class Note(OutputModel):
    """Something written.

    Attributes:
        type: The name of the message.
        inners: Some of them,
            by name.
        seat: Who wrote it.
    """

    type: Literal["note"]
    inners: dict[str, Inner | None]
    seat: Seat


class LongNote(Note):
    """A note with more in it.

    Attributes:
        text: What it says.
    """

    text: str


class Tagged(OutputModel):
    """A message whose name has a default.

    Attributes:
        note: A letter, or None if there is none.
    """

    type: Literal["tagged"] = "tagged"
    note: Annotated[str | None, Field(description="Known values: a, b.")] = None
    size: int


type Notes = Annotated[Note | Annotated[LongNote, Field()], Field()]


def build(name, kind) -> Any:
    return document(name, kind)


def objects(node):
    """Every part of a document that lists the fields of an object."""
    if isinstance(node, dict):
        if isinstance(node.get("properties"), dict):
            yield node
        for value in node.values():
            yield from objects(value)
    elif isinstance(node, list):
        for value in node:
            yield from objects(value)


def references(node):
    if isinstance(node, dict):
        if isinstance(node.get("$ref"), str):
            yield node["$ref"]
        for value in node.values():
            yield from references(value)
    elif isinstance(node, list):
        for value in node:
            yield from references(value)


def test_the_committed_files_are_up_to_date():
    assert problems(FOLDER, expected()) == []


def test_received_types_refuse_unknown_fields_at_every_depth():
    found = list(objects(build("reply", Reply)))
    assert len(found) == 2
    assert all(part["additionalProperties"] is False for part in found)


@pytest.mark.parametrize(("kind", "count"), [(Note, 2), (Notes, 3)])
def test_published_types_allow_unknown_fields_at_every_depth(kind, count):
    found = list(objects(build("note", kind)))
    assert len(found) == count
    assert not any("additionalProperties" in part for part in found)


def test_relaxing_one_document_leaves_the_type_strict():
    build("note", Note)
    assert build("inner", Inner)["additionalProperties"] is False


def test_a_dictionary_in_a_published_type_keeps_the_type_of_its_values():
    inners = build("note", Note)["properties"]["inners"]
    assert inners["additionalProperties"]["anyOf"][0] == {"$ref": "#/$defs/Inner"}


@pytest.mark.parametrize("kind", [Reply | Note, str, dict[str, Note]])
def test_a_document_is_all_input_or_all_output(kind):
    with pytest.raises(TypeError, match="mixed must be made only of"):
        build("mixed", kind)


def test_a_field_with_one_possible_value_is_required_although_python_fills_it_in():
    built = build("tagged", Tagged)
    assert built["required"] == ["type", "size"]
    assert "default" not in built["properties"]["type"]
    assert built["properties"]["note"]["default"] is None


def test_a_description_in_the_field_is_added_to_the_docstring():
    note = build("tagged", Tagged)["properties"]["note"]
    assert note["description"] == "A letter, or null if there is none. Known values: a, b."


def test_a_union_uses_only_json_schema_words():
    union = Annotated[Note | Tagged, Field(discriminator="type")]
    built = build("union", union)
    assert set(built) == {"$schema", "$id", "title", "oneOf", "$defs"}


def test_field_descriptions_come_from_the_docstrings_of_the_class_and_its_parents():
    built = build("long", LongNote)
    assert built["description"] == "A note with more in it."
    assert {name: field["description"] for name, field in built["properties"].items()} == {
        "type": "The name of the message.",
        "inners": "Some of them, by name.",
        "seat": "Who wrote it.",
        "text": "What it says.",
    }


@pytest.mark.parametrize(
    ("docstring", "text", "attributes"),
    [
        ("", "", {}),
        ("One line.", "One line.", {}),
        (
            """Text: with a colon.

            Attributes:
                a: First: with a colon,
                    and a second line.

                    A second paragraph.
                b_2 (int): Second.

            Example:
                c: Not an attribute.
            """,
            "Text: with a colon.\n\nExample:\n    c: Not an attribute.",
            {"a": "First: with a colon, and a second line. A second paragraph.", "b_2": "Second."},
        ),
    ],
)
def test_a_docstring_is_split_from_its_attributes(docstring, text, attributes):
    assert split_docstring(docstring) == (text, attributes)


@pytest.mark.parametrize("name", SCHEMAS)
def test_every_published_document_is_complete(name):
    built: Any = documents()[f"{name}.json"]
    assert built["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert built["$id"] == f"urn:ergodiac:schema:{name}:1"
    assert built["title"] == f"Ergodiac {name.replace('-', ' ')}"
    defined = {f"#/$defs/{key}" for key in built.get("$defs", {})}
    assert set(references(built)) <= defined
    # Each document is strict throughout or lenient throughout, and explains every field.
    parts = list(objects(built))
    assert parts
    assert len({part.get("additionalProperties") for part in parts}) == 1
    for part in parts:
        assert part["description"]
        assert "Attributes:" not in part["description"]
        assert "None" not in str(
            [field.get("description", "") for field in part["properties"].values()]
        )
        missing = [key for key, field in part["properties"].items() if not field.get("description")]
        assert missing == []


@pytest.mark.parametrize("name", ["clock", "legal-action", "outcome"])
def test_shared_types_are_strict_on_their_own(name):
    assert all(
        part["additionalProperties"] is False for part in objects(documents()[f"{name}.json"])
    )


def test_limits_and_choices_are_published():
    fields = build("clock", Clock)["properties"]
    assert fields["mode"]["enum"] == ["wall_clock", "cpu_time"]
    assert fields["bank_ms"]["$ref"] == "#/$defs/Milliseconds"


def test_the_script_names_wrong_files_and_repairs_them(tmp_path):
    folder = tmp_path / "schemas"
    wanted = {"a.json": "1\n", "b.json": "2\n"}
    assert problems(folder, wanted) == ["a.json: missing", "b.json: missing"]
    write(folder, wanted)
    assert problems(folder, wanted) == []
    (folder / "a.json").write_text("3\n", encoding="utf-8")
    (folder / "b.json").rename(folder / "c.json")
    assert problems(folder, wanted) == [
        "a.json: out of date",
        "b.json: missing",
        "c.json: should not be there",
    ]
    write(folder, wanted)
    assert problems(folder, wanted) == []
