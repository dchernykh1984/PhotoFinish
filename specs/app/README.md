# PhotoFinish as it works today

The finish referee checks the crossings a chronometer recorded against video from one or more
cameras and corrects their times. PhotoFinish reads the chronometer's results file and never
writes to it; the referee's crossings go to an output file of their own, which
FinishProtocolGeneratorPython reads as a finish file. Built by
[001-video-refinement](../001-video-refinement/spec.md).

## Files, next to the program

| File | What it holds |
| --- | --- |
| `data/session.json` | The input and output files chosen -- each by its path from this folder, out of it too (`../`), so that a copy of the folder uses its own; whole only on another drive or volume --, the cameras with their settings, finish lines and offsets, the summer-time and finish-mode switches, the timing source's offset. |
| `data/window.log` | The window's own log, as no console shows its errors: each start with the version, a Python error no handler took -- in a slot, a paint, a thread, a finalizer -- with its traceback -- one come the same way, through the same lines, again within a minute of its writing counted, not written again, how often written at its first repeat, every 5 s, and within a second or so of its minute's end; a run writes 5 MB of these errors at most --, the end -- an error after it said to be at the window's exit --, and the stacks of a crash (`faulthandler`), written whole, outside those 5 MB -- the log grown by about 10 MB in a run, looked at every second, they are turned off, and that is said -- on Windows also of an exception native code raises and handles itself, as `Windows fatal exception`: followed by more of the same run, it was no crash. Past 5 MB at a start it is kept as `data/window.log.1`, the one before replaced, and a new one begun; one that cannot be opened leaves the window to start without it. |
| `video/<camera>/<YYYYmmdd-HHMMSS>-<n>.mkv`, `.times`, `segments.txt` | A camera's recording in one-second segments; each frame's timestamp and moment; the segments' names as they closed, the list readers follow. |
| `video/<camera>/gaps.txt` | Stretches without frames: a restart, a reconnect, a camera that stalled. |
| `video/<camera>/sound.txt` | The segments that kept sound beside their frames, as they closed (`specs/013-sound`): whether a camera has sound, read without opening its segments. |
| `video/<camera>/recorder.json`, `recorder.lock`, `recorder.log`, `stop.request` | The recorder's heartbeat, its lock, its output, the window's request to stop. |
| `<output>` | The referee's crossings, `number#time#action#`, in time order. |
| `<output>.state.json` | Where each output line came from, how its time was had, and the input as last taken. |
| `<output>.journal.txt` | One JSON object per change: what, before and after, the input line, the camera and frames, the method, the offsets; the model, for a suggestion accepted. |
| `temp/<output stem>-<place>/<stamp><suffix>` | The output as each change left it: a copy a change, as the chronometers keep theirs; `<place>` is six hex of the output's path. |
| `video/<camera>/activity.jsonl`, `analyzer.json` | Finding riders (experimental): the stretches with a rider in view, a line per segment; how far the analyser has got. |
| `video/<camera>/suggestions.jsonl`, `suggestions.done.jsonl` | Crossings a detection model suggested; those the referee accepted or dismissed. |
| `models/<model>.onnx` | A detection model, downloaded when it is chosen or found missing at start, and checked against its pinned SHA-256. |
| `<output>.source.txt` (named as the chronometers name theirs: `finish.txt` gives `finish.source.txt`, `finish.day1` gives `finish.day1.source.txt`) | The sidecar every timing program writes: this PhotoFinish's device id, its priority, `stream=crossings` and its point, in the protocol generator's format (`specs/015-site-upload`). For a meeting run from files the output is the stream's file itself -- the generator's finish file -- with this sidecar as the file's own; through the site, the generator fetches PhotoFinish's stream into a file of its own, never into the output PhotoFinish writes. |
| `data/site_device.txt` | This PhotoFinish's device id, `photofinish-` and 12 hex digits, made at random at the first start and written only then: it moves with the folder, and a session set aside as broken keeps it. |
| `data/site_state.json` | The upload's state: the revision, the last list the site took -- and when -- and the last it refused, old streams to empty, a list a change emptied, and a stop after another computer was found sending as this device, kept over a restart. Written in one step on the window's thread, apart from the session the recorders read; one that cannot be read is set aside, `site_state.json.broken-<ms>`, and the upload begins anew. |

