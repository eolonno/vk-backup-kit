# Contributing

Bug reports, fixes and documentation are welcome. For larger changes, please open an issue first.

## Never share personal data

Exports, catalogs, logs, cookies and signed links contain private data, also of other people. Do not
attach them to issues or pull requests. Tests use invented data only: `tests/fake_export.py` builds
exports in VK's format. To report a parsing problem, copy the HTML structure and replace all names,
ids, texts and links.

## Setup

```bash
git clone https://github.com/eolonno/vk-backup-kit
cd vk-backup-kit
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev,video]'
pip install pre-commit && pre-commit install
```

## Checks

CI runs the same commands:

```bash
ruff check
ruff format --check
mypy
pytest --cov
```

`tests/compose_smoke.sh` tries the containers and needs Docker. It does not use your `.env`.

The tests need no network. Those for FFmpeg and the real rclone are skipped if the program is missing.

## Guidelines

- Politeness comes first. Changes that add concurrency, lower the default pauses or get around
  captchas or access restrictions are not accepted.
- Never delete or modify originals, and never mark a file as `verified` without a read-back.
- All HTTP goes through `PoliteClient`, all SQL lives in `catalog.py` and
  `viewer/queries.py`.
- Never log links, cookies or message texts.
- Keep dependencies few. Consider a [plugin](docs/extending.md) for special cases.
- Add a test for every change in behaviour, and a line under "Unreleased" in the
  [changelog](CHANGELOG.md).

By contributing you agree to the [MIT License](LICENSE) and the
[code of conduct](CODE_OF_CONDUCT.md).
