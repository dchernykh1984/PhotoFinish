# Research: decisions of the plan and their reasons

Facts about the program are from its code on 2026-12-14 (main 70b3702); about the site, from cycling-site
`api/endpoints/timings.py` on the same day.

## R1. The settings

- **Decision**: a `site` object in `data/session.json`: `url`, `token`, `point` (0 the finish line, 1-10000 a
  control point, the site's range; 0 by default), `priority` (1-99, 50), the computer's own id and the folder's
  path it was last used on, and `released`, the target the referee let the output go to (R2).
  - **The device id** is made once, at random (`photofinish-` and 12 hex digits), never the chronometer's
    (FR-008), and kept in a file of its own, `data/site_device.txt`, written when it is made and never otherwise:
    it moves with the folder, and a session moved aside as broken (`session.load`, which also loses the output's
    path) keeps it. It is shown, not typed.
  - **A copy or a move**: the computer's own id -- Windows' `MachineGuid`, the Mac's `IOPlatformUUID`, Linux's
    `/etc/machine-id`, not its network name, which a Mac changes with the network -- and the folder's path are
    stored at the first start of this version without a question, and afterwards only by the question's answer. When
    either differs, the window asks whether this is the same PhotoFinish moved -- a new disk, a drive's new letter,
    a laptop swapped -- or a second one copied from it: at start when the site section is set, and at the OK that
    sets it, before anything is released. The same keeps the id, stores the new ones, writes the sidecar and makes
    the start's snapshot it held back; a second makes a new id (spec, edge case "two PhotoFinish computers on one
    line"). The question comes once the window is shown and the recorders are started: they never wait for it. Until
    it is answered nothing is sent and no sidecar is written. Without the site nothing is asked, and nothing is
    stored beyond what the first start stored: the program works as today (FR-007), and a copy made before the site
    was set is still asked when it is.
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
  - when an output is opened, at start too, and whenever the snapshot differs from `sent`, the last one the
    site took (its lines' digest and its target) -- a list corrected offline, closed and opened again goes up at
    start --, and from `refused`, the last one the site refused with 400 or 422, which waits for a change;
  - only to the released target (below): a snapshot for any other is not made;
  - no snapshot while no output is open (none chosen, or one held a moment by another program): the site keeps
    what it has. An empty `items` goes only after a change of the output that leaves it with no line -- `emptied` is
    kept until the site takes it, so a restart sends it then too -- or to empty an old target; an output opened
    empty with no such change never empties the site's stream, as the chronometer's re-send never does.
- **The target and the referee's word**: a target is the address, the token, the point, the device id and the
  output's path together, as the chronometer's target names its file. Nothing goes to a target until the referee
  releases it: a new target -- the section's OK changing the address, the token or the point; another output chosen;
  a new device id -- asks "Send <output> (<n> lines) to <address>, token <its first characters>, <point> now?" --
  the site's exchange names no event by its token. Yes releases it and stores it as `site.released`; No sends
  nothing, and the section says so with a "Send" button that releases it later. A change of the output does not
  release a target: following the input fills a new output at once. At start only the released target is sent to --
  last week's output never lands in this week's event, and a copy's output goes only on its referee's word.
- **The old target**: an old stream is offered for removal only when it is another stream of the site's -- the
  address normalized (scheme, `www.`, the trailing `/` aside), the token read as the UUID it is (case, hyphens and
  braces aside), or the point differs, under the same device id. The output's path never counts: a new output under
  the same token and point goes to the same stream, which its lines replace. A new device id never offers it: the
  old id's stream belongs to the other computer that writes as it. When the old stream holds lines from this device,
  the same question asks whether to remove them there. Remove: an empty snapshot goes to it once the new target has
  taken its first snapshot -- a new target not released, or refused, holds the clear until it has, or a day --
  (`clear`, a list in the upload's state, each entry with its device id); its revision is taken from the counter
  when it is sent, as any snapshot's; each is tried like any upload, and is dropped -- said in the status bar and
  the window's log -- on 401, 403 or 404 (the old event gone or not open to the token), on 409, after a day, when
  its target becomes the current one again (the referee set the old point back; while the question about that
  stream waits, none of it goes), or with a new device id, whose old device's streams it names: a clear never
  empties the stream being sent to, nor goes as a device this PhotoFinish no longer is. The box ticked stands
  whatever the answer to the question.
- **The upload's state** -- the revision, `sent`, `refused`, `clear` and `emptied` (its target and output's path,
  saved the moment a change empties the list, not at the debounce, and cleared by any snapshot the site takes for
  that target) -- lives in a file of its own,
  `data/site_state.json`, written in one step on the window's thread -- not in the session, which the recorders read
  at start and which a busy finish would otherwise rewrite every few hundred milliseconds. The session keeps the
  settings and `released`, which change on the referee's word only.
- **A state file that cannot be read** is moved aside as a broken session is, with a line in the log, and the
  upload starts from nothing: the revision comes back by a 409's read-back; the program starts whatever it holds.
- **The revision** is raised and saved there before the snapshot goes to the uploader, as the chronometer does,
  and never falls below a 2xx answer's `client_revision`. When it cannot be saved, the snapshot is not sent, the
  section says so, and the save is tried again every 30 s while the snapshot waits. The uploader's thread sends and
  hands the answer back to the window by a signal; the window saves `sent`.
- **The answers**:
  - 2xx with the site's answer (`device_id`, `count`, `client_revision`): sent. A redirect is not followed and a
    2xx without that answer -- a Wi-Fi sign-in page -- is a failure ("the address answers with something else").
  - 409, the site holding a newer revision or another snapshot at this one: the revision is read back with `GET`
    of the stream, as the site's exchange offers for a lost counter; the window sets the revision to the larger
    of its own and the site's, plus one, saves it, and the newest snapshot for that target goes with it, a waiting
    one of a lower revision for that same target dropped (a clear is another target and stays). A `GET` that fails
    is a failure like any other -- tried again after the pause, nothing re-sent at the old revision, and not
    counted as a 409. After a 409 the uploader sends nothing more to that target until the window hands it the
    snapshot with the recovered revision; a second 409, for a snapshot sent at or above that revision within ten
    minutes, means another computer writes as this device: sending stops, and the section offers a new device id.
  - 400 or 422 (a line too long, too many lines, a value the site refuses): this snapshot is not sent again -- kept
    as `refused` --; the next change or the section's OK makes another; the section says why.
  - 401, 403 or 404 (a wrong token, an event not yet approved or gone): tried again every minute and at once on
    the section's OK.
  - Anything else, no answer, or a try over its time (10 s to connect, 20 s for the answer): tried again after 2,
    5, 10 and 20 s, then every 30 s; a newer snapshot is tried at once and starts the pauses again. So the latest
    state is on the site within a minute of the network's return (SC-002), a name lookup that hangs apart -- the
    standard library gives it no time limit, a known limit.
  - HTTPS through certifi's certificates, as the program's own download does (`app/analysis/models.py`: a frozen
    build may not find the system's).
- **What the referee sees**: the section shows the last answer -- "sent at 12:34:56", "waiting: <reason>",
  "refused: <reason>" --, and a permanent label in the status bar shows it while it is not "sent"; the status bar
  says a change of it once (`_say`); `data/window.log` gets a line through
  the log `main.py` opens, handed to the window, built from the code and the reason and never from the address with
  its token, as the chronometer builds its errors.
- **Closing**: the window waits up to 3 s for a send in flight; what was not sent goes at the next start
  (`sent` differs). The uploader's thread is a daemon.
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
- **A failure** to write it is a line in the window's log and the status bar, said once, and tried again two
  seconds on while it fails, as the chronometer does; it sits outside `_open_output`'s `try`, so the output opens
  whatever happens to the sidecar.
- **A control point**: its referee sets the point in the section; a sidecar naming another point than its folder
  is read by the generator as the folder's point, with a warning (FinishProtocolGeneratorPython
  `specs/002-source-priorities/contracts/local-sources.md`).
- **A meeting run from files**: PhotoFinish's output is the stream's file itself -- the generator's finish file --,
  with its sidecar as the file's own (`finish.source.txt` beside `finish.txt`); put into a sub-folder beside the
  chronometer's file, it shares lines with that file and the generator takes it as written into it, so none of its
  corrections would count (FinishProtocolGeneratorPython research R4, rule 2). With the site, the generator fetches
  PhotoFinish's stream into a file of its own: it must never fetch into the file PhotoFinish writes. The README's
  Files table says both.
- **Why**: the protocol generator's contract, shared by every timing program (FR-006).

## R4. Two sources of the same crossings

- The chronometer whose file PhotoFinish reads uploads its own marks; PhotoFinish's corrected lines are another
  device's marks of the same crossings. The generator keeps the smaller priority's -- when its "Minimal lap time"
  is set, which makes two marks of one rider one crossing; with it empty every crossing is two marks (its FR-003):
  the referee sets the photo finish's number smaller where its times are to win, and the generator's "Minimal lap
  time". The section's hint says both (spec, Assumptions).
- **The chronometer's raw marks stay off the site** (the maintainer, 2026-12-14): through the site the generator
  weighs marks of one number at one point within "Minimal lap time", so a crossing the referee deleted in
  PhotoFinish, or a number corrected (15 to 51), would leave the chronometer's own mark standing with nothing to
  outrank it. Where PhotoFinish corrects a chronometer's crossings, that chronometer sends nothing to the site: its
  referee leaves its site section empty, and PhotoFinish's stream is the line's. The section's hint says so.
- Two PhotoFinish computers on one line are two devices. At equal priorities the generator keeps both marks, as
  for two chronometers today; the referees give the one to win the smaller number.