Formats: [output and journal](../001-video-refinement/contracts/output-and-journal.md),
[recorder](../001-video-refinement/contracts/recorder.md),
[data model](../001-video-refinement/data-model.md).

## Recording

Each camera is recorded by a process of its own, the program run as
`PhotoFinish --recorder <camera>`. The window starts it, or finds it running and attaches to it
-- one of another version, as an update leaves, it asks to stop and starts its own at once,
which takes the camera over once the old one has ended, whatever becomes of the window, the
camera list saying so meanwhile (`specs/007-store-and-forward`); the heartbeat names its version,
read from
the `pyproject.toml` the program carries. Killing the window does not stop a recorder, and one
that dies is started again after 1 s, the
pause doubling to 30 s while it keeps failing. A lock keeps a second recorder off a camera.
The segment being written reaches the disk as it is written, its video every 0.1 s: the frames a
dead recorder wrote whole are shown once the next one starts, so a crash costs the time the
recorder is down and at most the 0.1 s before it. A phone's frames sent again, written for the
frames after them to decode, are copied with them; a frame the copy cannot take costs the frames
after it up to the next keyframe, none shown with another's picture.

- USB cameras, files played as live and the test camera are encoded (mpeg4, a keyframe every 15
  frames); RTSP and RTMP streams are kept as the camera encoded them, cut at its keyframes.
- A stream's sound (`specs/013-sound`) -- PhotoFinish Camera's hearing lens's, or a streaming
  app's --
  is kept in the segments beside its frames, on their timestamps, which start a second after a
  segment's base: a piece captured just before the keyframe that opens a segment comes after it,
  and Matroska shifts every stream for a negative timestamp. A piece is placed at the moment of the
  frame before it plus the distance between their timestamps; one at or before the newest kept --
  sent again after a loss -- is not kept again, nor one before a connection's first frame. A crash
  keeps the sound it left whole with its frames.
- A frame's moment is the computer's clock when the camera's first frame arrived plus the frame's
  own timestamp's distance from it: arrival jitter does not shake the timeline, and setting the
  computer's clock does not move frames already recorded.
