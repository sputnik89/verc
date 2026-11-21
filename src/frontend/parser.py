"""Parse supported C source into a pycparser AST."""

import re

from pycparser import CParser, c_ast
from pycparser.c_parser import ParseError


class Unsupported(ValueError):
    """The source uses a construct outside the modeled subset."""


def without_headers(source: str, filename: str) -> str:
    # Line splices and trigraphs can change where comments begin or end.
    if re.search(r"\\[ \t]*\r?\n|\?\?[=/'()!<>-]", source):
        raise Unsupported(f"{filename}: line splicing and C trigraphs are unsupported")
    # Match quoted literals as a whole so comment markers inside them stay intact.
    tokens = re.compile(r"""//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'""")
    # Replacing comments with spaces keeps source coordinates useful in traces.
    source = tokens.sub(
        lambda m: re.sub(r"[^\r\n]", " ", m[0]) if m[0].startswith("/") else m[0],
        source,
    )
    lines = source.splitlines(keepends=True)
    for index, line in enumerate(lines):
        # %: is C's alternate spelling of #, so it also starts a directive here.
        if line.lstrip().startswith(("#", "%:")):
            # Accept only the headers whose modeled names the verifier supplies.
            if not re.fullmatch(r"\s*#\s*include\s*<(?:stdlib|stddef)\.h>\s*", line):
                raise Unsupported(f"{filename}:{index + 1}: unsupported preprocessor directive")
            lines[index] = re.sub(r"[^\r\n]", " ", line)
    source = "".join(lines)
    previous = None
    for literal in tokens.finditer(source):
        if (previous is not None and previous[0].startswith('"') and literal[0].startswith('"')
                and source[previous.end():literal.start()].strip() in ("", "L", "u", "U", "u8")):
            # pycparser joins string spellings and can erase a hexadecimal escape boundary.
            line = source.count("\n", 0, literal.start()) + 1
            raise Unsupported(f"{filename}:{line}: concatenated string literals are unsupported")
        previous = literal
    return source


def parse_source(source: str, filename: str) -> c_ast.FileAST:
    try:
        return CParser().parse(without_headers(source, filename), filename=filename)
    except ParseError as error:
        # Report parser failures through the same interface as unsupported syntax.
        raise Unsupported(str(error)) from error
