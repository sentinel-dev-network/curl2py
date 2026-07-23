from .parser import parse_curl
from .emit import to_python


def convert(cmd: str, lib: str = "urllib") -> str:
    """One-shot: curl string -> Python source string."""
    return to_python(parse_curl(cmd), lib=lib)
