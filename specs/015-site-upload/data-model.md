# Data model

## `site` in `data/session.json`

| Key | Type | Rule |
| --- | --- | --- |
| url | text | `http://` or `https://` only; empty: nothing is sent |
| token | text | the event's token; never logged |
| point | int 0-10000, none | 0 the finish line (the default), n a control point; a stored value outside reads as not set |
| priority | int 1-99 | 50 by default; a stored value outside reads as 50 |
| device_host, device_path | text | the computer's own id and the folder's path, stored at the first start and afterwards only by the answer to R1's question |
| released | object, none | the target the referee let the output go to: address, digest of the token read as a UUID, point, device id, the output's path |

## `data/site_state.json` -- the upload's state, written in one step on the window's thread

| Key | Type | Rule |
| --- | --- | --- |
| revision | int | raised and saved before a snapshot is sent; only grows |
| sent | object | the last snapshot the site took: its lines' digest and count, device id, address, digest of the token read as a UUID, point, output path, priority, and when it took it |
| refused | object, none | the last snapshot the site refused with 400 or 422 (its lines' digest and target): not sent again until a change, or the section's OK |
| clear | list | old targets to empty (address, token, point, device id, since), each until the site takes it, it is refused, a day passes, its stream is the one sent to again, or a new device id replaces the one it names; its revision is taken from the counter when it is sent |
| emptied | object, none | the target and output's path a change left with no line, saved at once; cleared by any snapshot the site takes for that target |
| stopped | bool | a second 409 within ten minutes: another computer writes as this device; sending stays stopped over a restart until a new device id |

## `data/site_device.txt`

The device id, `photofinish-` and 12 hex digits, made once at random -- never typed, never the chronometer's --
and written only when it is made: a broken session keeps it.

## Sidecar (the output's name by `side_file(output, "source")`)

`device_id`, `priority`, `stream=crossings`, `point` -- the format of FinishProtocolGeneratorPython
`specs/002-source-priorities/contracts/local-sources.md`.
