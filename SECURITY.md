# Security policy

## Reporting a vulnerability

Please use [private vulnerability reporting](https://github.com/eolonno/vk-backup-kit/security/advisories/new)
on GitHub and do not open a public issue. Describe the problem and how to reproduce it with invented
data. You can expect a first answer within two weeks.

**Never send cookies, `cookies.txt` files, catalogs, logs or parts of a real export**, not even in a
private report. If you have shared cookies by accident, end all sessions in the VK security settings.

Fixes are made for the latest release.

## Sensitive files

| File | Why |
| --- | --- |
| `cookies.txt` | Gives full access to your VK account |
| `state/catalog.sqlite` | Names, chat titles, message texts and signed links |
| The export and the backup | Your private messages and media |

The tool creates the state folder with access for your user only. Logs are redacted, but look through
them before sharing any part.

## In scope

Examples: secrets in logs, a chat title or file name that writes outside the target folder, a way to
have files overwritten or deleted, code execution through a manipulated export, scripts from a message
or file that run in the viewer.
