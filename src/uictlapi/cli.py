from contextlib import closing, contextmanager
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time
from typing import Dict, Optional, Tuple
from urllib.parse import ParseResult, urljoin, urlparse
import warnings

import click
import idna
import requests
from urllib3.exceptions import HTTPWarning

from requests_unifi_auth import UnifiControllerAuth

from . import __version__

AUTH_REGEXP = re.compile(r"^(?P<username>[^:]+):(?P<password>.+)@(?P<host>\S+)$")
HEADER_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
JSON_NULL = object()


def _parse_kv(pairs: Tuple[str, ...]) -> Dict[str, str]:
    """Parse headers without treating separators inside values as delimiters."""
    result = requests.structures.CaseInsensitiveDict()
    for pair in pairs:
        parts = re.split("[:=]", pair, maxsplit=1)
        name = parts[0].strip(" \t")
        value = parts[1].strip(" \t") if len(parts) == 2 else ""
        if not HEADER_NAME.fullmatch(name) or re.search(
            r"[\x00-\x08\x0a-\x1f\x7f]", value
        ):
            raise ValueError("Invalid header")
        value.encode("latin-1")
        result[name] = value
    return dict(result)


def _parse_pairs(pairs):
    """Keep repeated keys in order, with '=' taking precedence over ':'."""
    result = []
    for pair in pairs:
        key, _, value = pair.partition("=" if "=" in pair else ":")
        result.append((key.strip(), value.strip()))
    return result


def _parse_request_url(url: str) -> Optional[ParseResult]:
    """Parse a controller URL without allowing malformed authorities through."""
    try:
        if not isinstance(url, str) or any(ord(char) <= 32 for char in url):
            return None
        parsed = urlparse(url)
        scheme = parsed.scheme.casefold()
        if scheme not in {"http", "https"}:
            return None
        if (
            not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
        ):
            return None
        if parsed.netloc.endswith(":") or "\\" in parsed.netloc or "%" in parsed.netloc:
            return None
        port = parsed.port
        host = parsed.hostname
        if ":" in host:
            ipaddress.IPv6Address(host)
            suffix = parsed.netloc[parsed.netloc.index("]") + 1 :]
            if suffix and (not suffix.startswith(":") or not suffix[1:].isdigit()):
                return None
        else:
            if "[" in parsed.netloc or "]" in parsed.netloc:
                return None
            idna.encode(host, uts46=True)
        if port is not None and not 1 <= port <= 65535:
            return None
    except (AttributeError, TypeError, UnicodeError, ValueError):
        return None
    return parsed


