"""curl2py — convert a curl command into clean Python (urllib or requests) code.

Public API:
    parse_curl(cmd)     -> ParsedCurl
    to_python(p, lib)   -> str  (lib in {"urllib", "requests"})
    convert(cmd, lib)   -> str  (parse + emit in one call)

Stdlib only. Clean-room implementation against curl(1)'s documented flags.
"""
from .parser import ParsedCurl, parse_curl, Curl2PyError
from .emit import to_python
from .convert import convert

__all__ = [
    "ParsedCurl",
    "parse_curl",
    "to_python",
    "convert",
    "Curl2PyError",
]
__version__ = "0.1.0"
