# PhotoFinish - project guide for coding agents

Photo finish for offline race timing: a PySide6 desktop app in which the finish
referee checks the crossings a chronometer recorded against video from one or
more cameras and corrects their times. It reads the chronometer's files and
never writes to them; its corrections go to files of its own. Files are the
source of truth, and nothing at the race needs a network: a detection model is
downloaded when the referee chooses it, and again at start when it is missing --
from the YOLOX releases on GitHub -- and so is the number reader, from RapidOCR's
mirror on Hugging Face.

It records each camera in a process of its own that keeps recording when the
window is gone, follows the chronometer's results file, and keeps the referee's
crossings in an output file with a journal of every change. The camera is a
phone on a tripod running PhotoFinish Camera (`android/`, released with the
program), which pushes RTMP with each frame's moment on the recorder's clock; a
free streaming app works too. Action cameras were tried and dropped, their live
video being a low-quality preview.
`specs/app/README.md` describes the program as it works today; the feature
behind it is `specs/001-video-refinement/`, and the design discussion
ChronometerPython issue #49.

## Layout

| Path | What lives there |
| --- | --- |
| `app/main.py` | Entry point (`uv run python -m app.main`); `--recorder <camera id>` runs a camera's recorder instead of the window. |
| `app/main_window.py` | The Qt window: layout and wiring. |
| `app/widgets/` | Camera view, timeline, lists, camera dialog, number field, decode worker, sound player. |
| `app/lines.py` | Crossing lines and times, read with the older tools' encodings. |
| `app/session.py` | `data/session.json`: the files chosen, the cameras, the offsets. |
| `app/window_log.py` | `data/window.log`: the window's starts, the errors no handler took, a crash's stacks. |
| `app/output_list.py` | The output file, its state and its journal. |
| `app/input_follow.py` | The chronometer's file followed into the output. |
| `app/cameras.py` | Connections and what a camera's settings must be. |
| `app/recorder/` | The recorder process: sources, segments, test camera, launcher; the phone's clock exchange (`clock_sync.py`), frame moments (`frame_time.py`) and log (`phone_log.py`, kept in `video/<camera id>/phone.log`). |
| `android/` | PhotoFinish Camera, the phone app: Kotlin, its own Gradle build (see the `android-app` skill). |
| `app/video_index.py`, `app/decoder.py` | Recorded frames found by time; one decoded, the last ones kept. |
| `app/playback.py` | The frame due by the clock at a speed, forwards or backwards. |
| `app/sound.py` | A camera's sound from a moment, at a speed, the pitch kept. |
| `app/start_protocol.py` | The start numbers of a start protocol, for the number reader. |
| `app/interpolation.py` | The finish line and the caliper reading. |
| `app/shared_event.py` | Cameras in step on an event they all show. |
| `app/paths.py` | Resolves where data lives (see below). |
| `app/version.py` | The program's version, from `pyproject.toml`: a window replaces a recorder of another. |
| `tests/` | pytest; `conftest.py` holds the offscreen Qt fixtures. |
| `specs/` | Specifications; `specs/app/` is the program as built; the principles are in `.specify/memory/constitution.md`. |

Keep logic that is not UI - parsing timing lines, time and frame arithmetic,
writing corrections - in Qt-free modules under `app/`: that is what the
coverage gate measures.

## Where the app keeps its data

`app/paths.py:base_dir()` returns the folder that contains the runnable when
frozen (PyInstaller; on macOS the folder containing the `.app` bundle) and the
current working directory in development. Resolve every data file with
`app_path()`, so one copied folder per event keeps its own files: relative paths
are based on that folder, absolute paths stay unchanged, and config values keep
their original spelling; a file picked in a dialog inside that folder is kept from
it (`portable_path`). Finder may launch a macOS app with `/` as its working
directory.

