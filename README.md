# uictlapi

[![PyPI](https://img.shields.io/pypi/v/uictlapi.svg?logo=pypi&logoColor=white)](https://pypi.org/project/uictlapi/)
[![Last published test coverage](https://akinfold.github.io/uictlapi/coverage.svg)](https://github.com/akinfold/uictlapi/actions/workflows/coverage.yml)
[![Docker](https://img.shields.io/docker/v/akinfold/uictlapi/latest?logo=docker&logoColor=white&label=docker)](https://hub.docker.com/r/akinfold/uictlapi)
[![MIT license](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/akinfold/uictlapi/blob/main/LICENSE)
[![CodeFactor](https://www.codefactor.io/repository/github/akinfold/uictlapi/badge)](https://www.codefactor.io/repository/github/akinfold/uictlapi)
[![Downloads](https://static.pepy.tech/badge/uictlapi)](https://pepy.tech/project/uictlapi)

Send HTTP requests to the UniFi Web UI API from the command line.
uictlapi uses [requests-unifi-auth](https://github.com/akinfold/requests-unifi-auth) for login,
session cookies, and CSRF tokens.

Choose `get`, `post`, `put`, `delete`, `head`, `options`, or `patch` and supply
the full request URL. You choose the API path and request fields for your
version of UniFi Network.

[Release history](https://github.com/akinfold/uictlapi/blob/main/CHANGELOG.md) ·
[Security policy](https://github.com/akinfold/uictlapi/blob/main/SECURITY.md) ·
[Report a bug or ask a question](https://github.com/akinfold/uictlapi/issues/new/choose)

## Install

Use Python 3.10 or later. pip installs Click, idna, `requests>=2.32.4`,
`urllib3>=2.8.1`, and `requests-unifi-auth>=0.3.0`.

This guide describes the source tree. Check the [changelog](https://github.com/akinfold/uictlapi/blob/main/CHANGELOG.md)
and the installed command’s `--help` before using new options with an older release.

```bash
python -m pip install uictlapi
uictlapi --version
uictlapi --help
uictlapi get --help
```

You can also check the [Docker image](https://hub.docker.com/r/akinfold/uictlapi)
by displaying its help without contacting a controller.

```bash
docker run --rm --name uictlapi-help akinfold/uictlapi:0.2.0 --help
```

## Make a first read-only request

Use a dedicated local account with the minimum permissions required for the
endpoint. Prefer a read-only role for read-only automation. Do not use an Owner
or Super Admin account when a narrower role works.

On a Unix-like system, run this in an interactive Bash terminal. It creates
a private directory and opens a new file with mode `0600` before prompting.
The password stays hidden as you type. If the file exists, the example
stops without changing its contents.

```bash
(
  set +x
  set -eC
  umask 077
  dir="$HOME/.config/uictlapi"
  mkdir -p "$dir"
  chmod 700 "$dir"
  if [[ -e "$dir/auth" || -L "$dir/auth" ]]; then
    echo "An auth file already exists. Check it before continuing." >&2
    exit 1
  fi
  exec 3> "$dir/auth"
  IFS= read -r -p "Username: " auth_user
  IFS= read -r -s -p "Password: " auth_password
  printf '\n'
  IFS= read -r -p "Controller host[:port]: " auth_host
  if [[ -z "$auth_user" || -z "$auth_password" || -z "$auth_host" ]]; then
    echo "All three fields are required. The file is empty." >&2
    exit 1
  fi
  printf '%s\n' "$auth_user" "$auth_password" "$auth_host" >&3
)
```

If setup fails or you cancel, check for an empty file before trying again.
You can also use a trusted secret manager to write the same three lines
of UTF-8 text. Keep the file at `0600` and the directory at `0700`.
On Windows, restrict access to your account.

The following file illustrates the format with synthetic values.

```text
automation-user
example-password:with@characters
controller.example
```

The third line is `host[:port]`, without a scheme or path. It binds managed
authentication to that normalized host and effective port. Use the same
non-default port in the file and request URL when needed. The scheme comes from
the request URL. Use HTTPS.

Replace `controller.example` below with your controller's host. The path is an
example for the `default` site. Confirm both in your Network UI before running
the command. API paths can differ between versions.

```bash
uictlapi get -a "@$HOME/.config/uictlapi/auth" --status-only \
  'https://controller.example/proxy/network/api/s/default/self'
```

Expect `200` on stdout and process exit code `0`. This confirms only that
this request succeeded. The command suppresses the response body. Errors
can still appear on stderr. Inspect them privately before sharing anything.

TLS certificate verification is enabled by default. For a controller with a
private CA, add `--ca-bundle /path/to/ca.pem`. `--no-verify` disables certificate
verification. `--allow-insecure-http` permits plaintext HTTP for any request.
This exposes credentials and data in transit. A private CA does not
require that option.

## Find the request URL

1. Sign in to the UniFi Network UI.
2. Open browser DevTools, select **Network**, and filter by Fetch/XHR.
3. Open the screen or perform the action whose API request you need to inspect.
4. Select the request to your controller, often under `/proxy/network/`.
5. Copy the full request URL, including its scheme, host, and any non-default port.
   Check the method, site, request body, and required permissions separately.

Treat the path shown in `uictlapi --help` as an example. Check the actual
path on your controller. The CLI rejects relative paths such as
`/proxy/network/...` before sending a request.
Remove sensitive query values before sharing an example. Browser requests and
responses can contain credentials, tokens, and private controller data.
Keep the full request out of public issues.

## Authentication and redirects

Use `-a` or `--auth` with `@filename` to read credentials from a file.
The CLI also accepts the following formats directly.

| Format | Behavior |
|---|---|
| Username, password, and `host[:port]` on three lines | Recommended. The password can contain `:` and `@`. |
| `user:pass@host[:port]` | Explicit host. Inline credentials can appear in shell history and process arguments. Prefer a file. |
| Username and password on two lines | Uses the request URL's host and port without an independent host check. |
| `user:pass` | Uses the request URL's host and port. The password must not contain `@`. |

An explicit authentication host must match the request URL after normalization,
including the effective port. Without `--auth`, the CLI makes a request without
this managed login handler. The CLI ignores `.netrc` for both the initial
request and redirects. Requests can still use proxy and CA settings from the
environment.

For automation, add `--require-auth-host` to require credentials with an
explicit host. An empty third line is invalid. A single newline after the
second line ends a two-line file. Leading and trailing spaces in the
password line are significant.

The handler normally logs in after a matching protected request receives `401`,
then retries the original request at most once if it can be replayed safely.
A `403` alone does not trigger login. The handler uses `POST /api/auth/login`
with a username and password. It provides no MFA prompt, API key flow, or
alternate login endpoint. See the library's
[security and request behavior](https://github.com/akinfold/requests-unifi-auth/blob/main/README.md#security-and-request-behavior)
for cookie, CSRF, replay, and redirect restrictions.

The CLI requires HTTPS by default, including requests that use only `-H`.
It follows redirects only within the original scheme, normalized host, and
effective port. A change to any of these stops the command with exit code
`2` before the next request. This includes `307` and `308` redirects with a
body. Use `--no-allow-redirects` to receive a redirect response directly.
The authentication handler can still reject it, including any redirect
after login.

To send an API key without putting it in the command line, store a header
such as `X-API-Key: example-value` in a private UTF-8 file. Restrict its
permissions to the owner and pass `--header-file /path/to/headers`.
Check the initial URL independently. A header file does not bind the key
to a host.

## Request options

Options belong to the HTTP method command, for example `uictlapi get --help`.

| Option | Meaning and default |
|---|---|
| `-a`, `--auth TEXT` | Enable managed authentication, directly or from `@filename`. Off by default. |
| `--require-auth-host` | Require an explicit host in `--auth`. Off by default. |
| `--header-file PATH` | Read one header per line. Repeatable. Files are read before inline headers. |
| `-H`, `--header TEXT` | Repeatable header. Prefer `Name=value`, for example `-H 'Accept=application/json'`. |
| `-p`, `--param TEXT` | Repeatable query parameter, for example `-p 'limit=10'`. |
| `-d`, `--data TEXT` | Send a raw body, file, or form fields. See the body rules below. |
| `-j`, `--json TEXT` | JSON body from an inline value or `@filename`. |
| `-t`, `--timeout FLOAT` | Network timeout in seconds. Defaults to `30`. Login and retry can take additional time. |
| `--deadline FLOAT` | Positive time budget in seconds, checked between reads and requests. No default limit. |
| `--max-response-bytes INTEGER` | Positive decoded byte limit per response read by the CLI. No default limit. |
| `--allow-redirects`, `--no-allow-redirects` | Follow redirects by default, subject to authentication restrictions. |
| `--verify`, `--no-verify` | Verify TLS certificates by default. |
| `--ca-bundle PATH` | The CA bundle file takes precedence over `--verify` / `--no-verify`. |
| `--allow-insecure-http` | Permit plaintext HTTP. Off by default. |
| `-o`, `--output PATH` | Stream the decoded response bytes to a private file and replace the target on completion. |
| `--pretty`, `--no-pretty` | Pretty-print JSON responses on stdout by default. |
| `--show-headers`, `--no-show-headers` | Print response headers. Off by default. |
| `--status-only` | Print only the HTTP status. Skip headers and file output. |

In headers, the first `:` or `=` separates the name and value.
`-H 'X-Mode: a=b:c'` preserves `a=b:c`. Header names are case-insensitive.
The last value wins. Use `--header-file` for sensitive values.

For query parameters and form fields, `=` takes precedence over `:`.
The CLI trims surrounding whitespace and keeps repeated keys in order.
Earlier versions kept only the last value.

### Request body rules

The examples below show only the body options. Before writing, verify the
endpoint, method, and body. Use the first example in this guide for reads
only. Configuration changes can affect connectivity.

| Option fragment | What is sent |
|---|---|
| `-d 'raw text'` | One inline string as the body. |
| `-d @payload.bin` | One file's bytes as the body. |
| `-d 'name=example' -d 'enabled=true'` | Multiple values become form fields. `@file` is not expanded in this mode. |
| `-j '{"enabled":true}'` or `-j @payload.json` | Parsed JSON. Files must contain valid UTF-8 JSON. |

Do not combine `-j` and `-d`. The CLI rejects that combination before sending.
`-j null` sends the four bytes `null` with type `application/json`.
An inline value that does not parse as JSON is sent as a JSON string.
Invalid JSON in a file fails locally.

## Output, errors, and automation

Response bodies and headers are not sanitized. `--show-headers` prints all
response headers, which may include `Set-Cookie` or CSRF tokens. `-o` saves the
raw body, including error bodies, and prints a completion message on stdout.
Default stdout can contain private controller data. `--no-pretty` disables JSON
formatting. Use `-o` when you need the response bytes.

`--status-only` skips the final response body and any output file. Normal
error messages omit input values, file paths, and underlying exception text.
Keep response output private. It can contain credentials and controller data.

Set `--max-response-bytes` to a limit suitable for your downloads. The CLI
checks decoded chunks before writing them. Without `-o`, it buffers the
body for text and JSON output. `--deadline` includes time spent waiting for
the response. It cannot interrupt a blocked socket read or an internal login.
Use `--timeout` as well. The authentication library handles login responses
and challenges separately.

| Result | Process exit code and output |
|---|---|
| A response below HTTP 400 is handled | `0`. This includes a 3xx returned to the caller. |
| A response at HTTP 400 or above is handled | `1`. The CLI may already have printed or saved the response. |
| Invalid URL, rejected authentication data or target, or a caught Requests exception | `2`. The CLI writes a diagnostic to stderr. |
| `--status-only` combined with `--show-headers` or `-o` | Only the HTTP status appears. The HTTP exit-code rule still applies. |
| Invalid arguments, input files, output errors or exceeded limits | `2`. A known HTTP status is included in the error. |

**Check the server before retrying a write.** A request may have succeeded
even if the connection broke or saving the response failed. The CLI reports
an unknown outcome when it cannot determine the status. A save error does
not cause a second request.

`-o` rejects directories and symbolic links. The CLI creates a temporary
file in the destination directory before sending. On success it replaces
the destination with the complete file, with owner-only permissions (`0600`
on POSIX). A read or save failure leaves the old file in place. A complete
HTTP error body also replaces the destination and yields exit code `1`.
To validate a response before replacing a production file, use a separate
path and check the status and contents first. Combine `--show-headers` and
`-o` to see the HTTP status alongside the file. Keep stdout private.

## Docker

The image runs as the non-root user `app` and uses `uictlapi` as its entrypoint.
Mount credentials read-only. On ordinary Linux Docker without UID remapping,
run as the file owner's numeric UID/GID so the process can read a `0600` file
owned by your current user. Check that the source file exists before running
the command.

```bash
docker run --rm --name uictlapi-read \
  --user "$(id -u):$(id -g)" \
  -v "$HOME/.config/uictlapi/auth:/auth:ro" \
  akinfold/uictlapi:0.2.0 \
  get -a @/auth --status-only \
  'https://controller.example/proxy/network/api/s/default/self'
```

The `:ro` mount prevents writes but does not grant read access. Keep the
file at `0600` even if the container cannot read it. Rootless Docker,
UID remapping, Docker Desktop, and Windows can require different mount or
ownership settings. Check access for the actual container user.

For a private CA, mount its bundle read-only and pass the container path to
`--ca-bundle`. Mount an output directory if a response file must survive `--rm`.

## Compatibility and upgrades

On **2026-08-24**, **uictlapi 0.1.3** received HTTP `200` for
`GET …/trafficroutes` on **UniFi Network 10.5.67**. This check covered
one read. No equivalent CLI result for 0.2.0 is recorded here.

The [library compatibility matrix](https://github.com/akinfold/requests-unifi-auth/blob/main/COMPATIBILITY.md)
covers authentication. A row marked only `e2e` leaves the test mode unknown.
The badge shows the highest passing Network version in the table. To report
a CLI check separately, record the CLI, auth library, and Network versions,
the method, a sanitized path, the HTTP status, and the date.

Use a Python 3.10 or later environment to upgrade a pip installation.

```bash
python -m pip install --upgrade uictlapi
uictlapi --version
python -m pip show requests-unifi-auth
```

**uictlapi 0.2.0** drops support for Python 3.8 and 3.9 and requires
`requests-unifi-auth>=0.3.0`. Review the [changelog](https://github.com/akinfold/uictlapi/blob/main/CHANGELOG.md) and
[authentication behavior](https://github.com/akinfold/requests-unifi-auth/blob/main/README.md#security-and-request-behavior)
before updating automation. Check the auth host and port, HTTPS trust, redirect
restrictions, body parsing, and exit-code handling, then make a read-only status
check against your intended controller. A successful install is not a live
compatibility test.

For Docker, choose a published version tag, pull it explicitly, and replace the
tag in your command. The examples above pin `0.2.0`.
Record the image tag or digest and platform when investigating a problem.

## Report a problem

Use the [bug or question forms](https://github.com/akinfold/uictlapi/issues/new/choose)
for ordinary problems. Include CLI and auth-library versions, installation
method, OS or container platform, a minimal synthetic example, and the expected
and observed HTTP status and process exit code. Use `unknown` for the Network
version when an installation failure prevents a controller check.

Do not attach real logs, auth files, configuration, response bodies, screenshots,
or complete browser requests. Keep addresses, hostnames, site names, resource
IDs, cookies, passwords, and tokens out of reports. Use synthetic examples for all diagnostics. For suspected vulnerabilities, use
[private vulnerability reporting](https://github.com/akinfold/uictlapi/security/advisories/new).
For issues limited to authentication, use the [library's private channel](https://github.com/akinfold/requests-unifi-auth/security/advisories/new).

## License

[MIT](https://github.com/akinfold/uictlapi/blob/main/LICENSE)
