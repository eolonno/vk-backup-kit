# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-23

First release.

### Added

- Parser for VK data exports (ZIP or folder) and a SQLite catalog.
- Resumable `fetch` with pacing, backoff, `Retry-After` support and a circuit breaker.
- Downloads of direct links, and with a logged-in session of documents, photos and videos.
- Storage backends `local` and `rclone`, with verification by read-back.
- XMP sidecars, and enriched copies of JPEG photos and videos in a configurable folder layout.
- `plan`, `status`, `report`, `verify`, `organize` and `doctor` commands.
- Redacted console and JSON logs, and metrics for every run.
- Plugins for storage backends, resolvers and enrichers.

[Unreleased]: https://github.com/eolonno/vk-backup-kit/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/eolonno/vk-backup-kit/releases/tag/v0.1.0
