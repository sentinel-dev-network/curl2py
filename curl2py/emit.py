"""Emit Python source code from a ParsedCurl.

Two backends: ``urllib`` (stdlib only) and ``requests`` (third-party).
The generated code is designed to be pasted into a project or exec()'d in a
test: it prints the response body to stdout.
"""
from __future__ import annotations

import base64
import json
from typing import List, Optional, Tuple

from .parser import ParsedCurl, Curl2PyError


def to_python(p: ParsedCurl, lib: str = "urllib") -> str:
    lib = lib.lower()
    if lib not in ("urllib", "requests"):
        raise Curl2PyError(f"lib must be 'urllib' or 'requests', got {lib!r}")
    method = _infer_method(p)
    headers = _collect_headers(p, method)
    body_expr, body_kind, extra_imports = _body_expression(p, lib, headers)
    url_expr, needs_urlparse = _final_url(p, body_kind)

    if lib == "urllib":
        return _emit_urllib(p, method, headers, url_expr, body_expr, body_kind,
                            needs_urlparse, extra_imports)
    return _emit_requests(p, method, headers, url_expr, body_expr, body_kind,
                          needs_urlparse, extra_imports)


def _infer_method(p: ParsedCurl) -> str:
    if p.method:
        return p.method
    if p.head:
        return "HEAD"
    if p.get:
        return "GET"
    if p.data or p.forms:
        return "POST"
    return "GET"


def _collect_headers(p: ParsedCurl, method: str) -> List[Tuple[str, str]]:
    hs: List[Tuple[str, str]] = list(p.headers)
    lower = {k.lower() for k, _ in hs}

    if p.user_agent and "user-agent" not in lower:
        hs.append(("User-Agent", p.user_agent))
        lower.add("user-agent")
    if p.referer and "referer" not in lower:
        hs.append(("Referer", p.referer))
        lower.add("referer")
    if p.cookie and "cookie" not in lower:
        hs.append(("Cookie", p.cookie))
        lower.add("cookie")
    if p.compressed and "accept-encoding" not in lower:
        hs.append(("Accept-Encoding", "gzip, deflate"))
        lower.add("accept-encoding")
    if p.user and "authorization" not in lower:
        token = base64.b64encode(p.user.encode()).decode()
        hs.append(("Authorization", f"Basic {token}"))
        lower.add("authorization")

    # --json implies Content-Type + Accept application/json.
    has_json_body = any(k == "json" for k, _ in p.data)
    if has_json_body:
        if "content-type" not in lower:
            hs.append(("Content-Type", "application/json"))
            lower.add("content-type")
        if "accept" not in lower:
            hs.append(("Accept", "application/json"))
            lower.add("accept")

    # -d / --data-urlencode without an explicit Content-Type gets curl's default
    # of application/x-www-form-urlencoded (except in -G mode where the data
    # migrates to the query string and no body is sent).
    if not p.get and any(k in ("raw", "urlencode") for k, _ in p.data):
        if "content-type" not in lower:
            hs.append(("Content-Type", "application/x-www-form-urlencoded"))
    return hs


def _body_expression(p: ParsedCurl, lib: str,
                     headers: List[Tuple[str, str]]):
    """Return (expr_code, kind, extra_imports).

    kind is one of: 'none', 'form', 'json', 'raw', 'file', 'binary', 'multipart'.
    expr_code is a Python expression producing the body (or None)."""
    if p.get or p.head:
        return "None", "none", set()
    if p.forms:
        # Multipart: emit a dict expression; the caller wires it to files=.
        items = ", ".join(f"({_pyrepr(k)}, {_pyrepr(v)})" for k, v in p.forms)
        return f"[{items}]", "multipart", set()
    if not p.data:
        return "None", "none", set()

    kinds = {k for k, _ in p.data}
    imports: set = set()

    # A --json entry always wins (curl also treats it as body-setting).
    if "json" in kinds:
        # Concatenate --json chunks (curl allows repetition).
        merged = "".join(v for k, v in p.data if k == "json")
        return _pyrepr(merged), "json", imports

    # If every data entry is a file (@file) and there's exactly one, read it raw.
    if kinds == {"file"} and len(p.data) == 1:
        path = p.data[0][1]
        return f"open({_pyrepr(path)}, 'rb').read()", "file", imports

    # --data-binary single literal → bytes literal.
    if kinds == {"binary"} and len(p.data) == 1:
        return f"{_pyrepr(p.data[0][1])}.encode()", "binary", imports

    # Otherwise combine everything into a urlencoded string.
    parts: List[str] = []
    if "urlencode" in kinds:
        imports.add("urllib.parse")
    for k, v in p.data:
        if k == "urlencode":
            if "=" in v:
                key, _, val = v.partition("=")
                parts.append(
                    f"{_pyrepr(key)} + '=' + urllib.parse.quote({_pyrepr(val)}, safe='')"
                )
            else:
                # bare value: entire string is urlencoded
                parts.append(f"urllib.parse.quote({_pyrepr(v)}, safe='')")
        elif k == "raw":
            parts.append(_pyrepr(v))
        elif k == "file":
            parts.append(f"open({_pyrepr(v)}, 'r').read().replace('\\n','').replace('\\r','')")
        elif k == "binary":
            parts.append(_pyrepr(v))
    body_expr = " + '&' + ".join(parts) if len(parts) > 1 else parts[0]
    return body_expr, "form", imports