- A frame from PhotoFinish Camera carries its own moment: when the phone's camera took it, on the
  recorder's clock, in an SEI the phone writes in front of the frame. The recorder of a phone
  camera answers the phone's clock exchange over UDP on the camera's port, and the phone keeps
  its camera clock in step from it (`specs/003-phone-camera-app/contracts/phone-stream.md`):
  Wi-Fi delays do not move the frame. A connection's first frame decides for all of it: a moment
  not after the frame was read and at most 5 s before the recorder began listening for the
  connection, a second at most before it came --
  the look-over after it does not count, however slow a Wi-Fi full of other lenses makes it --,
  longer by what the phone says it kept the frame, `held_ms`, is believed; else --
  no moments, or a
  phone clock out of step -- its frames are placed by their arrival, from `held_ms` before the
  first came, a frame the phone sends again where it was placed, and the camera list says
  why. A port another program holds is tried again every 5 s, and said meanwhile. A phone that
  hangs up is listened for again at once. A pushed stream is looked over for half a second
  before its first frame (FFmpeg's default is five), so frames placed by their arrival are not
  seconds late.
- PhotoFinish Camera keeps every frame on the phone until the recorder has acknowledged reading
  it (`specs/007-store-and-forward`): a network break, a network slower than the stream or the
  recorder starting again costs no frame while the phone has room -- its free space less 10 GB,
  and a gigabyte a stream while 1 GB stays free, the last 2 s however full the phone. A connection whose frames carry no
  moments starts at the next keyframe and sends nothing again: they would be placed by their
  arrival. After a loss it sends again from 2 s before the newest frame acknowledged, then
  what it kept, then live, as fast as the network takes them; the recorder writes a connection's
  first frames whose moments it listed in the last 10 s, this run's or the last's, for the frames
  after them to decode, without listing them twice or noting a gap for them. While a phone catches up the camera list says
  how many seconds behind live it is, from 2 s on. Tried on the emulator: the recorder killed for
  10 s and started again, or frozen for 10 s: no frame missing, none listed twice.
- What the phone kept outlives the app and the phone (`specs/009-nothing-lost`): each stream's
  frames, their index and what it needs to be sent are on the phone's storage, a second at a
  time. A crash, Android, a dead battery: at the app's next start, without Start, what it kept
  goes to the recorders it was going to, before anything new, each address one stream at a time
  and the oldest first; frames without their moments are not sent then. Stop, another choice,
  the screen closed or an encoder that dies send what was kept all the same, with the screen off
  too: a foreground service runs while anything is unsent, its notification saying how much video
  is left. Only "Discard unsent" on the phone, offered once the streams are stopped and confirmed
  with how much video goes, drops it. The first lens of the code sends first: while it is
  connected and more than 2 s behind, the others to its laptop wait, holding no connection, until
  it is within 1 s again. The phone's screen says what is not sent yet (while it streams, from
  2 s); the camera list says "M:SS of video on the phone", a bar of what came since it began
  falling behind and about when the rest is in; the phone's readings add its free storage, amber
  under 30 GB, red under 10 GB.
  Tried on the emulator: the app killed with 15 s kept, then started -- every frame in, once;
  closed with Back with 10 s kept -- sent in the background, the service ending after; two lenses,
  the first's recorder frozen -- the second waited while the first was connected and behind.
- PhotoFinish Camera sends what it meets to the recorder of each lens it is paired with, on the
  port of its clock exchange, streaming or not (`specs/008-phone-log`): its start, the cameras and
  sizes it opens, every status its screen shows, the camera's error codes, the exceptions it
  catches with where they were thrown, the warnings and errors of its own process's system log
  (the camera's and the encoder's words to it), and an error that ended the app, from its next
  start -- a line said again within a minute counted, and told with its next time. The recorder
  keeps them in `video/<camera>/phone.log`, in the phone's order and each once, with the phone's
  time; a lens camera that does not record shows after its state the phone's last
  warning or error of its lens, or of the phone as a whole, until the phone says otherwise --
  how long ago, past a minute, or that it was heard before the computer's clock was set back.
  Lines sent while the recorder is down come once it is back.
- A segment is shown once it is closed, about a second after its first frame: the newest frame
  is on screen within 2 s of its capture for cameras with a keyframe at least every second.
- Below 2 GB free the camera list says so; a full disk stops the recorder, which keeps what it
  recorded.

## Cameras

The camera is a phone on a tripod running PhotoFinish Camera, the Android app released with
PhotoFinish (`android/`), or a free streaming app; either pushes its video here over the local
network (RTMP: PhotoFinish listens), and the phone's own hotspot or any Wi-Fi carries it. Adding a
camera offers that first and shows the address to type in the app and, as a QR code, for
PhotoFinish Camera to scan. PhotoFinish Camera streams H.264 -- or H.265, chosen in the dialog as an
experiment (`specs/010-hevc`): about 0.7 of H.264's bitrate for the same picture, over Enhanced
RTMP, the phone saying when its encoder does not take it at the size and rate and streaming H.264
then; tried on the emulator at 320x240, every frame with its moment -- without sound at the size and rate
chosen (60 fps first), a keyframe a second and a bitrate that follows the size, and connects again
on its own after a loss; it keeps the screen on, and can dim it while it streams. Its first lens not
left out -- the main lens, unless the fallback or the plan left it out; decided at each open --
sends the phone's sound too (`specs/013-sound`): AAC, mono, 48 kHz, 128 kbit/s -- under 1% of the
lens's bitrate --, kept with that lens's frames and sent with them, oldest first, through breaks,
restarts and Stop as they are, the other lenses waiting for the first as before; it records
while a camera feeds that lens, stopping with the camera -- lost a moment, the screen away --
and starting again with it. The microphone is asked for after the camera; refused, the lens
streams video alone, its log saying so. A streaming app
is set to 60 fps, about 10 Mbit/s and a keyframe a second: the newest frame waits for the next
keyframe. Tried: a Xiaomi
17 Ultra with Larix Broadcaster sent 2560x1440 at 59.9 fps, 9 Mbit/s, 0.15 s without frames in a
minute. The other connections: network stream a camera serves (RTSP, over TCP or UDP), USB camera,
test camera, video file. Action cameras were tried and dropped: the SJCAM SJ10 Pro sends only its
phone preview over its own Wi-Fi -- 1280x720, about 0.9 Mbit/s, seconds without frames -- and no
video over its cable.

