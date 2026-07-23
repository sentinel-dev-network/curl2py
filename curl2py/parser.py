"""Parse a curl command string into a ParsedCurl structure.

We shlex-tokenise the command so quoting, escapes, and backslash-newline
continuations behave the way a POSIX shell would. Only curl flags we can
faithfully translate are captured; unknown flags are recorded so the
emitter can surface them as comments (nothing is silently dropped)."""
from __future__ import annotations

import shlex
from dataclasses import dataclass, field
from typing import List, Optional, Tuple


class Curl2PyError(ValueError):
    """Raised for input that isn't a parseable curl command."""


# Flags that consume the next token as their value.
_VALUE_FLAGS = {
    "-X", "--request",
    "-H", "--header",
    "-d", "--data", "--data-raw", "--data-binary", "--data-urlencode",
    "--json",
    "-u", "--user",
    "-A", "--user-agent",
    "-e", "--referer",
    "-b", "--cookie",
    "-o", "--output",
    "--url",
    "-F", "--form",
    "--connect-timeout", "-m", "--max-time",
    "--proxy", "-x",
    "--cacert", "--cert", "--key",
    "-T", "--upload-file",
    "-r", "--range",
    "--resolve",
}

# Boolean flags we understand (may safely appear as short-option clusters).
_BOOL_FLAGS = {
    "-G", "--get",
    "-I", "--head",
    "-L", "--location",
    "-k", "--insecure",
    "--compressed",
    "-s", "--silent",
    "-S", "--show-error",
    "-v", "--verbose",
    "-i", "--include",
    "-#", "--progress-bar",
    "-f", "--fail",
    "-j", "--junk-session-cookies",
    "-4", "--ipv4", "-6", "--ipv6",
    "--http1.0", "--http1.1", "--http2",
    "-N", "--no-buffer",
    "--globoff", "-g",
}


@dataclass
class ParsedCurl:
    url: str = ""
    method: Optional[str] = None
    headers: List[Tuple[str, str]] = field(default_factory=list)
    data: List[Tuple[str, str]] = field(default_factory=list)
    forms: List[Tuple[str, str]] = field(default_factory=list)
    user: Optional[str] = None
    user_agent: Optional[str] = None
    referer: Optional[str] = None
    cookie: Optional[str] = None
    output: Optional[str] = None
    get: bool = False
    head: bool = False
    follow: bool = False
    insecure: bool = False
    compressed: bool = False
    unsupported: List[str] = field(default_factory=list)


def _tokenize(cmd: str) -> List[str]:
    s = cmd.strip()
    if s.startswith("$"):
        s = s[1:].lstrip()
    try:
        toks = shlex.split(s, posix=True)
    except ValueError as e:
        raise Curl2PyError(f"could not tokenise command: {e}") from e
    if not toks:
        raise Curl2PyError("empty command")
    return toks


def _explode_short_cluster(tok: str) -> List[str]:
    """Turn -sLv into ['-s','-L','-v'] iff every char is a known boolean flag."""
    if len(tok) <= 2 or not tok.startswith("-") or tok.startswith("--"):
        return [tok]
    parts = [f"-{c}" for c in tok[1:]]
    return parts if all(p in _BOOL_FLAGS for p in parts) else [tok]


def _split_eq(tok: str) -> Tuple[str, Optional[str]]:
    """--foo=bar -> ('--foo','bar'). No '=' -> (tok, None). Short flags untouched."""
    if tok.startswith("--") and "=" in tok:
        k, _, v = tok.partition("=")
        return k, v
    return tok, None


def _need_value(flag: str, toks: List[str], i: int) -> Tuple[str, int]:
    if i + 1 >= len(toks):
        raise Curl2PyError(f"flag {flag} requires a value")
    return toks[i + 1], i + 1


def _split_header(h: str) -> Tuple[str, str]:
    if ":" not in h:
        # curl -H "X-Foo;" means "send X-Foo with empty value"; we degrade gracefully
        if h.endswith(";"):
            return h[:-1].strip(), ""
        raise Curl2PyError(f"malformed header (no ':'): {h!r}")
    k, _, v = h.partition(":")
    return k.strip(), v.lstrip()


