# Data model

## `site` in `data/session.json`

| Key | Type | Rule |
| --- | --- | --- |
| url | text | `http://` or `https://` only; empty: nothing is sent |
| token | text | the event's token; never logged |
| point | int >= 0 | 0 the finish line, n a control point |
| device_id | text | made once, random; not the chronometer's |
| priority | int 1-99 | 50 by default |
| revision | int | the last sent; only grows |

## Sidecar (`<output stem>.source.txt`)

`device_id`, `priority`, `stream=crossings`, `point` -- the format of FinishProtocolGeneratorPython
`specs/002-source-priorities/contracts/local-sources.md`.