PhotoFinish Camera streams several of the phone's lenses at once (`specs/004-phone-lenses`):
the dialog's lens boxes -- Main, ticked, Telephoto, Ultra-wide, Front -- make a camera of each,
named after its lens, on a port of its own, and the QR code holds a line per lens (an address
alone for Main alone). More than two ticked, the dialog says a phone may not stream them at
once -- Android promises two -- and advises Main and Telephoto; Front ticked beside a back lens,
it says Android promises the two at once only on a phone that runs them together, and then up to 1920x1440, the
size chosen on the phone. The phone finds its lenses by their focal lengths among its back camera's
physical cameras, lists them on its screen, streams those of one camera in one capture session
and the other camera beside it where the phone runs both; a lens it lacks, or cannot stream with
the others, is said on the phone. It asks the phone whether a camera runs its lenses at the size
chosen, and from Android 15 the rate; cameras that fail anyway, give a lens no frame for 5 s, or
stop giving one frames for 3 s, saying nothing, within 10 s of the start are opened again with a
lens left out -- one that gave no frame, never one that streams for it, a lens that stopped
itself, else one of the camera that failed --, said on the phone and to the
laptop, until the referee starts again; once every lens of every camera, those waited for aside,
gave frames for 10 s, a failure -- a lens stopping for 3 s too -- leaves none out, and the cameras are opened again as any lost mid-race;
a lens that stops again within a minute is left out then, the first waited for while the others stream and tried
again a minute on, then two, four, up to half an hour between tries, opened again each time when it streams
alone; the other camera lost later is opened again alone, 2 s on, then a minute, two, four, up to half an hour,
the first camera's lenses streaming on. The Xiaomi 17 Ultra said yes
to its four lenses at 2560x1440 and 60 fps and gave no frame; now it leaves the ultra-wide out
and streams the other three. A camera opened again -- lost, a lens left out, the screen back within 5 s --
feeds the streams it fed at the same format: their encoders, connections and clock exchanges go on, and what
the lenses kept is still sent. The screen leaving closes the cameras at once; a stream no camera feeds
stops 5 s on once all it kept is sent. Each lens has its own encoder, connection and clock exchange, so
each is in step on its own. Tried on the emulator: two lenses of one camera and the other camera,
30 fps each, every frame with its moment. Each lens adds its bitrate to the Wi-Fi and heat to the
phone: two lenses at 2560x1440 and 60 fps fell 8 s behind on the maintainer's Wi-Fi, and came
back to 3 s.

A video file is either played as if filmed now (and recorded, for trying things out) or, the
usual case, opened as it is: a camera's own recording from its card, placed by the file's creation
time and aligned like any camera. The file is never written.

The test camera draws its moment as a clock (local standard time) and as a strip of blocks a test
reads back; its scenes add a bar crossing the frame once a second, a flash for 100 ms every 5 s,
or a swaying patch.

## The window

- **Video.** Every camera's view side by side, each at its frame nearest the moment shown; the
  chosen camera, framed in blue, is the one the keys step through. The timeline shows its
  recording and gaps; the wheel zooms around the pointer, a click moves there. One camera shows
  the chosen camera alone over the whole area -- the others are not decoded meanwhile -- and the
  camera list or the keys switch it, at the same moment.
