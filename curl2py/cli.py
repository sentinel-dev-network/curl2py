"""curl2py CLI."""
from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from .convert import convert
from .parser import Curl2PyError


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="curl2py",
        description="Convert a curl command into Python (urllib or requests).",
    )
    ap.add_argument(
        "command",
        nargs="?",
        help="the curl command as a single quoted string. Omit to read from stdin.",
    )
    ap.add_argument(
        "--lib",
        choices=("urllib", "requests"),
        default="urllib",
        help="target library (default: urllib, stdlib only)",
    )
    ap.add_argument(
        "--stdin",
        action="store_true",
        help="force reading the curl command from stdin",
    )
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    ap = _build_parser()
    args = ap.parse_args(argv)
    if args.stdin or args.command is None:
        cmd = sys.stdin.read()
    else:
        cmd = args.command
    if not cmd.strip():
        print("curl2py: no command given", file=sys.stderr)
        return 2
    try:
        code = convert(cmd, lib=args.lib)
    except Curl2PyError as e:
        print(f"curl2py: {e}", file=sys.stderr)
        return 2
    sys.stdout.write(code)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
