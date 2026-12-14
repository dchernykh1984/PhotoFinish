# Contract: what PhotoFinish sends

The site's side: cycling-site `specs/447-online-judge/contracts/timing-streams.md`, the chronometers' exchange.

- `POST /api/v1/finish-times/` (point 0) or `/remote-points/` (point n, with `point_number`):
  `{competition_token, device_id, items, client_revision, priority}`, `items` the output file's lines; an empty
  `items` empties an old target the referee chose to leave.
- No redirect is followed.
- 2xx with the site's answer (`device_id`, `count`, `client_revision`): done. A 2xx without it: a failure.
- 409: another copy writes as this device -- a new device id, the list sent under it.
- 400, 422: this snapshot is not sent again; the next change sends another.
- 401, 403, 404: again every 5 minutes, and at once when the section changes.
- Anything else, no answer, a timeout (10 s to connect, 60 s for the answer): again after 2, 5, 10, 20 s, then
  every 30 s; a newer snapshot replaces one waiting.
- Nothing is sent while the address or the token is empty. The token is never written to a log.
