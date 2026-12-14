# Contract: what PhotoFinish sends

The site's side: cycling-site `specs/447-online-judge/contracts/timing-streams.md`, the chronometers' exchange.

- `POST /api/v1/finish-times/` (point 0) or `/remote-points/` (point n, with `point_number`):
  `{competition_token, device_id, items, client_revision, priority}`, `items` the output file's lines.
- 2xx: done. 409 (an older revision than the site holds): the next revision is the site's plus one, read with
  `GET` of the stream. 400, 401: stop until the settings change, say why. Anything else, or no answer: again after
  a growing pause.
- Nothing is sent while the address, the token or the device id is empty.
