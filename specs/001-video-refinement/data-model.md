# Data model: live finish video and the referee's list of crossings

## Event folder (next to the program, `app/paths.py`)

```text
data/session.json                  the session (below)
temp/<stem>-<place>/<stamp><suffix> the output as a change left it, a copy a change;
                                   <place>: six hex of the output's path
video/<camera id>/
  recorder.json                    the recorder's heartbeat and state
  recorder.lock                    held locked while a recorder runs
  stop.request                     present while the window asks the recorder to stop
  <YYYYmmdd-HHMMSS>-<n>.mkv        a closed segment
  <YYYYmmdd-HHMMSS>-<n>.times      its frames: "<pts> <time ms>" per line
  current.mkv, current.times       the segment being written
  segments.txt                     the closed segments' names, one a line, as they closed
  crashed-<ms>.mkv, .times         a segment a crash left open, kept as it was, not shown
  crashed.name                     the stamp a crash kept aside takes, written before its renames
  recovered.mkv, .times, .name     a recovery under way: its copy, its times, the name it takes
  closing.name                     the name a close gives, written before its two renames
  reading.crash                    there while a crash is read: one that kills is read once
  gaps.txt                         "<from ms> <to ms> <reason>" per gap
<output file>                      chosen by the referee
<output file>.state.json           origin and marks of each output line, the input as last taken
<output file>.journal.txt          one JSON object per change
<output file>.outside-<stamp>      a version of the output something else wrote, kept
<output file>.state.json.broken-<stamp>  a state that could not be read, kept
```

## Camera

| Field | Meaning |
| --- | --- |
| `id` | folder name, `cam1`, `cam2`... |
| `name` | shown to the referee |
| `connection` | `usb`, `rtsp`, `rtmp`, `test`, `file` |
| `settings` | per connection: `device`, `width`, `height`, `fps` (`usb`); `url`, `transport` `tcp` or `udp` (`rtsp`); `port`, `path` (`rtmp`); `fps`, `width`, `height`, `scene` (`test`); `path` (`file`) |
| `finish_line` | `[[x1, y1], [x2, y2]]`, 0-1 image coordinates: the camera's own line, used when `own_line` (specification 006) |
| `own_line` | true: the camera keeps `finish_line`; false: it follows the session's common line. Missing (a session from before): any line drawn but the centre is its own |
| `offset_ms` | added to this camera's frame times to put it on the first camera's timeline |
| `record` | false for a file opened after the race |
| `zone` | `[[x1, y1], [x2, y2]]`, two corners in 0-1 coordinates where riders are looked for (specification 002); default a band around the finish line |

## Frame

`camera`, `segment`, `pts`, `ms` (time on the camera's clock), `video_ms = ms + offset_ms`.

## Input line (in memory)

`text` (the line without its line break) and, when the chronometer changed it since it was taken,
`taken`: the content taken, which the output keeps until the referee copies the change. A line
gone from the input is marked on its output line (`removed_from_input`).

## Output line

| Field | Meaning |
| --- | --- |
| `text` | `number#time#action#`, as written to the output file |
| `origin` | `{"input": <the input text taken>}`, `{"added": true}`, or `{"outside": true}` for a line found in the file when it was chosen |
| `method` | `input`, `frame`, `interpolated`, `hand`, `typed`; `outside` for a line found in the file |
| `removed_from_input` | the input line it came from is gone |

The output file is the `text` of every line, sorted by time, stable; lines without a readable time
follow, in the order they were taken. Every change writes the state first, then the output file,
then its journal entries: after a crash between the two files, the state is ahead and writes the
file again at the next start. A change that cannot be written writes the state back as it was and
leaves nothing in the journal.

## Session (`data/session.json`)

```json
{
  "version": 1,
  "input": "path as chosen",
  "output": "path as chosen",
  "summer_time": false,
  "finish_mode": false,
  "source_offset_ms": 0,
  "finish_line": [[0.5, 0.0], [0.5, 1.0]],
  "cameras": [{"id": "cam1", "name": "Side", "connection": "test", "settings": {},
               "finish_line": [[0.4, 0.0], [0.4, 1.0]], "own_line": false,
               "offset_ms": 0, "record": true}],
  "analysis": {"on": false, "model": "", "crossings": true}
}
```

A file chosen is kept by its path from the program's folder, out of it too (`../`), so that a copy of
the folder for the next event uses its own file; one on another drive or volume by its whole path.

`finish_line` at the top is the common line every camera without `own_line` times on
(specification 006); missing, the vertical centre line.

## Output state (`<output file>.state.json`)

```json
{
  "version": 1,
  "lines": [{"text": "15#20389 11:35:29.594#nextLap#",
             "origin": {"input": "15#20389 11:35:29.615#nextLap#"},
             "method": "frame", "removed_from_input": false, "encoding": "utf-8"}],
  "input_taken": ["15#20389 11:35:29.615#nextLap#"],
  "removed_input": [],
  "output_before": "<sha256 of the output file as the list wrote it before its last write>"
}
```

`removed_input` holds the input lines whose crossing the referee removed: such a line is not
taken again when it leaves the input and comes back. `output_before` tells, at the next start,
the file a crash left between the state and the output (brought up to the state) from a file
changed outside (kept beside it and journaled). An outside version whose write-over a crash cut
short is that second kind: journaled at the next start, in the backup it already has.
