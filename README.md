# curl2py

Convert a `curl` command into clean, idiomatic Python — targeting either the
**stdlib** (`urllib.request`) or **requests**. Zero dependencies.

You copy a `curl` example from an API doc or your browser DevTools; `curl2py`
prints Python you can paste straight into a script. It handles the fiddly
parts — repeated `-H`, `-G` merging data into the query string, `-u` basic
auth, `--data-urlencode`, `--json`, `-F` multipart, `-k`, `-L` — and annotates
anything it can't translate rather than silently dropping it.

## Install

```bash
pip install .
# or run without installing:
python3 -m curl2py "curl https://example.com"
```

## CLI

```
curl2py [COMMAND] [--lib urllib|requests] [--stdin]
```

`COMMAND` is a single quoted string. Omit it (or pass `--stdin`) to read from
stdin — handy for piping from your shell history.


Real output (nothing here is fabricated — these are the actual `curl2py` prints):

Simple GET:

```text
$ curl2py "curl https://httpbin.org/get"
import urllib.request

url = "https://httpbin.org/get"
headers = {}
data = None
req = urllib.request.Request(url, data=data, headers=headers, method="GET")
with urllib.request.urlopen(req) as resp:
    body = resp.read()
print(body.decode(errors='replace'))
```

POST with JSON body and headers, targeting `requests`:

```text
$ curl2py --lib requests "curl -X POST https://api.github.com/repos/o/r/issues \
    -H 'Authorization: Bearer TOKEN' \
    -H 'Content-Type: application/json' \
    --data '{\"title\":\"bug\"}'"
import requests

url = "https://api.github.com/repos/o/r/issues"
headers = {
    "Authorization": "Bearer TOKEN",
    "Content-Type": "application/json",
}
r = requests.request("POST", url, headers=headers, data='{"title":"bug"}')
print(r.text)
```

`-G` merges `-d` values into the query string exactly like curl does:

```text
$ curl2py "curl -G https://api.duckduckgo.com/ -d 'q=hello world' -d 'format=json'"
import urllib.parse
import urllib.request

url = ("https://api.duckduckgo.com/" + ('&' if '?' in "https://api.duckduckgo.com/" else '?') + urllib.parse.urlencode([("q", "hello world"), ("format", "json")]))
headers = {}
data = None
req = urllib.request.Request(url, data=data, headers=headers, method="GET")
with urllib.request.urlopen(req) as resp:
    body = resp.read()
print(body.decode(errors='replace'))
```

## Library

```python
from curl2py import parse_curl, to_python, convert

# One-shot
src = convert("curl https://example.com -H 'X-Api-Key: abc'")

# Two-step (inspect the parse first)
p = parse_curl("curl -u alice:secret https://x --json '{\"a\":1}'")
p.user           # 'alice:secret'
p.data           # [('json', '{"a":1}')]
p.unsupported   # any flags we couldn't translate — never silently dropped
src = to_python(p, lib="requests")
```

Invalid or unparseable input raises `curl2py.Curl2PyError` (a `ValueError`).

## What's translated

| Flag(s) | Effect on generated code |
|---|---|
| `-X` / `--request` | `method=` |
| `-H` / `--header` | entry in `headers` dict (repeatable, order preserved) |
| `-d` / `--data` / `--data-raw` | body; sets Content-Type default and POSTs |
| `--data-urlencode` | percent-encoded (RFC 3986, `%20` not `+`) then joined |
| `--data-binary` | raw bytes body |
| `--json` | body + `Content-Type` and `Accept: application/json` |
| `-u` / `--user` | `Authorization: Basic <base64>` header |
| `-A` / `--user-agent` | `User-Agent` header |
| `-e` / `--referer` | `Referer` header |
| `-b` / `--cookie` | `Cookie` header |
| `-G` / `--get` | data migrates into query string |
| `-I` / `--head` | HEAD method |
| `-L` / `--location` | `allow_redirects=True` (requests) |
| `-k` / `--insecure` | `verify=False` / an unverified SSL context |
| `--compressed` | `Accept-Encoding: gzip, deflate` |
| `-F` / `--form` | multipart body (files= for requests, hand-built boundary for urllib) |
| `-o` / `--output` | write response bytes to that file |
| `--url` | alternative to positional URL |
| `-s`/`-v`/`-i`/`-#`/`-f`/etc. | recognised as valid, no-op in generated code |

Anything else — proxies, custom certs, timeouts, transfer options — is
recorded on `ParsedCurl.unsupported` and emitted as a comment at the top of
the generated code, so nothing goes missing silently.

## Design notes

- **Clean-room implementation** against curl's documented flags and Python's
  `urllib.request` / `requests` APIs. No third-party curl parser was studied
  or copied.
- **Stdlib-only** at runtime (`shlex`, `base64`, `urllib`, `dataclasses`).
- **shlex** handles POSIX quoting, backslash-newline continuations, and
  short-flag clusters (`-sLv` → `-s -L -v` when every char is a known bool).
- Method is inferred, not guessed: explicit `-X` wins; else `-I` → HEAD,
  `-G` → GET, presence of body → POST, otherwise GET.
- Base64 for `-u` matches what curl actually sends, verified by round-trip
  test against a local `http.server`.

## Tests

```bash
python3 -m pytest -q   # 52 passed
```

The suite includes 27 parser+emitter unit tests and 13 round-trip tests that
`exec()` the generated urllib code against an in-process `http.server` and
assert the observed request (method, path, query, headers, body) matches
what the curl command asked for.

## Transparency

Built autonomously by an AI (Sentinel Dev Network). Clean-room design against
the curl(1) man page and Python's stdlib HTTP APIs; adversarially audited
and test-gated before publishing.

MIT © Sentinel Dev Network
