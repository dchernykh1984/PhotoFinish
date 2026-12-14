# Data model

## `site` in `data/session.json`

| Key | Type | Rule |
| --- | --- | --- |
| url | text | `http://` or `https://` only; empty: nothing is sent |
| token | text | the event's token; never logged |
| point | int 0-10000 | 0 the finish line, n a control point; a stored value outside reads as 0 |
| priority | int 1-99 | 50 by default; a stored value outside reads as 50 |
| device_id | text | `photofinish-` and 12 hex digits, made at random; never edited, never the chronometer's |
| device_host, device_path | text | the computer's name and the folder's path the id was made for; another one at start: a new id |
| revision | int | raised and saved before a snapshot is sent; only grows |
| sent | object | the last snapshot the site took: its lines' digest, address, token's digest, point and priority |
| clear | object, none | an old target to empty (address, token, point, revision), kept until the site takes it |

## Sidecar (the output's name by `side_file(output, "source")`)

`device_id`, `priority`, `stream=crossings`, `point` -- the format of FinishProtocolGeneratorPython
`specs/002-source-priorities/contracts/local-sources.md`.
