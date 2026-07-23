"""Round-trip: exec the generated urllib code against a real local HTTP server
and confirm the observed request matches the curl semantics."""
import base64
import json

import pytest

from curl2py import convert


def _run(src, extra_globals=None):
    g = {"__name__": "__generated__"}
    if extra_globals:
        g.update(extra_globals)
    exec(compile(src, "<generated>", "exec"), g)
    return g


def test_get_reaches_server(http_server, captured):
    _run(convert(f"curl {http_server}/hello"))
    assert len(captured) == 1
    assert captured[0]["method"] == "GET"
    assert captured[0]["path"] == "/hello"


def test_post_form_body_arrives(http_server, captured):
    src = convert(f"curl -X POST {http_server}/f -d 'a=1&b=two'")
    _run(src)
    r = captured[0]
    assert r["method"] == "POST"
    assert r["body"] == b"a=1&b=two"
    assert r["headers"].get("content-type") == "application/x-www-form-urlencoded"


def test_json_body_arrives_and_content_type_set(http_server, captured):
    src = convert(f'curl {http_server}/j --json \'{{"a":1,"b":[2,3]}}\'')
    _run(src)
    r = captured[0]
    assert r["method"] == "POST"
    assert json.loads(r["body"]) == {"a": 1, "b": [2, 3]}
    assert r["headers"].get("content-type") == "application/json"


def test_get_moves_data_into_query(http_server, captured):
    src = convert(f"curl -G {http_server}/s -d 'q=hello world' -d 'p=1'")
    _run(src)
    r = captured[0]
    assert r["method"] == "GET"
    assert r["query"] == {"q": ["hello world"], "p": ["1"]}
    assert r["body"] == b""


def test_headers_reach_server(http_server, captured):
    src = convert(
        f'curl {http_server}/h -H "X-Custom: v1" -H "X-Other: v2"'
    )
    _run(src)
    r = captured[0]
    assert r["headers"].get("x-custom") == "v1"
    assert r["headers"].get("x-other") == "v2"


def test_basic_auth_header_matches_base64(http_server, captured):
    _run(convert(f"curl -u alice:secret {http_server}/a"))
    expected = "Basic " + base64.b64encode(b"alice:secret").decode()
    assert captured[0]["headers"].get("authorization") == expected


def test_cookie_flag_becomes_cookie_header(http_server, captured):
    _run(convert(f"curl -b 'sid=abc; k=v' {http_server}/c"))
    assert captured[0]["headers"].get("cookie") == "sid=abc; k=v"


def test_user_agent_flag_sets_header(http_server, captured):
    _run(convert(f"curl -A 'Sentinel/1.0' {http_server}/u"))
    assert captured[0]["headers"].get("user-agent") == "Sentinel/1.0"


def test_head_request(http_server, captured):
    _run(convert(f"curl -I {http_server}/h"))
    assert captured[0]["method"] == "HEAD"
    assert captured[0]["body"] == b""


def test_method_override_is_honored(http_server, captured):
    _run(convert(f"curl -X PUT {http_server}/x -d 'raw=bytes'"))
    assert captured[0]["method"] == "PUT"
    assert captured[0]["body"] == b"raw=bytes"


def test_data_urlencode_escapes_value(http_server, captured):
    src = convert(
        f"curl -X POST {http_server}/u --data-urlencode 'q=a b&c'"
    )
    _run(src)
    # value must be percent-encoded in the body
    assert captured[0]["body"] == b"q=a%20b%26c"


def test_multipart_form_reaches_server(http_server, captured):
    src = convert(f"curl {http_server}/m -F 'name=alice' -F 'role=admin'")
    _run(src)
    r = captured[0]
    ctype = r["headers"].get("content-type", "")
    assert ctype.startswith("multipart/form-data; boundary=")
    body = r["body"].decode("latin-1")
    assert 'name="name"' in body and "alice" in body
    assert 'name="role"' in body and "admin" in body


def test_output_flag_writes_file(http_server, captured, tmp_path):
    out = tmp_path / "resp.bin"
    src = convert(f"curl {http_server}/o -o {out}")
    _run(src)
    assert out.exists() and out.read_bytes()  # server always returns JSON body
