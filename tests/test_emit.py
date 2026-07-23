"""Emit unit tests — the emitted code must be valid Python and correct."""
import pytest

from curl2py import convert, parse_curl, to_python, Curl2PyError


def _compiles(src):
    compile(src, "<generated>", "exec")
    return True


def test_urllib_get_compiles():
    assert _compiles(convert("curl https://example.com"))


def test_requests_get_compiles():
    assert _compiles(convert("curl https://example.com", lib="requests"))


def test_json_body_gets_content_type():
    src = convert('curl https://x --json \'{"a":1}\'')
    assert 'Content-Type' in src and 'application/json' in src


def test_data_infers_post():
    src = convert("curl https://x -d 'k=v'")
    assert '"POST"' in src


def test_head_flag_sets_head_method():
    src = convert("curl -I https://x")
    assert '"HEAD"' in src


def test_basic_auth_base64_correct():
    src = convert("curl -u alice:secret https://x")
    # base64("alice:secret") == "YWxpY2U6c2VjcmV0"
    assert "YWxpY2U6c2VjcmV0" in src
    assert "Authorization" in src


def test_get_moves_data_to_query_string():
    src = convert("curl -G https://x -d 'q=hello world' -d 'p=1'")
    assert 'urlencode' in src
    assert '"q"' in src and '"hello world"' in src
    assert 'data = None' in src


def test_lib_rejects_unknown_value():
    with pytest.raises(Curl2PyError):
        to_python(parse_curl("curl https://x"), lib="httpx")


def test_generated_json_body_reparses():
    src = convert('curl https://x --json \'{"a": 1, "b": [true, null]}\'')
    # emitted code re-parses through json.loads to validate the payload
    assert "json.loads" in src


def test_requests_verify_false_on_insecure():
    src = convert("curl -k https://x", lib="requests")
    assert "verify=False" in src


def test_urllib_ssl_context_on_insecure():
    src = convert("curl -k https://x")
    assert "ssl.CERT_NONE" in src


def test_unsupported_flags_annotated_in_comment():
    src = convert("curl --nope-thing https://x")
    assert "NOTE: the following curl flags were not translated" in src


def test_multipart_generates_files_kwarg():
    src = convert("curl -F 'a=1' https://x", lib="requests")
    assert "files=" in src


def test_multipart_urllib_builds_boundary():
    src = convert("curl -F 'a=1' https://x")
    assert "multipart/form-data" in src
    assert "boundary" in src


def test_url_with_existing_query_and_get_joins_with_ampersand():
    src = convert("curl -G 'https://x?existing=1' -d 'q=2'")
    # url expression should include the '?' vs '&' join logic
    assert "'&' if '?' in" in src


def test_cookie_header_emitted():
    src = convert("curl -b 'sid=abc; other=1' https://x")
    assert "Cookie" in src and "sid=abc" in src
