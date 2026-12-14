# Research: decisions of the plan and their reasons

Facts about the program are from its code on 2026-12-14 (main 70b3702); about the site, from cycling-site
`api/endpoints/timings.py` on the same day.

## R1. The settings

- **Decision**: a `site` object in `data/session.json`: `url`, `token`, `point` (0 the finish line, 1-10000 a
  control point, the site's range), `priority` (1-99, 50), and the device's own `device_id` with the computer's
  name and the folder's path it was last used on.
  - **The device id** is made once, at random (`photofinish-` and 12 hex digits), never the chronometer's
    (FR-008), and moves with the folder. It is shown, not typed.
  - **A copy or a move**: at start, when the computer's name or the folder's path is not the one stored, the
    window asks once whether this is the same PhotoFinish moved -- a new disk, a drive's new letter, a laptop
    swapped -- or a second one copied from it. The same keeps the id and stores the new name and path; a second
    makes a new id (spec, edge case "two PhotoFinish computers on one line"). Nothing is sent before the answer.
  - **A session moved aside as broken** (`session.load`) starts from the defaults; the id is then taken back from
    the output's sidecar when it names a `photofinish-` id, so a broken session leaves no second stream on the site.
  - **The section** is a dialog of its own ("Site..."), its values taken on OK: a half-typed address, token or
    point is never used. The point and the priority serve a meeting run from files too, with no address set.
  - **Old or odd values**: a stored priority outside 1-99 reads as 50, with a line in the log (the chronometers'
    rule); a stored point outside 0-10000 reads as not set -- nothing is sent and no sidecar written until the
    dialog sets it, and the section says why: a control point's crossings never go up as the finish line's. The
    dialog takes nothing outside the ranges. Keys this version does not know stay as they are (`app/session.py`).
  - **The token** is kept as the other settings are, shown masked, never written to a log or a journal.
- **The session is saved only on the window's thread** (`_save_session`), as today: the uploader's thread never
  writes it -- `files.write_in_one_step` uses one temporary name, and the recorders read the session when they
  start.
- **Why**: one copy of the folder serves one event (Constraints); the session is what a restart resumes.

## R2. What is sent, and when

- **A snapshot**: the lines PhotoFinish wrote, handed over by the call that follows the write -- never read back
  from the disk, so another program's version of the file is never sent --, decoded line by line as the program
  reads files (UTF-8, then cp1251, then Latin-1), with `device_id`, `priority` and the next revision, to
  `finish-times` for point 0 or `remote-points` with `point_number` otherwise. The lines go as the output holds
  them: their times on the chronometer's scale, `finish` and `nextLap` as written, whatever finish mode and the
  summer-time switch made of them -- the upload changes nothing in them.
- **When one is made** (on the window's thread, 400 ms after the last of a burst):
  - after a change of the output is written -- the call sits in `OutputList._change` after `_write` and
    `_keep_copy`, before the journal's entry, so a journal that refuses (`JournalError`) does not hold the upload
    back; and after `check_outside` writes the list's own version back. It only hands the lines over and cannot
    raise;
  - when an output is opened or chosen anew, at start too, and whenever the snapshot differs from `site.sent`, the
    last one the site took (its lines' digest, its device id, address, token, point and priority) -- a list
    corrected offline, closed and opened again goes up at start;
  - no snapshot while no output is open (none chosen, or one held a moment by another program): the site keeps
    what it has. An empty `items` goes only when the output itself holds no line, or to empty an old target.
- **A new target** (address, token or point, on OK): nothing goes there by itself -- last week's output still
  chosen must not land in this week's event. The window asks: send the output (its name and its number of lines)
  there now, or with its next change; and, when the old target holds lines from this device, whether to remove
  them there. Remove: an empty snapshot goes to the old target beside the new target's sends, never before them
  (`site.clear`, a list kept in the session); each is tried like any upload, and is dropped -- said in the section
  -- on 401, 403 or 404 (the old event gone or not open to the token), on 409, or after a day.
- **The revision** is raised and saved in the session before the snapshot goes to the uploader, as the chronometer
  does; when the session cannot be saved, the snapshot is not sent and the section says so. The uploader's thread
  sends and hands the answer back to the window by a signal; the window saves `site.sent`.
- **The answers**:
  - 2xx with the site's answer (`device_id`, `count`, `client_revision`): sent. A redirect is not followed and a
    2xx without that answer -- a Wi-Fi sign-in page -- is a failure ("the address answers with something else").
  - 409, the site holding a newer revision or another snapshot at this one: the revision is read back with `GET`
    of the stream, as the site's exchange offers for a lost counter, and the snapshot goes again with the site's
    revision plus one. A second 409 within ten minutes of such a recovery means another computer writes as this
    device: sending stops, and the section offers a new device id.
  - 400 or 422 (a line too long, too many lines, a value the site refuses): this snapshot is not sent again; the
    next change or the section's OK makes another; the section says why.
  - 401, 403 or 404 (a wrong token, an event not yet approved or gone): tried again every minute and at once on
    the section's OK.
  - Anything else, no answer, or a try over its time (10 s to connect, 20 s for the answer): tried again after 2,
    5, 10 and 20 s, then every 30 s; a newer snapshot is tried at once and starts the pauses again. So the latest
    state is on the site within a minute of the network's return (SC-002), a name lookup that hangs apart -- the
    standard library gives it no time limit, a known limit.
  - HTTPS through certifi's certificates, as the program's own download does (`app/analysis/models.py`: a frozen
    build may not find the system's).
- **What the referee sees**: the section shows the last answer -- "sent at 12:34:56", "waiting: <reason>",
  "refused: <reason>" --; the status bar says a change of it once (`_say`); `data/window.log` gets a line through
  the log `main.py` opens, handed to the window, built from the code and the reason and never from the address with
  its token, as the chronometer builds its errors.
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
  With no site settings it is written too: the device id exists from the first start. With the point not set
  (R1) it is not written.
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
