# Contract: what PhotoFinish sends

The site's side: cycling-site `specs/447-online-judge/contracts/timing-streams.md`, the chronometers' exchange.

- `POST /api/v1/finish-times/` (point 0) or `/remote-points/` (point n, with `point_number`):
  `{competition_token, device_id, items, client_revision, priority}`, `items` the lines PhotoFinish wrote; an
  empty `items` only after a change that leaves the output with no line, or to empty an old target the referee
  chose to clear -- never for an output opened empty.
- A target -- address, token, point, device id and the output's path -- is sent nothing until the referee releases
  it; at start only the released one is sent to.
- No redirect is followed; HTTPS through certifi's certificates.
- 2xx with the site's answer (`device_id`, `count`, `client_revision`): done. A 2xx without it: a failure.
- 409: the revision read back with `GET` of the stream, the window's revision set to the larger of the two plus one
  and saved, the newest snapshot sent with it; a second 409 within
  ten minutes: another computer writes as this device -- sending stops, a new device id is offered.
- 400, 422: this snapshot is not sent again; the next change, or the section's OK, sends another.
- 401, 403, 404: again every minute, and at once when the section changes.
- Anything else, no answer, a try over its time (10 s to connect, 20 s for the answer): again after 2, 5, 10, 20 s,
  then every 30 s; a newer snapshot at once.
- Nothing is sent while the address, the token or the point is not set, or the upload's state cannot be saved. The
  token is never written to a log.
