"""Parser unit tests — assert we captured curl semantics exactly."""
import pytest

from curl2py import parse_curl, Curl2PyError


def test_bare_url_is_get():
    p = parse_curl("curl https://example.com")
    assert p.url == "https://example.com"
    assert p.method is None
    assert p.data == []
    assert p.headers == []


def test_short_flag_cluster_is_expanded():
    p = parse_curl("curl -sLv https://example.com")
    assert p.follow is True  # -L
    # -s / -v are recorded as understood booleans (no ops in output)
    assert p.url == "https://example.com"


def test_method_override():
    p = parse_curl("curl -X DELETE https://example.com/x")
    assert p.method == "DELETE"


def test_repeated_headers_preserved_in_order():
    p = parse_curl(
        'curl -H "A: 1" -H "B: 2" -H "A: 3" https://x'
    )
    assert p.headers == [("A", "1"), ("B", "2"), ("A", "3")]


def test_data_becomes_form_post():
    p = parse_curl("curl https://x -d 'a=1&b=2'")
    assert p.data == [("raw", "a=1&b=2")]
    # method not set; emitter will infer POST


def test_json_flag_captured_as_json_kind():
    p = parse_curl('curl https://x --json \'{"a":1}\'')
    assert ("json", '{"a":1}') in p.data


def test_get_with_data_stays_get_when_flag_set():
    p = parse_curl("curl -G https://x -d 'q=hello world'")
    assert p.get is True
    assert p.data == [("raw", "q=hello world")]


def test_user_agent_and_referer_and_cookie():
    p = parse_curl(
        "curl -A 'X/1.0' -e 'https://ref' -b 'sid=abc' https://x"
    )
    assert p.user_agent == "X/1.0"
    assert p.referer == "https://ref"
    assert p.cookie == "sid=abc"


def test_basic_auth_captured():
    p = parse_curl("curl -u alice:secret https://x")
    assert p.user == "alice:secret"


def test_data_at_file_recorded_as_file_kind():
    p = parse_curl("curl -d @body.json https://x")
    assert p.data == [("file", "body.json")]


def test_multiline_backslash_continuations():
    cmd = "curl -X POST https://x \\\n  -H 'A: 1' \\\n  -d 'k=v'"
    p = parse_curl(cmd)
    assert p.method == "POST"
    assert ("A", "1") in p.headers
    assert p.data == [("raw", "k=v")]


def test_long_equals_form():
    p = parse_curl("curl --request=PUT --header=X:1 https://x")
    assert p.method == "PUT"
    assert ("X", "1") in p.headers


def test_missing_url_raises():
    with pytest.raises(Curl2PyError):
        parse_curl("curl -X GET")


def test_not_a_curl_command_raises():
    with pytest.raises(Curl2PyError):
        parse_curl("wget https://x")


def test_empty_input_raises():
    with pytest.raises(Curl2PyError):
        parse_curl("   ")


def test_header_without_colon_raises():
    with pytest.raises(Curl2PyError):
        parse_curl('curl -H "no-colon" https://x')


def test_header_semicolon_form_empty_value():
    p = parse_curl('curl -H "X-Empty;" https://x')
    assert ("X-Empty", "") in p.headers


def test_dollar_prompt_stripped():
    p = parse_curl("$ curl https://x")
    assert p.url == "https://x"


def test_insecure_and_compressed_and_follow():
    p = parse_curl("curl -kL --compressed https://x")
    assert p.insecure and p.follow and p.compressed


def test_head_flag_sets_head():
    p = parse_curl("curl -I https://x")
    assert p.head is True


def test_unknown_flag_recorded_not_fatal():
    p = parse_curl("curl --no-such-flag https://x")
    assert any("--no-such-flag" in u for u in p.unsupported)
    assert p.url == "https://x"


def test_form_flag_recorded():
    p = parse_curl("curl -F 'name=alice' -F 'file=@a.txt' https://x")
    assert p.forms == [("name", "alice"), ("file", "@a.txt")]


def test_url_flag_alternative():
    p = parse_curl("curl --url https://x -X POST")
    assert p.url == "https://x"
    assert p.method == "POST"
