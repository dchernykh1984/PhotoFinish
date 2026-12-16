# Implementation Plan: PhotoFinish sends its crossings to the site, with a priority of its own

**Branch**: `docs/site-upload-spec` | **Date**: 2026-12-14 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/015-site-upload/spec.md`

**Status**: Built in this pull request, at the maintainer's word of 2026-12-16 ("implement the other apps"); the
plan, made at their word of 2026-12-14, says what the code does.

## Summary

PhotoFinish gets a site section in its session -- the site's address, the event's token, the point it stands on,
its own device id and its priority -- and an uploader of its own that sends the output list to the site after
every change, when an output is opened and at start until the site has its latest state, as a whole snapshot
with a revision that only grows, in the timing programs' exchange. Beside the
output file it writes the sidecar every timing program writes, naming its device, priority and point, so a
meeting run from files has priorities too. The output file, its journal and its copies stay the record and do not
change; the upload is best effort, off a thread of its own, and nothing waits for it (constitution II, III).
The exchange is the site's (cycling-site `specs/447-online-judge/contracts/timing-streams.md`), the sidecar the
protocol generator's (FinishProtocolGeneratorPython `specs/002-source-priorities/contracts/local-sources.md`),
the rules of a priority the chronometers' (ChronometerPython `specs/004-source-priority/`). Decisions in
[research.md](research.md), the settings and files in [data-model.md](data-model.md), the exchanges in
[contracts/](contracts/), the proofs in [quickstart.md](quickstart.md).

## Technical Context

**Language/Version**: Python 3.14, PySide6, run through `uv` (the program as it is).

**Primary Dependencies**: none new: HTTP through the standard library, as the other timing programs.

**Storage**: `data/session.json` gains a `site` object (the settings and `released`); `data/site_state.json` the
upload's state; `data/site_device.txt` the device id; one sidecar beside the output file.

**Testing**: pytest with the 90% gate; the uploader with a stubbed transport, no network; a Qt-level test of the
site section through the `win` fixture.

**Target Platform**: Windows, macOS (Apple Silicon), Linux, portable builds.

**Project Type**: desktop application.

**Performance Goals**: an upload of a few thousand lines in the background, never in the window's thread; a
burst of changes is one upload (debounced, as the chronometer does).

**Constraints**: the race needs no internet (constitution, Constraints): the upload is optional and best effort;
the output file is never held up or changed by it.

**Scale/Scope**: one output list, one stream, one sidecar.

## Constitution Check

*GATE: passed before Phase 0; re-checked after Phase 1 -- one amendment to name, below.*

| Principle | How the plan keeps it |
| --- | --- |
| I. The source is never touched | The chronometer's file is not read any differently; the upload sends PhotoFinish's own output. |
| II. Timing never depends on PhotoFinish | The chronometer goes on uploading its own marks; the site keeps both devices, and the generator chooses by priority. |
| III. Every change is on disk and traceable | The upload sends the lines PhotoFinish wrote, handed over after the write; it never reads or writes the output file, and its call comes after the files are written, past `_change`'s rollback and before the journal's entry. An upload is not a change: not journaled; its state is shown in the section, its failures logged without the token. |
| IV. The line format is a shared contract | No line format changes; the sidecar is the shared contract every timing program writes. |
| V. Sub-frame time, labelled | Unchanged: the output's lines are sent as they are. |
| VI. Recording outlives the editor | The uploader lives in the window's process and never touches the recorders; only the window's thread saves the session they read. |
| VII. Behaviour is proven by tests | Each part has its test; the window's change a Qt-level one. |
| VIII. Plain, attributable history | One-line commits, a pull request, no AI credit. |

**Constraints, "offline first"**: the constitution says nothing PhotoFinish does at the race needs the internet.
Sending to the site does not change that -- without a network nothing is sent and nothing is lost -- but it is a
new use of the network, as downloading a model was. The plan's first task proposes a MINOR amendment naming it
(sending the output to the site, optional and best effort), for the maintainer's word.

## Project Structure

### Documentation (this feature)

```text
specs/015-site-upload/
  spec.md
  plan.md               this file
  research.md
  data-model.md
  quickstart.md
  contracts/
    upload.md           what is sent, when, and what the answers do
    sidecar.md          what is written beside the output file
```

### Source Code (repository root)

```text
app/site_upload.py      new, Qt-free: the settings' checks, the device id and the computer's, the target and the
                        snapshot with its digest, the sidecar's name and text, the upload's state, what each answer
                        means and what it changes in the state, the uploader thread with its timeouts and pauses
app/widgets/site.py     new: "Site..." -- address, token (masked), point, priority, the device id shown, taken on
                        OK, Send and New device id --; the questions on a moved or copied folder and on a new
                        target; the uploader's answers by a signal; the last answer's state; the sidecar
app/output_list.py      + a call in `_change` after the files are written and in `check_outside` after its write
                        back, handing the bytes over; it cannot raise
app/main_window.py      + the "Site..." button, the status bar's label, the output opened handed on, closing
                        waiting up to 3 s; the site's section kept in the session as its other settings are
app/main.py             + the window log handed to the window
specs/app/README.md     + the Site section; the sidecar, `site_state.json` and `site_device.txt` in the Files
                        table, and the output used as the stream's file itself for a meeting run from files
tests/                  test_site_upload (settings, device id, targets, sidecar, state, every answer, the uploader,
                        the transport against a local server); test_site_window (the window, the questions, the
                        answers, the sidecar and closing, through a stub of the site)
```

**Structure Decision**: one Qt-free module carries the feature (constitution VII); the window and the output list
gain a call each.

## The order of work

1. The constitution's amendment, for the maintainer's word.
2. One pull request: settings, uploader and sidecar together. It can be merged before the site knows the
   priority (the site ignores an unknown field) and before the generator reads the sidecar.

## Complexity Tracking

| Item | Why needed | Simpler alternative rejected because |
| --- | --- | --- |
| An amendment of the constitution's "offline first" | The maintainer asked that PhotoFinish write to the site (2026-12-14) | Leaving the constitution as it is would let the next reader take the upload for a breach |