- **Recording.** The top right corner says in large letters whether the cameras are recording
  now, wherever in the video the referee is: green RECORDING while every camera that records is
  (a file opened as it is does not count), red NOT RECORDING while one is not -- its stream
  lost, its recorder down or not started, still waiting for its camera -- naming each such
  camera and the time of its last frame on the timing source's scale. A stream that stops
  sending is noticed after the recorder's 5 s read timeout. A lens the phone says it leaves out
  does not count: its line says so in amber. No dialog and no sound.
- **Phones.** Under it, a line per phone running PhotoFinish Camera with what may stop its
  stream, read from the status its keyframes carry once a second (`specs/005-phone-status`):
  battery with a charging mark, the battery's heat and the phone's thermal state, Wi-Fi signal,
  power saver, frames the phone could not keep for sending in the last minute, the lenses asked
  for that the phone does not stream. Amber when worth a look -- 25 % or less and not
  charging, 40 degrees C, thermal moderate, -70 dBm, saver on, frames dropped, a lens left out -- red when the
  stream is at risk: 10 % or less and not charging, 45 degrees C, thermal severe, -80 dBm. A
  status not heard for 5 s, by this computer's clock, stays greyed with its time on the
  recorder's. The corner's word and these lines are shown whole above the lists, the window
  as high as they need: at its least, a phone of four lenses none recording, it fits a 1920x1080
  screen, the lists below two lines each and scrolled. It opens at 1660x900, within a smaller
  screen's room.
- **Keys** (they work while a number is typed): Left/Right one frame, Shift ten, Ctrl one second,
  End back to Live (L too, when no number is being typed: a number may hold an L). Live follows
  the newest frame. Ctrl+1 to Ctrl+9 show camera 1 to 9 alone, Ctrl+0 all of them, Ctrl+Up and
  Ctrl+Down the previous and the next camera.
- **Play, Pause, Stop.** "Play >" runs the recording forwards from the moment shown, "< Play"
  backwards, every camera following, at the speed chosen: x0.5, x1 and x2 beside them halve,
  reset and double it, from x1/16 to x16 (`specs/012-playback-speed`), the speed in use said
  beside them and kept until changed; a change while playing goes on from the frame shown. Each
  frame shown is one asked for, the next asked once it is on screen, so a slow computer shows
  fewer frames, never late ones; the frames decoded lately are kept, up to 96 MB a camera, so a
  step back or playing backwards takes them from there -- a second of 1080p 30 fps decoded once
  backwards, of 1440p 60 fps a few times, at half the forwards rate. A gap of
  more than a second in the recording is jumped over either way; playing on past the newest
  frame is Live, playing back past the first holds it. Pause holds the frame shown -- Live too,
  while recording goes on -- and asks for it again, so a crossing is timed on the frame on
  screen; while playing, timing waits for Pause. Stop goes back to the frame playing started
  from.
