"""Exercise the CLI through Click and the Requests adapter, without network access."""

import gzip
import io
import os
import stat
from urllib.parse import parse_qsl, urlsplit
import warnings

from click.testing import CliRunner
import pytest
import requests
import urllib3

from uictlapi import cli


URL = "https://example.test/items"
MARKER = "canary-sensitive-marker"
METHODS = ("get", "post", "put", "delete", "head", "options", "patch")


def run(*args, expected=0):
    result = CliRunner().invoke(cli.cli, list(args))
    assert result.exit_code == expected, (result.exception, result.output)
    assert MARKER not in result.output
    assert "Traceback" not in result.output
    return result.output


@pytest.fixture
def http(monkeypatch):
    calls = []
    replies = []

    def send(adapter, request, **kwargs):
        calls.append((request, kwargs))
        item = replies.pop(0)
        if isinstance(item, Exception):
            raise item
        status, headers, body = item
        response = requests.Response()
        response.status_code = status
        response.request = request
        response.url = request.url
        response.connection = adapter
        response.headers = requests.structures.CaseInsensitiveDict(headers)
        response.raw = io.BytesIO(body) if isinstance(body, bytes) else body
        return response

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    return calls, replies


@pytest.mark.parametrize("method", METHODS)
def test_all_methods_use_https_and_common_options(http, method, tmp_path):
    calls, replies = http
    for option in (
        "--header-file",
        "--require-auth-host",
        "--deadline",
        "--max-response-bytes",
        "--no-allow-redirects",
        "--ca-bundle",
        "--status-only",
    ):
        assert option in run(method, "--help")
    run(method, "-H", f"X-Key:{MARKER}", "http://example.test/", expected=2)
    assert not calls
    ca = tmp_path / "test CA.pem"
    ca.touch()
    replies.append((200, {}, b"private"))
    assert run(method, "--ca-bundle", str(ca), "--status-only", URL).strip() == "200"
    assert calls[0][0].method == method.upper()
    assert calls[0][1]["verify"] == str(ca)


def test_plaintext_is_explicit(http):
    calls, replies = http
    replies.append((200, {}, b""))
    run("get", "--allow-insecure-http", "http://example.test/")
    assert len(calls) == 1


@pytest.mark.parametrize("status", [307, 308])
@pytest.mark.parametrize(
    "target",
    [
        "https://other.test/x",
        "//other.test/x",
        "http://example.test/x",
        "https://example.test:8443/x",
        "https://user:pass@example.test/x",
    ],
)
def test_redirect_cannot_forward_custom_header_or_body(http, status, target):
    calls, replies = http
    replies.append((status, {"Location": target}, b""))
    run("post", "-H", f"X-Key: {MARKER}", "-d", MARKER, URL, expected=2)
    assert len(calls) == 1


def test_same_origin_and_no_implicit_netrc(http, monkeypatch, tmp_path):
    calls, replies = http

    def forbidden(*args, **kwargs):
        pytest.fail("netrc lookup is not allowed")

    monkeypatch.setattr(requests.sessions, "get_netrc_auth", forbidden)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.test:3128")
    monkeypatch.setenv("NO_PROXY", "")
    monkeypatch.setenv("no_proxy", "")
    monkeypatch.delenv("https_proxy", raising=False)
    ca = tmp_path / "ca-bundle"
    ca.touch()
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(ca))
    headers = tmp_path / "headers"
    headers.write_text(f"X-Key: {MARKER}=a:b==\nX-Other=value:abc==\n")
    replies.extend(
        [(307, {"Location": "https://EXAMPLE.test:443/next"}, b""), (200, {}, b"done")]
    )
    run("post", "--header-file", str(headers), "-H", "X-Mode: a=b:c", "-d", "body", URL)
    assert len(calls) == 2
    for request, options in calls:
        assert request.headers["X-Key"] == MARKER + "=a:b=="
        assert request.headers["X-Other"] == "value:abc=="
        assert request.headers["X-Mode"] == "a=b:c"
        assert request.body == "body"
        assert request.headers.get("Authorization") is None
        assert options["proxies"]["https"] == "http://proxy.test:3128"
        assert options["verify"] == str(ca)