def _host_from_url(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    parsed = _parse_request_url(url)
    if parsed is None:
        return None
    port = parsed.port
    host = parsed.hostname
    if ":" in host:
        host = f"[{host}]"
    return f"{host}:{port}" if port is not None else host


def _auth_host_matches_url(
    auth_host: str, url: str, *, allow_insecure_http: bool = False
) -> bool:
    """Return whether an authority identifies the URL's exact origin."""
    parsed = _parse_request_url(url)
    if parsed is None:
        return False
    try:
        auth = UnifiControllerAuth(
            "",
            "",
            auth_host,
            scheme=parsed.scheme,
            allow_insecure_http=allow_insecure_http,
        )
    except (TypeError, ValueError):
        return False
    return auth.is_controller_url(url)


def _parse_auth(
    auth: Optional[str],
    *,
    default_host: Optional[str] = None,
) -> Optional[Tuple[str, str, str]]:
    """Parse auth from a string or @file.

    Supported forms:
    - ``user:pass@host``
    - three lines ``user`` / ``pass`` / ``host`` (password may contain ``:`` and ``@``)
    - ``user:pass`` (host from ``default_host`` / request URL); password must not
      contain ``@``
    - two lines ``user`` / ``pass`` (host from ``default_host``)

    When the credential includes an explicit host, callers must refuse to send it
    to a different URL host (see ``_auth_host_matches_url``).
    """
    if not auth:
        return None
    if auth.startswith("@"):
        auth = Path(auth[1:]).read_text(encoding="utf-8")

    lines = auth.splitlines()
    if len(lines) in (2, 3):
        user, password = lines[0].strip(), lines[1]
        host = lines[2].strip() if len(lines) == 3 else default_host
        return (user, password, host) if user and password and host else None
    if len(lines) != 1:
        return None

    value = lines[0]
    match = AUTH_REGEXP.fullmatch(value)
    if match:
        return match.group("username"), match.group("password"), match.group("host")
    if ":" in value and "@" not in value and default_host:
        user, password = value.split(":", 1)
        if user and password:
            return user, password, default_host
    return None


def _load_json(json_text: Optional[str]):
    if json_text is None:
        return None
    if json_text.startswith("@"):
        value = json.loads(Path(json_text[1:]).read_text(encoding="utf-8"))
    else:
        try:
            value = json.loads(json_text)
        except json.JSONDecodeError:
            return json_text
    # Requests interprets json=None as an omitted body.
    if value is None:
        return JSON_NULL
    json.dumps(value, allow_nan=False)
    return value


def _origin(url):
    parsed = _parse_request_url(url)
    if parsed is None:
        raise ValueError("Invalid URL")
    host = parsed.hostname
    if ":" in host:
        host = ipaddress.IPv6Address(host).compressed
    else:
        host = idna.encode(host, uts46=True).decode("ascii").lower()
    return parsed.scheme, host, parsed.port or (443 if parsed.scheme == "https" else 80)


class _RedirectBlocked(requests.RequestException):
    pass


class _ResponseLimit(requests.RequestException):
    pass


def _check_deadline(deadline):
    if deadline is not None and time.monotonic() >= deadline:
        raise _ResponseLimit("Response deadline exceeded")


def _chunks(response, max_bytes, deadline):
    _check_deadline(deadline)
    size = 0
    chunk_size = min(65536, max_bytes + 1) if max_bytes else 65536
    for chunk in response.iter_content(chunk_size=chunk_size):
        _check_deadline(deadline)
        size += len(chunk)
        if max_bytes is not None and size > max_bytes:
            raise _ResponseLimit("Response byte limit exceeded")
        yield chunk
    _check_deadline(deadline)


class _OriginAdapter(requests.adapters.HTTPAdapter):
    """Enforce the same boundary for login and retry calls made directly by auth."""

    def __init__(self, origin, deadline):
        super().__init__()
        self.origin = origin
        self.deadline = deadline

    def send(self, request, **kwargs):
        if _origin(request.url) != self.origin:
            raise _RedirectBlocked()
        if self.deadline is not None:
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise _ResponseLimit("Response deadline exceeded")
            kwargs["timeout"] = min(kwargs.get("timeout") or remaining, remaining)
        response = super().send(request, **kwargs)
        if self.deadline is not None:
            # Auth may consume a challenge or login reply before Session.send returns.
            read = response.iter_content

            def timed_content(*args, **options):
                _check_deadline(self.deadline)
                for chunk in read(*args, **options):
                    _check_deadline(self.deadline)
                    yield chunk
                _check_deadline(self.deadline)

            response.iter_content = timed_content
        return response


class _OriginSession(requests.Session):
    """Keep proxy and CA settings from the environment, but never use netrc."""

    def __init__(self, url, max_bytes, deadline):
        super().__init__()
        self.origin = _origin(url)
        self.max_bytes = max_bytes
        self.deadline = deadline
        for prefix in ("http://", "https://"):
            self.mount(prefix, _OriginAdapter(self.origin, deadline))
        # A nonempty auth handler prevents implicit netrc lookup on preparation.
        self.auth = lambda request: request

    def rebuild_auth(self, prepared_request, response):
        # Same-origin redirects retain explicit headers. Do not inject netrc.
        pass

    def _check_origin(self, url):
        if _origin(url) != self.origin:
            raise _RedirectBlocked()

    def resolve_redirects(self, resp, req, **kwargs):
        if kwargs.get("yield_requests"):
            # Never prepare an unused Response.next or read its body.
            return iter(())
        return super().resolve_redirects(resp, req, **kwargs)

    def get_redirect_target(self, resp):
        try:
            target = super().get_redirect_target(resp)
            if target:
                self._check_origin(urljoin(resp.url, target))
                # Requests otherwise buffers the entire intermediate response.
                for _ in _chunks(resp, self.max_bytes, self.deadline):
                    pass
                resp._content = b""
            return target
        except Exception:
            resp.close()
            raise


def _request(
    session,
    method,
    url,
    headers,
    params,
    data,
    json_body,
    auth,
    timeout,
    allow_redirects,
    verify,
):
    kwargs = {
        "headers": headers,
        "params": params or None,
        "timeout": timeout,
        "allow_redirects": allow_redirects,
        "verify": verify,
        "stream": True,
    }
    if auth is not None:
        kwargs["auth"] = auth
    if json_body is JSON_NULL:
        headers["Content-Type"] = "application/json"
        kwargs["data"] = b"null"
    elif json_body is not None:
        kwargs["json"] = json_body
    elif len(data) == 1:
        kwargs["data"] = data[0]
    elif data:
        kwargs["data"] = _parse_pairs(data)
    return session.request(method=method, url=url, **kwargs)


def _check_target(path):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return
    if not stat.S_ISREG(mode):
        raise ValueError("Output must be a regular file")


@contextmanager
def _destination(output):
    if output is None:
        yield None
        return
    if not output or output.endswith(os.sep):
        raise ValueError("Invalid output path")
    path = Path(output)
    _check_target(path)
    temp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with temp:
            yield temp
        _check_target(path)
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def _print_response(
    resp,
    show_headers,
    pretty,
    output,
    status_only,
    max_bytes=None,
    deadline=None,
):
    _check_deadline(deadline)
    if status_only:
        click.echo(str(resp.status_code))
        return
    if show_headers:
        click.echo(
            f"HTTP/{getattr(resp.raw, 'version', '1.1')} {resp.status_code} {resp.reason}"
        )
        for key, value in resp.headers.items():
            click.echo(f"{key}: {value}")
        click.echo("")

    chunks = _chunks(resp, max_bytes, deadline)
    if output is not None:
        for chunk in chunks:
            output.write(chunk)
        return

    # Keep Requests' charset detection and JSON decoding for stdout.
    resp._content = b"".join(chunks)
    text = resp.text
    if pretty and (
        "application/json" in resp.headers.get("Content-Type", "")
        or text.lstrip().startswith(("{", "["))
    ):
        try:
            text = json.dumps(resp.json(), indent=2, ensure_ascii=False)
        except (ValueError, RecursionError):
            pass
    click.echo(text)


class _SafeGroup(click.Group):
    """Click can include an invalid option or a supplied value in errors."""

    def parse_args(self, ctx, args):
        try:
            return super().parse_args(ctx, args)
        except click.UsageError:
            raise click.UsageError("Invalid arguments. See uictlapi --help.") from None

    def invoke(self, ctx):
        try:
            return super().invoke(ctx)
        except click.UsageError:
            raise click.UsageError(
                "Invalid command or arguments. Check --help."
            ) from None


def common_options(func):
    options = [
        click.option(
            "--header-file",
            multiple=True,
            help="Read one header per line from a UTF-8 file. Repeatable.",
        ),
        click.option(
            "--require-auth-host",
            is_flag=True,
            help="Require --auth with an explicit host and optional port.",
        ),
        click.option(
            "--max-response-bytes",
            type=click.IntRange(min=1),
            help="Limit decoded bytes per response.",
        ),
        click.option(
            "--deadline",
            type=float,
            help="Time budget in seconds, checked between reads and requests.",
        ),
        click.option(
            "-H",
            "--header",
            multiple=True,
            help="Header, e.g. -H 'Accept: application/json' or -H 'X-Api-Key=VALUE'",
        ),
        click.option(
            "-p",
            "--param",
            "params",
            multiple=True,
            help="Query param, e.g. -p 'key=value'",
        ),
        click.option(
            "-d",
            "--data",
            "data",
            multiple=True,
            help="Request body or form field. Use @filename to read file",
        ),
        click.option(
            "-j", "--json", "json_text", help="JSON body as string or @filename to read"
        ),
        click.option(
            "-a",
            "--auth",
            help=(
                "Auth as user:pass@host, or three-line user/pass/host file "
                "(host must match the URL). Use @filename to read from a file."
            ),
        ),
        click.option(
            "-t",
            "--timeout",
            type=float,
            default=30.0,
            show_default=True,
            help="Request timeout in seconds",
        ),
        click.option(
            "--allow-redirects/--no-allow-redirects",
            default=True,
            help="Follow same-origin redirects",
        ),
        click.option(
            "--verify/--no-verify",
            default=True,
            help="Verify TLS certificates",
        ),
        click.option(
            "--ca-bundle",
            type=click.Path(exists=True, dir_okay=False, readable=True),
            help="Use this CA bundle for TLS certificate verification",
        ),
        click.option(
            "--allow-insecure-http",
            is_flag=True,
            default=False,
            help="Permit plaintext HTTP for any request (unsafe)",
        ),
        click.option(
            "-o",
            "--output",
            help="Replace a regular file after reading the complete response",
        ),
        click.option(
            "--pretty/--no-pretty",
            default=True,
            help="Pretty-print JSON responses",
        ),
        click.option(
            "--show-headers/--no-show-headers",
            default=False,
            help="Show response headers",
        ),
        click.option(
            "--status-only",
            is_flag=True,
            default=False,
            help="Only print response HTTP status code",
        ),
    ]
    for opt in reversed(options):
        func = opt(func)
    return func


@click.group(
    cls=_SafeGroup,
    context_settings={"help_option_names": ["-h", "--help"], "max_content_width": 100},
    epilog=(
        "Credentials: use -a @FILE with three lines: username, password, host[:port]. "
        "The HTTPS origin must match the request URL, or uictlapi exits before sending credentials. "
        "TLS verification is enabled by default; use --ca-bundle PATH for a custom CA, "
        "or --allow-insecure-http only when plaintext HTTP is intentional.\n\n"
        "Exit codes: 0 success; 1 HTTP status 400 or higher; "
        "2 invalid input, refused request, transport or output failure.\n\n"
        "Example:\n  uictlapi get -a @auth https://192.0.2.1/proxy/network/api/self"
    ),
)
@click.version_option(version=__version__, prog_name="uictlapi")
def cli():
    """Send authenticated requests to the UniFi Controller or UniFi OS Web UI API.

    Choose an HTTP method, pass a full controller URL, and use that command's
    --help option for request headers, query parameters, bodies, and output.
    """
    pass


@cli.command()
@common_options
@click.argument("url")
def get(
    url,
    header,
    params,
    data,
    json_text,
    auth,
    timeout,
    allow_redirects,
    verify,
    ca_bundle,
    allow_insecure_http,
    output,
    pretty,
    show_headers,
    status_only,
    header_file,
    require_auth_host,
    max_response_bytes,
    deadline,
):
    """HTTP GET"""
    _run(
        "GET",
        url,
        header,
        params,
        data,
        json_text,
        auth,
        timeout,
        allow_redirects,
        verify,
        allow_insecure_http,
        output,
        pretty,
        show_headers,
        status_only,
        ca_bundle,
        header_file,
        require_auth_host,
        max_response_bytes,
        deadline,
    )


@cli.command()
@common_options
@click.argument("url")
def post(
    url,
    header,
    params,
    data,
    json_text,
    auth,
    timeout,
    allow_redirects,
    verify,
    ca_bundle,
    allow_insecure_http,
    output,
    pretty,
    show_headers,
    status_only,
    header_file,
    require_auth_host,
    max_response_bytes,
    deadline,
):
    """HTTP POST"""
    _run(
        "POST",
        url,
        header,
        params,
        data,
        json_text,
        auth,
        timeout,
        allow_redirects,
        verify,
        allow_insecure_http,
        output,
        pretty,
        show_headers,
        status_only,
        ca_bundle,
        header_file,
        require_auth_host,
        max_response_bytes,
        deadline,
    )


@cli.command()
@common_options
@click.argument("url")
def put(
    url,
    header,
    params,
    data,
    json_text,
    auth,
    timeout,
    allow_redirects,
    verify,
    ca_bundle,
    allow_insecure_http,
    output,
    pretty,
    show_headers,
    status_only,
    header_file,
    require_auth_host,
    max_response_bytes,
    deadline,
):
    """HTTP PUT"""
    _run(
        "PUT",
        url,
        header,
        params,
        data,
        json_text,
        auth,
        timeout,
        allow_redirects,
        verify,
        allow_insecure_http,
        output,
        pretty,
        show_headers,
        status_only,
        ca_bundle,
        header_file,
        require_auth_host,
        max_response_bytes,
        deadline,
    )


@cli.command()
@common_options
@click.argument("url")
def delete(
    url,
    header,
    params,
    data,
    json_text,
    auth,
    timeout,
    allow_redirects,
    verify,
    ca_bundle,
    allow_insecure_http,
    output,
    pretty,
    show_headers,
    status_only,
    header_file,
    require_auth_host,
    max_response_bytes,
    deadline,
):
    """HTTP DELETE"""
    _run(
        "DELETE",
        url,
        header,
        params,
        data,
        json_text,
        auth,
        timeout,
        allow_redirects,
        verify,
        allow_insecure_http,
        output,
        pretty,
        show_headers,
        status_only,
        ca_bundle,
        header_file,
        require_auth_host,
        max_response_bytes,
        deadline,
    )


@cli.command()
@common_options
@click.argument("url")
def head(
    url,
    header,
    params,
    data,
    json_text,
    auth,
    timeout,
    allow_redirects,
    verify,
    ca_bundle,
    allow_insecure_http,
    output,
    pretty,
    show_headers,
    status_only,
    header_file,
    require_auth_host,
    max_response_bytes,
    deadline,
):
    """HTTP HEAD"""
    _run(
        "HEAD",
        url,
        header,
        params,
        data,
        json_text,
        auth,
        timeout,
        allow_redirects,
        verify,
        allow_insecure_http,
        output,
        pretty,
        show_headers,
        status_only,
        ca_bundle,
        header_file,
        require_auth_host,
        max_response_bytes,
        deadline,
    )


@cli.command()
@common_options
@click.argument("url")
def options(
    url,
    header,
    params,
    data,
    json_text,
    auth,
    timeout,
    allow_redirects,
    verify,
    ca_bundle,
    allow_insecure_http,
    output,
    pretty,
    show_headers,
    status_only,
    header_file,
    require_auth_host,
    max_response_bytes,
    deadline,
):
    """HTTP OPTIONS"""
    _run(
        "OPTIONS",
        url,
        header,
        params,
        data,
        json_text,
        auth,
        timeout,
        allow_redirects,
        verify,
        allow_insecure_http,
        output,
        pretty,
        show_headers,
        status_only,
        ca_bundle,
        header_file,
        require_auth_host,
        max_response_bytes,
        deadline,
    )


@cli.command()
@common_options
@click.argument("url")
def patch(
    url,
    header,
    params,
    data,
    json_text,
    auth,
    timeout,
    allow_redirects,
    verify,
    ca_bundle,
    allow_insecure_http,
    output,
    pretty,
    show_headers,
    status_only,
    header_file,
    require_auth_host,
    max_response_bytes,
    deadline,
):
    """HTTP PATCH"""
    _run(
        "PATCH",
        url,
        header,
        params,
        data,
        json_text,
        auth,
        timeout,
        allow_redirects,
        verify,
        allow_insecure_http,
        output,
        pretty,
        show_headers,
        status_only,
        ca_bundle,
        header_file,
        require_auth_host,
        max_response_bytes,
        deadline,
    )


def _fail(message):
    click.echo(message, err=True)
    sys.exit(2)


def _run(
    method,
    url,
    header,
    params,
    data,
    json_text,
    auth,
    timeout,
    allow_redirects,
    verify,
    allow_insecure_http=False,
    output=None,
    pretty=True,
    show_headers=False,
    status_only=False,
    ca_bundle=None,
    header_file=(),
    require_auth_host=False,
    max_response_bytes=None,
    deadline=None,
):
    parsed = _parse_request_url(url)
    if parsed is None:
        _fail("Invalid URL. Use an HTTPS URL with a host[:port] authority.")
    if parsed.scheme != "https" and not allow_insecure_http:
        _fail("Invalid authentication target. HTTP requires --allow-insecure-http.")
    if any(
        not math.isfinite(t) or t <= 0 for t in (timeout, deadline) if t is not None
    ):
        _fail("Timeout and deadline must be finite positive numbers.")
    if json_text is not None and data:
        _fail("Choose either --json or --data.")
    try:
        extra_headers = []
        for filename in header_file:
            extra_headers.extend(
                Path(filename).read_text(encoding="utf-8").splitlines()
            )
        headers = _parse_kv((*extra_headers, *header))
        json_body = _load_json(json_text)
        if len(data) == 1 and data[0].startswith("@"):
            data = [Path(data[0][1:]).read_bytes()]
        auth_data = _parse_auth(
            auth, default_host=None if require_auth_host else _host_from_url(url)
        )
    except (OSError, ValueError, RecursionError, OverflowError):
        _fail("Invalid input. Check headers, input files, and JSON. No request sent.")
    if (auth is not None or require_auth_host) and auth_data is None:
        _fail("Invalid --auth. Supply a username, password, and host[:port].")
    request_auth = None
    if auth_data is not None:
        user, password, auth_host = auth_data
        try:
            request_auth = UnifiControllerAuth(
                user,
                password,
                auth_host,
                scheme=parsed.scheme,
                allow_insecure_http=allow_insecure_http,
            )
        except TypeError:
            _fail(
                "Installed requests-unifi-auth lacks the required exact-origin security API. Upgrade it before using --auth."
            )
        except ValueError:
            _fail("Invalid authentication target. Check the host and port.")
        if not request_auth.is_controller_url(url):
            _fail(
                "Auth authority does not match URL authority. Refusing to send credentials."
            )

    verify = ca_bundle or verify
    if not verify and parsed.scheme == "https":
        click.echo("Warning: TLS certificate verification is disabled.", err=True)
    target = None if status_only else output
    started = False
    status = None
    end = time.monotonic() + deadline if deadline else None
    try:
        with (
            _destination(target) as destination,
            _OriginSession(url, max_response_bytes, end) as session,
            warnings.catch_warnings(),
        ):
            # Transport warnings may include a URL or private hostname.
            warnings.simplefilter("ignore", HTTPWarning)
            warnings.simplefilter("ignore", requests.exceptions.RequestsWarning)
            started = True
            response = _request(
                session=session,
                method=method,
                url=url,
                headers=headers,
                params=_parse_pairs(params),
                data=data,
                json_body=json_body,
                auth=request_auth,
                timeout=timeout,
                allow_redirects=allow_redirects,
                verify=verify,
            )
            with closing(response):
                status = response.status_code
                _print_response(
                    response,
                    show_headers=show_headers,
                    pretty=pretty,
                    output=destination,
                    status_only=status_only,
                    max_bytes=max_response_bytes,
                    deadline=end,
                )
    except _RedirectBlocked:
        _fail(
            "Refused a redirect outside the original origin. Check the result before retrying."
        )
    except _ResponseLimit:
        prefix = f"HTTP {status}. " if status is not None else ""
        _fail(prefix + "Response limit exceeded. Check the result before retrying.")
    except Exception:
        # Keep exceptions, URLs, paths, request headers and bodies out of diagnostics.
        if not started:
            _fail("Cannot prepare the output file. No request sent.")
        if status is None:
            _fail("Request failed. Outcome unknown. Check the server before retrying.")
        if target is not None:
            _fail(
                f"HTTP {status}. Could not save the response. Check the result before retrying."
            )
        _fail(f"HTTP {status}. Could not read or print the response.")
    if target is not None:
        click.echo("Saved response body.")
    if status >= 400:
        sys.exit(1)


if __name__ == "__main__":
    cli()