- **Sound.** Playing forwards, the camera shown's sound plays -- or, where it has none, the
  phone's lens's that kept it then, followed as the microphone goes from one to another -- at
  every speed with its pitch kept (FFmpeg's `atempo`), from where playing goes
  on from, started again where it jumps, its output's buffer skipped so it is heard as the picture
  shows: within 100 ms of the recording's time from x1/16 to x4. Backwards, stepping, paused and Live
  there is none. **Sound** beside the speeds switches it, kept with the session; a computer without
  an audio output plays none.
- **Input.** New lines of the chronometer's file arrive in the output within 2 s, as they are. A
  line the chronometer changes is held back, highlighted with both contents, until "Copy to
  output"; a line that is gone leaves its output line marked; a line the referee removed is not
  brought back. A restart knows which lines were taken. The input's and the output's buttons
  name their files, each one's path in its tip.
- **Output.** Number and Enter: a crossing at the frame shown, a finish or a lap as the Finish box
  says. On the chosen output line: Time from frame, Type time (a full `D H:M:S.mmm`), Number,
  Remove after a confirmation. Every change is written at once, journaled, and copied to `temp/`.
- **Lists follow the video:** the lines nearest the moment are marked and kept in view; picking a
  line moves the video to its time.
- **Caliper.** Click the same point of the rider -- the front of the wheel -- on a frame before the
  finish line and on one after it: the time it crossed is offered to accept or adjust, and goes to
  a crossing for the typed number or, with no number typed, to the chosen output line. Points on one side give nothing.
  **Edit finish line** is the line's edit mode (`specs/006-numbers-and-one-line`): two clicks on
  one picture -- a click on another camera's starts the line over there -- draw the common line
  every camera follows -- the camera clicked follows it again --
  or, with **This camera only**, that camera's own, which the common line's moves leave alone
  (unticked as the mode ends).
  Out of the mode, clicks are the caliper's; the lines are always shown. The common line starts
  as the picture's vertical centre; in a session from before, a line drawn is its camera's own.
  Zoomed in until a frame interval is 100 pixels wide, a click on the timeline between two
  frames offers that moment, picked by hand.
- **Cameras in step.** "Mark event" on a moment every camera shows -- a flash, a hand wave -- on
  each camera in turn: each takes the offset that shows it at the first one's moment. Once every
  camera is aligned, or 10 minutes on, the next mark starts a new event.
- **Timing source.** "Align with source" on an input line and the frame of the same passing: from
  then on lines open at the right frame, and times set from frames are written on the
  chronometer's clock. The offset is shown beside the time and journaled with every change.
- **Outside changes.** An output file changed by something else is kept in a backup beside it,
  journaled, and written again from the referee's list.
- **About.** Help, About PhotoFinish -- on macOS in the program's own menu -- says the program's
  version, and each phone's PhotoFinish Camera as the phone said at the app's last start: its
  version, the phone and its Android, and when -- a start of a day before is seen for one --, read
  from the phone's log (`specs/008-phone-log`): the start of the run of a lens streaming now, else
  of its lens log written last, from whichever lens's log holds it. A phone with no log, a free
  streaming app's among them, or none yet from a lens streaming, is said so, and one whose logs
  no longer hold that start -- heard late, or days of a log since -- too, as one whose log cannot
  be read.

## Finding riders (experimental, off by default)

Built by [002-video-analysis](../002-video-analysis/spec.md). Timing stays by hand; this only
helps find the moments to look at.

- Two switches (`specs/006-numbers-and-one-line`): **Find riders**, and with it **Numbers and
  crossings** -- the model chosen, its suggestions and the numbers read; off, riders are found by
  motion alone, whatever model is chosen. The model list stays open, to download one ahead.
- **Find riders** starts an analyser process per recording camera: below the recorder in
  priority, a child of the window that ends with it. It reads closed segments only, so recording
  and timing never wait for it, and a segment it has indexed is not indexed again.
- **Without a model** a rider is motion inside the camera's **Zone** (two clicks; by default a band
  around the finish line) that travels at least a quarter of the zone across the line within
  2 s: leaves and grass swaying in place mark nothing.
- **With a model** -- a YOLOX COCO detector in ONNX (Apache-2.0), chosen in the model list:
  YOLOX-Nano, YOLOX-Tiny or YOLOX-S, each downloaded from the YOLOX releases when it is chosen,
  or at start when the one chosen is missing, checked against its pinned SHA-256 and kept in
  `models/` next to the program; or **Model file...** for one of the referee's own. The
  download's progress shows in the list; choosing anything else stops it, and a download that
  fails is said and changes nothing. While the model in use is missing no analyser starts, and
  the camera list says so -- a rider is a person or a bicycle overlapping the zone, looked for twice a second on the CPU. A
  model that cannot be used is said in the camera list and the analysis stops.
- The timeline shows the stretches with a rider in view; **Next rider** and **Previous rider**
  (PageDown, PageUp) jump between their starts; the camera list says how far each camera's
  analysis has got.
