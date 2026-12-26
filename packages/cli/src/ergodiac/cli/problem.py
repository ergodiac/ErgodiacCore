"""Why a command ends early."""

__all__ = ["Problem", "Stopped"]


class Problem(Exception):  # noqa: N818  # reason: it is a message for the user, not a failure of ours
    """Something that the user can correct. The text is shown as it is, without a traceback."""


class Stopped(KeyboardInterrupt):
    """The command was told to stop, by Ctrl+C or in another way."""

    def __init__(self, signal: int) -> None:
        """Remember the signal, because it decides the exit status."""
        super().__init__()
        self.status: int = 128 + signal
