"""What the user of a command must correct."""

__all__ = ["Problem"]


class Problem(Exception):  # noqa: N818  # reason: it is a message for the user, not a failure of ours
    """Something that the user can correct. The text is shown as it is, without a traceback."""
