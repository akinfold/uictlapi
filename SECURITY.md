# Security policy

## Supported versions

Security fixes are released for the latest published version of `uictlapi`.
Check the [release history](https://github.com/akinfold/uictlapi/blob/main/CHANGELOG.md)
for fixes and upgrade guidance. If a fix may already be available, upgrade
to the latest version before reporting the problem. For details on
`requests-unifi-auth`, see its
[security policy](https://github.com/akinfold/requests-unifi-auth/blob/main/SECURITY.md).

## Report a vulnerability

Use [GitHub private vulnerability reporting for uictlapi](https://github.com/akinfold/uictlapi/security/advisories/new).
Do not open a public issue for a suspected vulnerability. If the problem is
limited to authentication or CSRF handling in `requests-unifi-auth`, use the
[library's private reporting channel](https://github.com/akinfold/requests-unifi-auth/security/advisories/new).
If you are unsure which package is responsible, describe that uncertainty in
the private report.

Include the affected CLI and auth-library versions, installation method,
reproduction steps with synthetic values, expected and observed behavior, and
impact. For Docker, include the image tag or digest and platform. Do not send
passwords, auth files, configuration, session cookies, CSRF tokens, real logs,
response bodies, or screenshots. Replace private hostnames, addresses, site
names, and resource IDs with synthetic values.

Response output and diagnostics are not sanitized. `--show-headers` can print
cookies and CSRF tokens. The `-o` option saves the raw body. Even with
`--status-only`, stderr, warnings, and tracebacks can contain sensitive
data. Keep real diagnostics private and provide a minimal reproduction.

For ordinary installation or usage problems, use the
[bug and question forms](https://github.com/akinfold/uictlapi/issues/new/choose).
See the [README](https://github.com/akinfold/uictlapi/blob/main/README.md) for
credential storage, TLS, redirects, and safe handling of local errors after a
request has reached the server.