- **Suggested crossings** (with a model): a rider followed from sample to sample whose front
  changes side of the finish line is looked for again on the frames between, and the two
  around the line give the moment, as the caliper does -- the front: the first part of the rider
  to reach the line. Suggestions of several cameras within 0.3 s of each other are one crossing,
  each joining the nearest, listed once at the median camera's moment -- for an even count the
  earlier of the two in the middle -- with the cameras that saw it; one camera's are never
  gathered, so riders abreast stay apart, nor are those whose numbers were read apart: two riders,
  each seen by one camera; nor does one join a crossing whose camera has a suggestion nearer to it. Pick one to see it; **Accept with the number**
  adds the crossing through the output's usual path -- with the number typed, else the one
  read -- journaled with the model and the camera at the median; **Dismiss** drops it, every
  camera's suggestion of it. Neither comes back.
- **Numbers** (with Numbers and crossings): at each suggested crossing the text in the rider's
  box is found and read by PaddleOCR's PP-OCRv3 English text finder and reader (ONNX,
  Apache-2.0, about 11 MB), downloaded from RapidOCR's mirror at a pinned commit when the switch
  is turned on and checked like the detectors; the digits of the surest reading of at least 0.8,
  from a line holding one run of them, are the number, shown with the suggestion. Until both are there, or when one cannot be
  downloaded, crossings come without numbers, and each camera's line says so: "numbers: the
  reader is downloading", or "is not here" -- the model chosen again in the list tries again --
  or, there but not loaded by the camera's analyser, why.
- **Start protocol...** beside the switches (`specs/014-start-protocol`) chooses the race's
  start protocol -- StartProtocolMaker's `start.txt`, or a table with the number first --, kept
  in the session and only read; the button names it and how many numbers it holds, or says it
  cannot be read, and **No protocol** beside it goes back to none. Its numbers are the first
  field of each line with a digit, a relay of N stages adding the N - 1 after its number. With
  one, the number read is the surest reading of a start number -- compared without leading
  zeros, given as the protocol spells it --: a sticker read surer than the bib is passed over,
  and a number nobody starts with names none; the 0.8 stands. The analysers read it again when
  it changes, from their next crossing on.

## Sending to the site

"Site..." beside the output (`specs/015-site-upload`) holds the site's address, the event's token
(kept as a secret, shown masked), the point -- 0 the finish line, n a control point -- and this
PhotoFinish's priority, 1-99, 50 by default, a smaller number the more trusted; its values are
taken on OK. With the address, the token and the point set, every change of the output goes to
the site 400 ms after the last of a burst as the stream of this PhotoFinish's own device, in the
timing programs' exchange: the whole list as written, with a revision that only grows, raised and
saved before it goes, and the priority. The sending is a thread of its own: nothing the referee
does waits for it, and the output file, its journal and its copies stay as they would be without
the site.

- **On the referee's word**: a target -- the address, the token, the point, the device and the
  output -- is sent nothing until the referee lets it go: a new token, address or point on OK,
  another output chosen, or a new device id asks "Send ... now?". Not now leaves it waiting, said in
  the status bar, and Site...'s Send lets it go later. At start only the target let go before is
  sent to. When the new target is another stream of the site's under this device and the old one
  holds its lines, the same question offers to remove them there -- ticked, whatever the answer:
  an empty list goes to the old stream once the new one took its first list, at start too, and is
  dropped, said, after a day, when the old stream is sent to again, or with a new device id.
- **When**: after a change of the output and when an output opens, at start too, whenever the
  site has not taken that list at that priority; an output opened empty empties nothing -- an
  empty list goes only after a change that left the output with no line. A new priority goes with
  the same lines at a new revision.
