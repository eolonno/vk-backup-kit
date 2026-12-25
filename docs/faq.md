# FAQ and troubleshooting

Start with `vkbackup doctor`. Details of every item are in `state/logs/events.jsonl`, or on the
console with `vkbackup -v fetch`.

## The run stopped with exit code 2

VK sent too many errors, asked to slow down, or showed a captcha or login page. The reason is in the
last lines of the output. Wait before you continue: an hour after errors, a day after a captcha. Then
run the same command. Finished files are not downloaded again.

## "The VK session is not logged in"

- You logged out, or the session expired. Log in again and export the cookies again.
- The tool runs on a different public IP address than the browser. VK ties sessions to the address.
  A VPN on one of the two is enough to break it. Compare both, for example with
  <https://ifconfig.me>.
- The cookies are from vk.com only. Export those of `vk.ru` as well.

## Can I run it on a server?

Links that work without a login can be fetched from anywhere. For `--session` the server needs the
same public IP address as your browser, which is usually the case for a machine in your home network.
Otherwise run `fetch --session` on your computer, with the `rclone` backend if the files belong on the
server.

## How long does it take?

`vkbackup plan` shows about how long it takes at the configured pace. Large archives take days. That is
intended. Use `--max-minutes` to run in portions, for example from cron.

## Many items are `auth_required`

They are pages, not direct links. Configure a [session](configuration.md#fetchsession) and run
`vkbackup fetch --session`.

## "VK API error 200: access to album denied"

This is an error code of the VK API, not the HTTP status 200. The photo is in an album that you cannot
see. It cannot be downloaded.

## Links have expired

Links in the archive are signed. If many of them fail with "not found", request a new archive, set
`export.path` to it, run `vkbackup index` and then `vkbackup fetch --retry-failed`. The catalog keeps
what is already stored.

## The times are wrong by a few hours

Run `vkbackup doctor --infer-tz`, set `export.timezone`, then run `vkbackup index` and
`vkbackup metadata`.

## Videos fail

VK changes often, so update yt-dlp first: `pip install -U yt-dlp`. Without FFmpeg only formats with
sound and picture in one file are available, which are often of lower quality.

## The viewer shows no texts, or says the catalog is from an older version

Run `vkbackup index` once with the same export. It adds the message texts and keeps everything else.

## Can I move the backup?

Yes. Copy the files with any tool, change `[storage]`, and run `vkbackup verify`. It checks each file at
the new place and records it. Then run `vkbackup organize` and `vkbackup metadata` if you use enriched
copies.

## Do I need the state folder after the backup?

Keep it. It allows later runs to continue, and it knows which file belongs to which message. The
sidecars hold the most important facts even without it. With `publish.upload = true` a copy of the
catalog is kept in the storage, and `vkbackup restore-catalog` brings it back.

## rclone is slow or uses a lot of traffic

Every upload is read back once; that is how it is verified. For enriched copies that the server
duplicates between folders, `verify_server_copy = "size"` avoids the download.

## Can I back up someone else's archive?

No. Use it for your own account only.