def test_redirect_disabled_returns_original_status(http):
    calls, replies = http
    replies.append((302, {"Location": "https://other.test/"}, b""))
    assert run("get", "--no-allow-redirects", "--status-only", URL).strip() == "302"
    assert len(calls) == 1


@pytest.mark.parametrize(
    "args",
    [
        ["--" + MARKER],
        [MARKER],
        ["get", URL, MARKER],
        ["get", "--" + MARKER, URL],
        ["get", "--timeout", MARKER, URL],
        ["get", "--ca-bundle", MARKER, URL],
        ["get", "--header-file", MARKER, URL],
        ["get", "-H", f"bad name: {MARKER}", URL],
        ["get", "-H", f"X-Key: a\n{MARKER}", URL],
        ["get", "-a", "@" + MARKER, URL],
        ["get", "-d", "@" + MARKER, URL],
        ["get", "-j", "@" + MARKER, URL],
        ["get", "--require-auth-host", URL],
        ["get", "-a", f"user:{MARKER}@other.test", URL],
        ["get", "-a", f"user:{MARKER}", "--require-auth-host", URL],
        ["post", "-j", "null", "-d", MARKER, URL],
        ["post", "-j", "{}", "-d", MARKER, URL],
        ["get", "--deadline", "nan", URL],
        ["get", "--max-response-bytes", "0", URL],
        *[["get", "-t", value, URL] for value in ("0", "-1", "nan", "inf")],
    ],
)
def test_preflight_has_no_diagnostic_leaks_or_requests(http, args):
    run(*args, expected=2)
    assert not http[0]


@pytest.mark.parametrize(
    "error",
    [
        requests.ConnectionError,
        requests.exceptions.SSLError,
        requests.Timeout,
        OSError,
    ],
)
def test_transport_errors_are_redacted(http, error):
    calls, replies = http
    replies.append(error(MARKER))
    assert "unknown" in run("post", "--status-only", f"{URL}?key={MARKER}", expected=2)
    assert len(calls) == 1


def test_warning_is_safe_but_explicit_response_body_is_preserved(http, monkeypatch):
    def send(adapter, request, **kwargs):
        warnings.warn(MARKER, urllib3.exceptions.InsecureRequestWarning)
        resp = requests.Response()
        resp.status_code = 200
        resp.raw = io.BytesIO(MARKER.encode())
        return resp

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    assert "disabled" in run("get", "--no-verify", "--status-only", URL)
    result = CliRunner().invoke(cli.cli, ["get", URL])
    assert result.exit_code == 0
    assert result.output.strip() == MARKER


def test_input_files_and_auth_whitespace(http, tmp_path):
    calls, replies = http
    p = tmp_path / "sensitive file"
    p.write_text("invalid json" + MARKER)
    run("put", "-j", f"@{p}", URL, expected=2)
    p.write_text(f"user\n {MARKER} \n\n")
    run("get", "-a", f"@{p}", URL, expected=2)
    p.write_text(f"user\n {MARKER} \n")
    assert cli._parse_auth(f"@{p}", default_host="test") == (
        "user",
        f" {MARKER} ",
        "test",
    )
    run("get", "-a", f"@{p}", "--require-auth-host", URL, expected=2)
    assert not calls
    p.write_text(f"user\n {MARKER} \n[2001:db8::1]:8443\n")
    replies.append((200, {}, b""))
    run("get", "-a", f"@{p}", "--require-auth-host", "https://[2001:db8::1]:8443/")
    assert len(calls) == 1


def test_prepared_body_and_query(http, tmp_path):
    calls, replies = http
    p = tmp_path / "input"
    p.write_bytes(b"null")
    replies.extend([(200, {}, b"")] * 5)
    for value in ("null", f"@{p}"):
        run("post", "-j", value, URL)
        request = calls[-1][0]
        assert request.body == b"null"
        assert request.headers["Content-Type"] == "application/json"
    run("post", "-p", "x=a:b", "-p", "x=2", "-d", "x=3", "-d", "x=4", URL)
    assert parse_qsl(urlsplit(calls[-1][0].url).query) == [("x", "a:b"), ("x", "2")]
    assert calls[-1][0].body == "x=3&x=4"
    run("post", "-j", "plain", URL)
    assert calls[-1][0].body == b'"plain"'
    p.write_bytes(b"\xff\x00")
    run("put", "-d", f"@{p}", URL)
    assert calls[-1][0].body == b"\xff\x00"