- **The answers**: the line in the status bar says the last one while it is not "sent", and so
  does Site...; the window's log gets a line of each, never the token. A list the site refuses
  (400, 422) waits for a change, or Site...'s OK; a token refused, or an event not open yet (401, 403, 404), is tried
  every minute and at once on OK; anything else, no answer, or a try past its time (10 s to
  connect, 20 s for the answer) after 2, 5, 10 and 20 s, then every 30 s. A 409 reads back the
  revision the site holds for this device and sends the list past it; a second within ten minutes
  means another computer sends as this device: sending stops, and Site... offers a new device id.
  Closing waits up to 3 s for a send in flight; what was not sent goes at the next start.
- **The folder moved or copied**: the computer's own id and the folder's path are stored at the
  first start; afterwards, with the site set, a change of either asks, once the window is up and
  the recorders started, whether this is the same PhotoFinish moved or a second one copied --
  which gets a device id of its own. Nothing is sent and no sidecar written until it is answered.
- **The sidecar** beside the output is written when an output opens and after a change of the
  priority, the point or the device id, with or without the site; one that cannot be written is
  said once and tried again every 2 s, and the output opens whatever happens to it.
- **Two sources of one crossing**: where PhotoFinish corrects a chronometer's crossings, that
  chronometer sends nothing to the site -- its section left empty -- and PhotoFinish's stream is
  the line's; the protocol generator keeps the more trusted time of a crossing when its "Minimal
  lap time" is set.

## Exporting video

"Export video..." under the cameras (`specs/011-video-export`) lists the cameras with video
recorded, all ticked; each ticked becomes one MP4 in a folder chosen, named after the camera, a
number added when the name is taken. The frames are copied as recorded, not encoded again, timed
by their moments, each once -- a frame the phone sent again is skipped --, from the first keyframe;
a gap stays a gap. Where the stream's format changes, the file ends and `<name>-2.mp4` goes on.
H.265 is tagged `hvc1`, as QuickTime wants it. Each file has its phone's sound -- its camera's
own, and its phone's other lenses' where one of them kept it, as the microphone went with the
first lens not left out -- in step with the picture, the pieces continuous but for a gap
(`specs/013-sound`). It runs in the background with a progress bar;
Cancel removes the file under way. A camera still recording is exported up to its last piece
closed.

## Known limits

- Sending to the site: the name of the site's address is looked up with no time limit of its
  own (the standard library gives it none); a lookup that hangs is waited out before the next
  try.
- One PhotoFinish to a computer, and one PhotoFinish Camera to a phone: a second at the same
  time is not provided for. Two windows from one folder would share its session, its output and
  its recorders, and from two folders the cameras' ports. The phone app opened twice (started
  from adb, then from the launcher) streams each lens twice to its one recorder, which takes one
  connection at a time.
- The Linux builds cannot capture USB cameras (PyAV's Linux wheels have no video4linux2): the
  camera dialog says so, and a camera's stream or a file is used there instead.
- A network camera's timestamps follow its own clock, which can drift from the computer's by a few
  tenths of a second over a long day: align again when it shows. PhotoFinish Camera's do not: its
  clock is brought into step every 2 s.
- On a network with no gateway this computer's address is looked up by its name, which on
  some Linux systems gives only a loopback address: the camera dialog then shows no QR code,
  and the address is typed in the phone.
- PhotoFinish Camera has been tried on the Android emulator, whose camera stamps a frame a frame's
  time later than it took it; the Xiaomi 17 Ultra and the Xiaomi 11 Ultra come first among real
  phones. A phone whose camera stamps its frames on neither of Android's clocks streams them
  without their moments, placed by their arrival, and the app says so.
- A stream whose keyframes are farther apart than a second makes segments that long, and its
  newest frames wait that long.
- Finding riders: a zone drawn or a model chosen applies from then on; segments already
  indexed keep their stretches. Riders in a bunch can be taken for one another, and night, rain
  or a low sun can hide them: scroll by hand, as always.
- On Windows the portable build is one file that unpacks itself; a recorder started from it first
  waits for that: it unpacks a copy of its own (`PYINSTALLER_RESET_ENVIRONMENT`), not the window's,
  which is deleted when the window closes. Whether it leaves the window's job on every Windows
  setup is still to be seen on the maintainer's machines.
