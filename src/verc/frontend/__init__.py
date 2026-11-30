"""Source parsing and supported-subset validation."""

from ..program.model import Program
from .parser import Unsupported, parse_source
from .validation import validate_program

__all__ = ["Unsupported", "parse_program"]


def parse_program(source: str, filename: str, entry: str) -> Program:
    # Parsing preserves coordinates. Validation attaches types and sizes to the same nodes.
    tree = parse_source(source, filename)
    return validate_program(tree, filename, entry)
