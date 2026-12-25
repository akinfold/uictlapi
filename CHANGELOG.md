# Changelog

All notable changes to this project are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Security

- Require HTTPS by default for all methods. Block redirects to another
  origin and ignore implicit credentials from `.netrc`.
- Parse header values at the first separator. Use `--header-file` to keep
  keys out of process arguments and `--require-auth-host` to bind credentials.
- Reject empty auth hosts and omit raw input and exception text from errors.
- Require `urllib3>=2.8.1`. Dependency checks no longer push version updates.

### Changed

- Stream `-o` to a private file. Replace the destination only on completion.
  Exit with code 2 on local errors and report any known HTTP status.
- Skip the final body in status mode. Add `--deadline` and `--max-response-bytes`.
- Send explicit JSON null, reject mixed JSON and data, and preserve repeated
  query parameters and form fields in order.

### Documentation

- Add a read-only quick start with private credential-file creation and Docker ownership guidance.
- Document request parsing, redirects, output privacy, exit codes, and local failures after a request.
- Clarify historical compatibility evidence, upgrade requirements, and private vulnerability reporting.

## [0.2.0] - 2026-10-04

### Changed

- Require Python 3.10 or later; drop support for Python 3.8 and 3.9.
- Require `requests-unifi-auth>=0.3.0`.
- Build releases with Hatchling 1.32.0.
- Test on Python 3.10 and 3.13 in the test and publish workflows.
- Update the pinned setup-uv and Docker build actions.

## [0.1.5] - 2026-09-13

### Changed

- Build releases with Hatchling 1.27.0 and publish PEP 639 license metadata.
- Pin and upgrade GitHub Actions to Node 24-capable releases.
- Require `requests-unifi-auth>=0.2.1`.

### Fixed

- Include `LICENSE` in the Docker build context so container builds retain package
  license metadata.

## [0.1.4] - 2026-09-13

### Added

- Added a GitHub Pages coverage badge and public project health badges.
- Added a security policy with private vulnerability reporting instructions.
- Expanded root command help with credential formats, host protection, exit codes,
  and a complete example.
- Added `--ca-bundle` for private certificate authorities and
  `--allow-insecure-http` for explicit plaintext opt-in.

### Changed

- Require `requests-unifi-auth>=0.2.0`, `requests>=2.32.4`, and `idna>=3.15`.
- Match credential origins by scheme, normalized hostname, and effective port.

### Security

- Reject malformed or ambiguous request URLs before preparing authentication.
- Verify TLS certificates by default and refuse plaintext HTTP authentication unless
  explicitly enabled.

## [0.1.3] - 2026-08-23

### Added

- Added a three-line credential-file format with username, password, and host.
- Refuse to send credentials when the credential host does not match the request URL.

## [0.1.2] - 2026-08-23

### Added

- Read credentials from `@file` in `user:password`, `user:password@host`, or
  two-line username/password form.
- Support passwords containing `:` and `@` in the two-line credential format.

## [0.1.1] - 2026-08-23

### Added

- First PyPI release.
- Added `uictlapi --version`.
- Added test, version-bump, and tag-triggered release workflows.
- Publish the same version to PyPI, Docker Hub, and GitHub Releases.

### Changed

- Require `requests-unifi-auth>=0.1.5`.
- Document the curl-like product scope, installation, and common requests.

## [0.1.0] - 2026-04-04

### Added

- Initial curl-like CLI for UniFi Controller and UniFi OS Web UI API requests.
- Support GET, POST, PUT, PATCH, DELETE, HEAD, and OPTIONS requests.
- Added Docker images for AMD64 and ARM64.

[Unreleased]: https://github.com/akinfold/uictlapi/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/akinfold/uictlapi/compare/v0.1.5...v0.2.0
[0.1.5]: https://github.com/akinfold/uictlapi/compare/v0.1.4...v0.1.5
[0.1.4]: https://github.com/akinfold/uictlapi/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/akinfold/uictlapi/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/akinfold/uictlapi/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/akinfold/uictlapi/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/akinfold/uictlapi/releases/tag/v0.1.0
