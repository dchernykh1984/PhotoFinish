# Research: decisions of the plan and their reasons

Facts about the program are from its code on 2026-12-14 (main 70b3702).

## R1. The settings

- **Decision**: a `site` object in `data/session.json`: `url`, `token`, `point` (0 the finish line), `device_id`,
  `priority` (1-99, 50), `revision` (the last sent). `device_id` is made once, a random id, when the section is
  first used, and is never the chronometer's (FR-008). The token is kept as the other settings are, shown
  masked, never written to the log or a journal. Keys this version does not know stay as they are
  (`app/session.py`).
- **Why**: one copy of the folder serves one event (Constraints); the session is what a restart resumes.

## R2. What is sent, and when

- **Decision**: after every write of the output file (`OutputList._write`), the uploader is told; 400 ms after
  the last of a burst it reads the output file as written, decodes it as the program reads files (UTF-8, then
  cp1251, then Latin-1), and sends its lines as the device's snapshot of its point -- `finish-times` for point 0,
  `remote-points` otherwise -- with `device_id`, `priority` and the next revision. A change of the priority, the
  point or the device id sends again at once with a new revision and the same lines.
- **Retries**: a failure is a line in the window's log and is tried again after a growing pause (5 s up to
  5 minutes); a newer snapshot replaces one waiting. A 400 or 401 stops the tries until the settings change, and
  the section says why.
- **Why**: the chronometers' exchange, so the site keeps the newest snapshot once and a repeat changes nothing
  (FR-002).

## R3. The sidecar

- **Decision**: beside the output file `<stem>.txt`, `<stem>.source.txt` with `device_id`, `priority`,
  `stream=crossings` and `point`, written in one step (`app/files.write_in_one_step`) when the output is chosen,
  and when the priority, the point or the device id changes (FR-006).
- **Why**: the protocol generator's contract, shared by every timing program; a meeting run from files has the
  photo finish's priority too.

## R4. Two sources of the same crossings

- The chronometer whose file PhotoFinish reads uploads its own marks; PhotoFinish's corrected lines are another
  device's marks of the same crossings. The generator keeps the smaller priority's: the referee sets the photo
  finish's smaller where its times are to win. The section's hint says so (spec, Assumptions).
