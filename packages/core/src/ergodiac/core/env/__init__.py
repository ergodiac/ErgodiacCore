"""Everything that the author of a game needs, in one import.

See `docs/writing-a-game.md`.
"""

from ergodiac.core.env.choices import (
    allow,
    allow_any,
    decimal,
    integer,
    list_of,
    number,
    one_of,
    some_of,
)
from ergodiac.core.env.game import Action, Environment, NoConfig, Properties, Turn
from ergodiac.core.hidden import hidden
from ergodiac.core.legal import LegalAction
from ergodiac.core.models import InputModel, OutputModel
from ergodiac.core.outcome import Outcome

__all__ = [
    "Action",
    "Environment",
    "InputModel",
    "LegalAction",
    "NoConfig",
    "Outcome",
    "OutputModel",
    "Properties",
    "Turn",
    "allow",
    "allow_any",
    "decimal",
    "hidden",
    "integer",
    "list_of",
    "number",
    "one_of",
    "some_of",
]