def _final_url(p: ParsedCurl, body_kind: str):
    """Return (url_expression, needs_urlparse_import).

    With -G, url-encoded data migrates into the query string.
    """
    if not p.get or not p.data:
        return _pyrepr(p.url), False
    # Build a query string from data entries, respecting urlencode kind.
    kv_pairs: List[str] = []
    for k, v in p.data:
        if k == "urlencode":
            if "=" in v:
                key, _, val = v.partition("=")
                kv_pairs.append(
                    f"({_pyrepr(key)}, {_pyrepr(val)})"
                )
            else:
                kv_pairs.append(f"({_pyrepr(v)}, '')")
        elif k in ("raw", "binary"):
            # Curl -G with -d "a=1&b=2" splits on & then percent-encodes each pair.
            for chunk in v.split("&"):
                if "=" in chunk:
                    key, _, val = chunk.partition("=")
                    kv_pairs.append(f"({_pyrepr(key)}, {_pyrepr(val)})")
                else:
                    kv_pairs.append(f"({_pyrepr(chunk)}, '')")
        elif k == "json":
            # -G with --json is unusual; keep original url and note it.
            return _pyrepr(p.url), False
    joined = ", ".join(kv_pairs)
    expr = (
        f"({_pyrepr(p.url)}"
        f" + ('&' if '?' in {_pyrepr(p.url)} else '?')"
        f" + urllib.parse.urlencode([{joined}]))"
    )
    return expr, True


def _pyrepr(s) -> str:
    """repr with a preference for double-quoted strings for readability."""
    r = repr(s)
    # repr() picks single quotes unless the string contains a single quote and
    # no double quote; flip to double when safe for a cleaner look.
    if r.startswith("'") and '"' not in s and "\\" not in r:
        r = '"' + r[1:-1] + '"'
    return r


def _fmt_headers(headers: List[Tuple[str, str]], indent: str = "    ") -> str:
    if not headers:
        return "{}"
    lines = ["{"]
    for k, v in headers:
        lines.append(f"{indent}    {_pyrepr(k)}: {_pyrepr(v)},")
    lines.append(f"{indent}}}")
    return "\n".join(lines)


def _fmt_unsupported(p: ParsedCurl) -> str:
    if not p.unsupported:
        return ""
    lines = ["# NOTE: the following curl flags were not translated:"]
    for u in p.unsupported:
        lines.append(f"#   {u}")
    return "\n".join(lines) + "\n"


