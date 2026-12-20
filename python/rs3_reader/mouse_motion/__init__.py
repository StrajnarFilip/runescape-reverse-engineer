"""Personal desktop cursor motion. Importing this package sends no input."""

from functools import lru_cache

from .model import DEFAULT_MODEL, MotionModel, Point
from .windows import MovementCancelledError, play

__all__ = ["MotionModel", "MovementCancelledError", "Point", "move_to"]


@lru_cache(maxsize=1)
def _load_model(modified_ns):
    return MotionModel.load()


def move_to(x: int, y: int) -> None:
    """Move to a physical Windows screen pixel and verify arrival without clicking.

    Moving the mouse, holding a mouse button or pressing Escape cancels playback.
    """
    if type(x) is not int or type(y) is not int:
        raise TypeError("Expected integer screen coordinates")
    try:
        model = _load_model(DEFAULT_MODEL.stat().st_mtime_ns)
    except FileNotFoundError as error:
        raise FileNotFoundError(
            "Train first with python -m rs3_reader.mouse_motion.train <recordings>"
        ) from error
    play(model, (x, y))
