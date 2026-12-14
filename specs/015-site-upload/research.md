# Research: decisions of the plan and their reasons

Facts about the program are from its code on 2026-12-14 (main 70b3702); about the site, from cycling-site
`api/endpoints/timings.py` on the same day.

## R1. The settings

- **Decision**: a `site` object in `data/session.json`: `url`, `token`, `point` (0 the finish line, 1-10000 a
  control point, the site's range), `priority` (1-99, 50), and the device's own `device_id` with the computer's
  name and the folder's path it was made for.
  - **The device id** is made at the first start of this version, at random (`photofinish-` and 12 hex digits),
    never the chronometer's (FR-008). At every start, when the computer's name or the folder's path differs from
    those stored with it, a new one is made and the section says so: a folder copied to a second computer is a
    device of its own (spec, edge case "two PhotoFinish computers on one line"). It is shown, never edited.
  - **The section** is a dialog of its own ("Site..."), its values taken on OK: a half-typed address, token or
    point is never used. The point and the priority serve a meeting run from files too, with no address set.
  - **Old or odd values**: a stored priority outside 1-99 reads as 50, a point outside 0-10000 as 0, each with a
    line in the window's log (the chronometers' rule); the dialog takes nothing outside them. Keys this version
    does not know stay as they are (`app/session.py`).
  - **The token** is kept as the other settings are, shown masked, never written to a log or a journal.
- **The session is saved only on the window's thread** (`_save_session`), as today: the uploader's thread never
  writes it -- `files.write_in_one_step` uses one temporary name, and the recorders read the session when they
  start.
- **Why**: one copy of the folder serves one event (Constraints); the session is what a restart resumes.

## R2. What is sent, and when

- **A snapshot**: the output file's lines as written, decoded as the program reads files (UTF-8, then cp1251,
  then Latin-1, line by line), with `device_id`, `priority` and the next revision, to `finish-times` for point 0
  or `remote-points` with `point_number` otherwise.
- **When one is made** (on the window's thread, 400 ms after the last of a burst):
  - after a change of the output is done -- the call comes after `OutputList._change` returns, outside its
    `try`, and after `check_outside` writes the list's own version back; it only hands the lines over and cannot
    raise;
  - when an output is opened or chosen, at start too;
  - when the section's OK changes it;
  - whenever the snapshot differs from `site.sent`, the last one the site took (its lines' digest, its target,
    its priority) -- so a list corrected offline, closed and opened again goes up at start, and an output chosen
    anew replaces the previous one's lines.
- **The revision** is raised and saved in the session before the snapshot goes to the uploader, as the
  chronometer does: it is never lost. The uploader's thread sends and hands the answer back to the window by a
  signal; the window saves `site.sent`.
- **A new target** (address, token or point) while the old one holds lines from this device: the window asks
  once whether to remove them there. Yes: an empty snapshot with the next revision goes to the old target first,
  kept in the session as `site.clear` until the site takes it (the site keeps a stream until a larger revision
  replaces it, and an empty one is a snapshot like another). No: they stay -- a computer moved from the finish to
  a control point keeps the first day's crossings on the site.
- **The answers**:
  - 2xx with the site's answer (`device_id`, `count`, `client_revision`): sent. A redirect is not followed and a
    2xx without that answer -- a Wi-Fi sign-in page -- is a failure ("the address answers with something else").
  - 409: the site holds a newer revision from this device id than this computer gave it, and the revision is
    never lost here, so another copy of PhotoFinish writes as this device: a new device id is made, the section
    says so, and the list goes under it; the old stream is left to its writer.
  - 400 or 422 (a line too long, too many lines, a value the site refuses): this snapshot is not sent again; the
    next change or the section's OK makes another; the section says why.
  - 401, 403 or 404 (a wrong token, an event not yet approved or gone): tried again every 5 minutes and at once
    on the section's OK.
  - Anything else, no answer, or a timeout (10 s to connect, 60 s for the answer): tried again after 2, 5, 10
    and 20 s, then every 30 s, so the latest state is on the site within a minute of the network's return
    (SC-002); a newer snapshot replaces one waiting.
- **What the referee sees**: the section shows the last answer -- "sent at 12:34:56", "waiting: <reason>",
  "refused: <reason>" --; the status bar says a change of it once (`_say`); `data/window.log` gets a line, built
  from the code and the reason and never from the address with its token, as the chronometer builds its errors.
- **Closing**: the window waits up to 3 s for a send in flight; what was not sent goes at the next start
  (`site.sent` differs). The uploader's thread is a daemon.
- **Why**: the chronometers' exchange, so the site keeps the newest snapshot once and a repeat changes nothing
  (FR-002); a failure is shown and tried again (FR-003).

## R3. The sidecar

- **Decision**: beside the output file, named as the chronometers name it (ChronometerPython
  `device_files.side_file(output, "source")`: `finish.txt` -> `finish.source.txt`, `finish.day1` ->
  `finish.day1.source.txt`), with `device_id`, `priority`, `stream=crossings` and `point`, written in one step
  (`app/files.write_in_one_step`):
  - when an output is opened -- at start too -- and the sidecar is missing or names other values;
  - after the section's OK changes the priority or the point, and after a new device id.
  With no site settings it is written too: the device id exists from the first start.
- **A failure** to write it is a line in the window's log and the status bar, tried again at the next start or
  change; it sits outside `_open_output`'s `try`, so the output opens whatever happens to the sidecar.
- **A control point**: its referee sets the point in the section; a sidecar naming another point than its folder
  is read by the generator as the folder's point, with a warning (FinishProtocolGeneratorPython
  `specs/002-source-priorities/contracts/local-sources.md`).
- **Why**: the protocol generator's contract, shared by every timing program (FR-006).

## R4. Two sources of the same crossings

- The chronometer whose file PhotoFinish reads uploads its own marks; PhotoFinish's corrected lines are another
  device's marks of the same crossings. The generator keeps the smaller priority's: the referee sets the photo
  finish's smaller where its times are to win. The section's hint says so (spec, Assumptions).
- Two PhotoFinish computers on one line are two devices. At equal priorities the generator keeps both marks, as
  for two chronometers today; the referees give the one to win the smaller number.