class BrokenStream(io.BytesIO):
    def read(self, size=None):
        if self.tell():
            raise requests.exceptions.ChunkedEncodingError(MARKER)
        return super().read(size)


def test_status_only_skips_body_and_destination(http, tmp_path):
    calls, replies = http
    body = BrokenStream(b"first")
    replies.append((200, {"X-Secret": MARKER}, body))
    path = tmp_path / "missing" / "data"
    assert (
        run("get", "--status-only", "--show-headers", "-o", str(path), URL).strip()
        == "200"
    )
    assert not path.exists()
    assert body.closed
    assert calls[0][1]["stream"]


def test_invalid_destination_before_network(http, tmp_path):
    link = tmp_path / "link"
    target = tmp_path / "data"
    target.write_bytes(b"keep")
    link.symlink_to(target)
    for path in (tmp_path, link, tmp_path / MARKER / "file"):
        run("post", "-o", str(path), URL, expected=2)
    assert not http[0]
    assert target.read_bytes() == b"keep"


@pytest.mark.parametrize("status", [200, 403])
@pytest.mark.parametrize("failure", ["disk", "network"])
def test_failed_save_keeps_previous_file_and_http_status(
    http, tmp_path, monkeypatch, status, failure
):
    calls, replies = http
    target = tmp_path / MARKER
    target.write_bytes(b"keep")

    def fail(*args):
        raise OSError(MARKER)

    if failure == "disk":
        monkeypatch.setattr(os, "replace", fail)
    replies.append(
        (status, {}, b"body" if failure == "disk" else BrokenStream(b"first"))
    )
    assert f"HTTP {status}" in run("post", "-o", str(target), URL, expected=2)
    assert len(calls) == 1
    assert target.read_bytes() == b"keep"
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize("limit,code", [(80000, 1), (79999, 2)])
def test_decoded_size_and_private_file(http, tmp_path, limit, code):
    calls, replies = http
    data = b"abcd" * 20000
    raw = urllib3.response.HTTPResponse(
        body=io.BytesIO(gzip.compress(data)),
        headers={"Content-Encoding": "gzip"},
        preload_content=False,
    )
    replies.append((403, {}, raw))
    target = tmp_path / "data"
    old = os.umask(0o022)
    try:
        run(
            "get",
            "--max-response-bytes",
            str(limit),
            "-o",
            str(target),
            URL,
            expected=code,
        )
    finally:
        os.umask(old)
    assert len(calls) == 1
    if code == 1:
        assert stat.S_IMODE(target.stat().st_mode) == 0o600
        assert target.read_bytes() == data
    else:
        assert not list(tmp_path.iterdir())


def test_slow_stream_never_commits_partial_output(http, monkeypatch, tmp_path):
    calls, replies = http
    now = [0]

    class SlowStream(io.BytesIO):
        def read(self, size=None):
            now[0] += 2
            return super().read(size)

    monkeypatch.setattr(cli.time, "monotonic", lambda: now[0])
    replies.append((200, {}, SlowStream(b"slow")))
    run("post", "--deadline", "1", "-o", str(tmp_path / "out"), URL, expected=2)
    assert len(calls) == 1
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("expire_at", [1, 2, None])
def test_deadline_includes_login_and_retry(expire_at, monkeypatch):
    sends = []
    now = [0.0]

    class ServiceBody(io.BytesIO):
        def read(self, size=None):
            data = super().read(size)
            if len(sends) == expire_at:
                now[0] = 2.0
            return data

    def send(adapter, request, **kwargs):
        sends.append(urlsplit(request.url).path)
        assert kwargs["timeout"] <= 1
        response = requests.Response()
        response.request = request
        response.connection = adapter
        response.status_code = 401 if len(sends) == 1 else 200
        response.url = request.url
        response.raw = ServiceBody(b"service")
        if len(sends) == 2:
            response.cookies.set(
                "session", "synthetic", path="/", domain="example.test"
            )
        return response

    monkeypatch.setattr(cli.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    run(
        "post",
        "--deadline",
        "1",
        "-a",
        f"user:{MARKER}@example.test",
        "--status-only",
        "-d",
        "write",
        URL,
        expected=2 if expire_at else 0,
    )
    assert sends == ["/items", "/api/auth/login", "/items"][:expire_at]