Next to the program: `data/session.json` (the session), `data/window.log`
(the window's starts, the errors no handler took and a crash's stacks),
`video/<camera id>/`
(each camera's segments, frame times, gaps, its recorder's heartbeat and a
phone's log),
`temp/` (a copy of the output after each change) and `models/` (the detection
models downloaded). The output file the referee
chooses has `<output>.state.json` and `<output>.journal.txt` beside it. `data/`,
`video/`, `temp/` and `models/` are gitignored: run from the repository, the program writes
them there.

## The other timing tools

| Tool | Relation |
| --- | --- |
| ChronometerPython, ChronometerAndroid | Write the results file PhotoFinish reads: `number#time#action#`, the time as `D H:M:S[.mmm]` (days since 1970-01-01 in local standard time - no daylight-saving shift unless the desktop chronometer's summer-time option is on; hours, minutes and seconds not zero-padded; milliseconds, when recorded, always three digits). |
| FinishProtocolGeneratorPython | Reads the output file PhotoFinish writes - the referee's crossings - as a finish file, in the same format. |
| cycling-site | Not talked to; the chronometers upload, the generator publishes. |

The chronometer's files are input only: open them read-only and expect them to
grow while PhotoFinish has them open.

## Commands

```bash
uv sync                                  # install
uv run pre-commit install                # once per clone: checks at every commit
uv run python -m app.main                # run the app (never python app/main.py)
uv run pytest                            # tests, -n auto, coverage gate 90%
uv run pre-commit run --all-files        # everything CI's pre-commit job runs
cd android && ./gradlew ktlintCheck detekt lintDebug testDebugUnitTest koverVerify assembleDebug assembleRelease   # the phone app's gate (JDK 17, Android SDK)
```

`uv sync` installs the dev group by default (`tool.uv.default-groups = ["dev"]`);
the `build` group holds PyInstaller for the release builds.
Python is pinned to 3.14.

## Conventions

- **ASCII only.** A pre-commit hook rejects non-ASCII in `.py`, `.md`, `.yml`,
  `.toml`, `.json`, Kotlin and shell files (`CHANGELOG.md`, `uv.lock`, the vendored
  `android/gradlew` and Spec Kit's generated files are exempt). No typographic
  dashes, no quotes-as-glyphs, no Cyrillic in files -- except the phone app's
  Russian and Kazakh strings (`android/app/src/main/res/values-ru`, `values-kk`),
  which Android reads as written, as in ChronometerAndroid. Discussion happens in
  whatever language the user writes in.
- **LF line endings** everywhere, enforced by `.gitattributes` and pre-commit.
- **ruff** with a broad rule set (line length 88, bugbear, bandit, pathlib,
  pyupgrade, mccabe max-complexity 10) and **mypy**. Run them via pre-commit.
- **Conventional commits, one line, no body, no trailers.** `cz check` runs on
  every PR. Never add a `Co-Authored-By` line or assistant attribution to a commit,
  a PR body or an issue comment.
- **Every change ships with automated tests.** A fix or a behaviour change
  comes with a test that fails without it (`shipping-a-change`): Python with
  pytest, the window through Qt-level tests, the phone app with JVM unit tests
  under Kover's gate. Logic is kept out of the glue tests cannot drive -- the
  Qt window, Camera2 and the encoder -- so that it can be covered. A step CI
  cannot run -- the macOS build, a real camera -- is checked by hand, and the
  PR says how.
- **Coverage gate is 90%**, with `app/main.py` and `app/main_window.py` omitted
  from the measurement. UI handlers are still covered by Qt-level tests through
  the `win` fixture - add one there when you touch a handler.
- **Stay in scope.** If you spot an unrelated problem, report it and let the
  user decide.

## Specifications

Changes to a file format, what the referee sees or how PhotoFinish works with
the other timing tools start as a specification: see
[`specs/README.md`](specs/README.md) and the constitution in
[`.specify/memory/constitution.md`](.specify/memory/constitution.md). The Spec
Kit skills (`speckit-specify`, `speckit-plan`, `speckit-tasks`,
`speckit-implement` and the rest) drive that flow. A feature gets its
`specs/<NNN>-<name>/` -- spec, plan, tasks -- before it is built, and its tasks
are ticked as they are done; what changes in the program as it works goes into
`specs/app/README.md` in the same pull request.

## Skills

- `shipping-a-change` - branch, failing-first test, commit, PR, the seven checks.
- `local-gate` - the checks CI runs and the rules that fail a commit most often.
- `reviewing-a-change` - the failure modes that matter for this tool.
- `review-cycle` - review a branch or PR and land the fixes.
- `review-cycles` - a series of review cycles: severity, the table, when it has converged.
- `qt-window-tests` - how to test the PySide6 window.
- `trying-a-camera` - connecting a real camera and judging its video.
- `android-app` - PhotoFinish Camera: its gate, trying it with a recorder, its release.

Know-how the next change will need -- how something is tried, tested, reviewed
or released -- goes into a skill, in both `.claude/skills/` and
`.agents/skills/`, in the pull request that learned it; a new skill is listed
here in both guides.

## Release

release-please owns versioning: merging `feat:` or `fix:` commits to `main`
opens a release PR, and merging that cuts the tag, builds the portable apps for
every platform and PhotoFinish Camera's signed APK, and attaches them to the
GitHub release. Do not bump the version
in `pyproject.toml` by hand.

A release PR goes out only this way, never with `--admin`: approve its
pipeline (its runs wait for a maintainer, as release-please pushed its
commits), wait for the pipeline to go green and fix whatever is red, approve
the release PR and merge it, then wait for the release build to finish and
check its assets. The commands are in the `shipping-a-change` skill.

## Coding agent context

Codex reads this `AGENTS.md` at startup and discovers skills in `.agents/skills/`.
Read the relevant skill before using its workflow. Claude keeps `CLAUDE.md`,
`.claude/skills/` and its own settings; update both guides and skill copies when a
shared convention changes.

`.codex/hooks.json` runs pre-commit's own `no-non-ascii` hook on the files an
`apply_patch` edited, including multi-file patches and moves, so the rule lives
only in `.pre-commit-config.yaml`; the Claude hook does the same. Python edits are
also formatted and linted with the project ruff toolchain.
Run `python3 .codex/hooks/test_post_edit.py` to verify the handler; pre-commit
runs these tests too. Post-edit hooks report completed edits; they do not undo
them. Shell writes still require the pre-commit gate.

Claude's PreToolUse hook `.claude/hooks/pre-bash.sh` denies `gh pr merge` of a
release PR with `--admin` or before every check on its head has passed, and one
that names its PR through the shell (`$PR`), which it cannot look up;
`python3 .claude/hooks/test_release_merge.py` tests it. Codex has no such hook
and follows the Release section above.

Project hooks require a trusted project and review of the current hook definition
in `/hooks`. Changed definitions require renewed review, and hooks must remain
enabled in local Codex configuration. Repository files do not grant trust or
change user-level settings. Existing Claude hooks remain in place.

Claude permission allowlists and attribution settings are not Codex settings.
Codex uses its own native permissions and approvals. An explicit user request to
push and open a pull request authorizes those actions for that task; never merge,
tag or release unless the user asks for it.