def _emit_urllib(p, method, headers, url_expr, body_expr, body_kind,
                 needs_urlparse, extra_imports):
    imports = {"urllib.request"}
    if needs_urlparse:
        imports.add("urllib.parse")
    imports |= extra_imports
    if body_kind == "json":
        imports.add("json")
    if p.insecure:
        imports.add("ssl")
    if body_kind == "multipart":
        imports.add("uuid")
    import_lines = "\n".join(f"import {m}" for m in sorted(imports))

    lines = [_fmt_unsupported(p).rstrip("\n"), import_lines, ""] if _fmt_unsupported(p) \
        else [import_lines, ""]
    lines.append(f"url = {url_expr}")
    lines.append(f"headers = {_fmt_headers(headers, indent='')}")

    if body_kind == "none":
        lines.append("data = None")
    elif body_kind == "json":
        lines.append(f"data = json.dumps(json.loads({body_expr})).encode()")
    elif body_kind in ("form", "raw"):
        lines.append(f"data = ({body_expr}).encode()")
    elif body_kind == "binary":
        lines.append(f"data = {body_expr}")
    elif body_kind == "file":
        lines.append(f"data = {body_expr}")
    elif body_kind == "multipart":
        lines.extend(_multipart_urllib_lines(body_expr))
    lines.append(f"req = urllib.request.Request(url, data=data, headers=headers, method={_pyrepr(method)})")
    if p.insecure:
        lines.append("ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE")
        lines.append("with urllib.request.urlopen(req, context=ctx) as resp:")
    else:
        lines.append("with urllib.request.urlopen(req) as resp:")
    lines.append("    body = resp.read()")
    if p.output:
        lines.append(f"open({_pyrepr(p.output)}, 'wb').write(body)")
    else:
        lines.append("print(body.decode(errors='replace'))")
    return "\n".join(_dedup_blank(lines)) + "\n"


def _emit_requests(p, method, headers, url_expr, body_expr, body_kind,
                   needs_urlparse, extra_imports):
    imports = {"requests"}
    if needs_urlparse:
        imports.add("urllib.parse")
    if body_kind == "json":
        imports.add("json")
    imports |= extra_imports
    import_lines = "\n".join(f"import {m}" for m in sorted(imports))

    lines = [_fmt_unsupported(p).rstrip("\n"), import_lines, ""] if _fmt_unsupported(p) \
        else [import_lines, ""]
    lines.append(f"url = {url_expr}")
    lines.append(f"headers = {_fmt_headers(headers, indent='')}")

    call_kwargs = ["headers=headers"]
    if body_kind == "json":
        call_kwargs.append(f"json=json.loads({body_expr})")
    elif body_kind in ("form", "raw", "binary", "file"):
        call_kwargs.append(f"data={body_expr}")
    elif body_kind == "multipart":
        call_kwargs.append(f"files={body_expr}")

    if p.follow:
        call_kwargs.append("allow_redirects=True")
    if p.insecure:
        call_kwargs.append("verify=False")

    lines.append(
        f"r = requests.request({_pyrepr(method)}, url, {', '.join(call_kwargs)})"
    )
    if p.output:
        lines.append(f"open({_pyrepr(p.output)}, 'wb').write(r.content)")
    else:
        lines.append("print(r.text)")
    return "\n".join(_dedup_blank(lines)) + "\n"


def _multipart_urllib_lines(body_expr: str) -> List[str]:
    """Emit lines that build a multipart/form-data body for urllib.

    body_expr is a list-of-tuples literal like [("k","v"), ("f","@path")].
    """
    return [
        f"_fields = {body_expr}",
        "boundary = uuid.uuid4().hex",
        "def _build_multipart(fields, boundary):",
        "    lines = []",
        "    for name, value in fields:",
        "        lines.append(('--' + boundary).encode())",
        "        if isinstance(value, str) and value.startswith('@'):",
        "            path = value[1:]",
        "            fname = path.rsplit('/', 1)[-1]",
        "            lines.append(('Content-Disposition: form-data; name=\"' + name + '\"; filename=\"' + fname + '\"').encode())",
        "            lines.append(b'Content-Type: application/octet-stream')",
        "            lines.append(b'')",
        "            with open(path, 'rb') as f: lines.append(f.read())",
        "        else:",
        "            lines.append(('Content-Disposition: form-data; name=\"' + name + '\"').encode())",
        "            lines.append(b'')",
        "            lines.append(value.encode() if isinstance(value, str) else value)",
        "    lines.append(('--' + boundary + '--').encode())",
        "    lines.append(b'')",
        "    return b'\\r\\n'.join(lines)",
        "data = _build_multipart(_fields, boundary)",
        "headers['Content-Type'] = 'multipart/form-data; boundary=' + boundary",
    ]


def _dedup_blank(lines: List[str]) -> List[str]:
    out: List[str] = []
    prev_blank = False
    for ln in lines:
        blank = (ln.strip() == "")
        if blank and prev_blank:
            continue
        out.append(ln)
        prev_blank = blank
    return out