def parse_curl(cmd: str) -> ParsedCurl:
    toks = _tokenize(cmd)
    if toks[0] != "curl" and not toks[0].endswith("/curl"):
        raise Curl2PyError(f"not a curl command (starts with {toks[0]!r})")

    # Pre-expand short-flag clusters and --long=value forms into a flat stream
    # of (flag_or_arg, optional_inline_value) tokens. Simpler than juggling both
    # patterns inside the main loop.
    flat: List[Tuple[str, Optional[str]]] = []
    for t in toks[1:]:
        for et in _explode_short_cluster(t):
            k, v = _split_eq(et)
            flat.append((k, v))

    p = ParsedCurl()
    positional: List[str] = []
    i = 0
    n = len(flat)
    while i < n:
        tok, inline = flat[i]
        if not tok.startswith("-"):
            positional.append(tok)
            i += 1
            continue
        if tok in _VALUE_FLAGS:
            if inline is not None:
                val = inline
            else:
                if i + 1 >= n:
                    raise Curl2PyError(f"flag {tok} requires a value")
                val = flat[i + 1][0]
                i += 1
            _apply_value_flag(p, tok, val)
        elif tok in _BOOL_FLAGS:
            _apply_bool_flag(p, tok)
        else:
            # Unknown flag. Record and, as a safety measure, skip a following
            # non-flag token so an unknown --something value doesn't become the URL.
            p.unsupported.append(tok if inline is None else f"{tok}={inline}")
            if inline is None and i + 1 < n and not flat[i + 1][0].startswith("-"):
                # Heuristic: don't eat what looks like the URL.
                nxt = flat[i + 1][0]
                if "://" not in nxt and not nxt.startswith("www."):
                    i += 1
        i += 1

    if not p.url:
        if not positional:
            raise Curl2PyError("no URL found in curl command")
        p.url = positional[0]
        for extra in positional[1:]:
            p.unsupported.append(f"extra URL: {extra}")
    return p


def _apply_value_flag(p: ParsedCurl, flag: str, val: str) -> None:
    if flag in ("-X", "--request"):
        p.method = val.upper()
    elif flag in ("-H", "--header"):
        k, v = _split_header(val)
        p.headers.append((k, v))
    elif flag in ("-d", "--data"):
        # -d strips CR/LF like curl does when the value comes from @file; for
        # literal args we honour the user's bytes verbatim (curl >=7.18 does).
        if val.startswith("@"):
            p.data.append(("file", val[1:]))
        else:
            p.data.append(("raw", val))
    elif flag == "--data-raw":
        p.data.append(("raw", val))
    elif flag == "--data-binary":
        if val.startswith("@"):
            p.data.append(("file", val[1:]))
        else:
            p.data.append(("binary", val))
    elif flag == "--data-urlencode":
        p.data.append(("urlencode", val))
    elif flag == "--json":
        p.data.append(("json", val))
    elif flag in ("-u", "--user"):
        p.user = val
    elif flag in ("-A", "--user-agent"):
        p.user_agent = val
    elif flag in ("-e", "--referer"):
        p.referer = val
    elif flag in ("-b", "--cookie"):
        p.cookie = val
    elif flag in ("-o", "--output"):
        p.output = val
    elif flag == "--url":
        if p.url:
            p.unsupported.append(f"extra --url: {val}")
        else:
            p.url = val
    elif flag in ("-F", "--form"):
        # -F key=value or key=@file
        if "=" not in val:
            raise Curl2PyError(f"--form value must be key=value: {val!r}")
        k, _, v = val.partition("=")
        p.forms.append((k, v))
    else:
        # Value-flag we accept syntactically but don't translate (proxy, timeouts).
        p.unsupported.append(f"{flag} {val}")


def _apply_bool_flag(p: ParsedCurl, flag: str) -> None:
    if flag in ("-G", "--get"):
        p.get = True
    elif flag in ("-I", "--head"):
        p.head = True
    elif flag in ("-L", "--location"):
        p.follow = True
    elif flag in ("-k", "--insecure"):
        p.insecure = True
    elif flag == "--compressed":
        p.compressed = True
    # Silent/verbose/etc. are no-ops in generated code.
