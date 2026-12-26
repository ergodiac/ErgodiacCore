"""Put the small games into the wheel, as `ergodiac.games.*`."""

from pathlib import Path
from typing import Any, override

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

GAMES = ("kuhn_poker", "sealed_bid", "take_stones")


class Games(BuildHookInterface[Any]):
    """Add the games, from the source archive or from the repository."""

    @override
    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        """Name each file and its place. An installation for development needs the same ones."""
        root = Path(self.root)
        folder = root / "examples"
        if not folder.is_dir():
            folder = root.parents[1] / "examples"
        games = {str(folder / f"{name}.py"): f"ergodiac/games/{name}.py" for name in GAMES}
        build_data["force_include"].update(games)
        build_data["force_include_editable"].update(games)
