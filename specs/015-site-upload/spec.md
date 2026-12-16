# Feature Specification: PhotoFinish sends its crossings to the site, with a priority of its own

**Feature Branch**: `docs/site-upload-spec`

**Created**: 2026-12-14

**Status**: Built in this pull request, at the maintainer's word of 2026-12-16 ("implement the other apps"). The
maintainer, 2026-12-14: "we only analyse, clarify and write the specification now; then a plan, and only then the
building. Do not go on to building without my direct word."

**Input**: The maintainer, 2026-12-14, in cycling-site issue
[#447](https://github.com/dchernykh1984/cycling-site/issues/447) ("Online judge") and their answers of the same
day. The marks of several timing sources meet in FinishProtocolGenerator -- chronometers, chips, a light beam, the
photo finish, and soon the crossings the site counts from the riders' phone tracks -- and each source has a
priority the organizer or judge sets in the program that makes its marks, a smaller number the more trusted,
with a default; equal priorities work as today. Asked how the photo finish gets one -- it sends nothing to the
site today -- the maintainer answered: "teach it to write to the site".

**What PhotoFinish does today** (`specs/app/README.md`): it reads a chronometer's results file, never writes to
it, and keeps the referee's crossings, `number#time#action#`, in an output file of its own that
FinishProtocolGeneratorPython reads as a finish file from the disk.

Companions: cycling-site `specs/447-online-judge/` (the site keeps each device's priority with its marks),
FinishProtocolGeneratorPython `specs/002-source-priorities/` (the choice between two sources' marks),
ChronometerPython `specs/004-source-priority/` (the rule shared by the timing programs).

## User Scenarios & Testing

### User Story 1 - The referee's crossings reach the site as a timing device's (Priority: P1)

The referee gives PhotoFinish the site's address, the event's token and the point it stands on -- the finish
line or a control point's number. From then on every change of the output is sent to the site as the stream of
a device of PhotoFinish's own, and FinishProtocolGenerator's "Get data from site" reads it beside the
chronometers'.

**Why this priority**: Without it the photo finish's times meet the other sources only on the referee's own
disk, and have no priority.

**Independent Test**: With the site's address and a token set, correct a crossing's time: the site's answer for
the finish line lists PhotoFinish's device with the output's lines; correct it again with the network off, then
turn it on: the site holds the last state.

**Acceptance Scenarios**:

1. **Given** the site's settings, **When** the output changes, **Then** the site holds the output's lines as
   PhotoFinish's device's stream of that point.
2. **Given** no network, **Then** nothing is lost and the latest state is sent when the network is back.
3. **Given** the same state sent twice, or an older one arriving late, **Then** the site holds the newest once.
4. **Given** no site's settings, **Then** PhotoFinish works as today and sends nothing.
5. **Given** a wrong token or a site that refuses, **Then** the referee is told, and the output file is as it
   would be without the site.

---

### User Story 2 - The referee says how far the photo finish is to be trusted (Priority: P1)

Beside the site's settings the referee sets PhotoFinish's priority, a whole number. It travels with every
upload and in the output's files, so the protocol generator keeps the photo finish's time of a crossing over a
less trusted source's -- through the site or from the disk.

**Why this priority**: It is what the feature is asked for.

**Independent Test**: Set the priority to 1 with a chronometer on the same line at 50: the site's answer names
both numbers; the generator's result for a rider both marked is the photo finish's time.

**Acceptance Scenarios**:

1. **Given** a priority set, **Then** every upload carries it, and a change of it is sent at once.
2. **Given** a meeting run from the disk, **Then** the output's files carry the priority, and a protocol
   generator that does not know of it reads the output as today.
3. **Given** nothing set, **Then** the priority is the default.

### Edge Cases

- The chronometer whose file PhotoFinish reads uploads too: its marks and PhotoFinish's corrected ones are then
  two sources' marks of the same crossings -- the priorities choose.
- A crossing the referee deleted: it leaves the device's stream.
- Two PhotoFinish computers on one line.
- "Finish mode" and the summer-time switch change how the output's times read.
- The output file changed, or chosen anew, in the middle of a meeting.

## Requirements

### Functional Requirements

- **FR-001**: PhotoFinish MUST have the site's settings: the address, the event's token, kept as a secret, and
  the point -- the finish line or a control point's number.
- **FR-002**: With them set, PhotoFinish MUST send the output's lines to the site as the stream of a device of
  its own for that point, in the timing programs' exchange -- the whole state with a number that only grows, so
  that the site keeps the newest and a repeat or a late arrival changes nothing.
- **FR-003**: Sending MUST never hold up or change the output file, its journal or its copies; a failure MUST
  be shown to the referee and tried again.
- **FR-004**: PhotoFinish MUST have a priority setting -- a whole number from 1 to 99, a smaller one the more
  trusted, 50 by default as in every timing program --, kept through a restart.
- **FR-005**: Every upload MUST carry the priority, and a change of it MUST be sent without waiting for the next
  change of the output.
- **FR-006**: The output's files MUST carry the priority in the way the chronometers' do (ChronometerPython
  `specs/004-source-priority/`, FR-007), an older protocol generator still reading the output.
- **FR-007**: Without the site's settings PhotoFinish MUST work as today.
- **FR-008**: The device's id MUST be made once and kept, and never be the chronometer's.

### Key Entities

- **Site's settings**: address, token, point, this PhotoFinish's device id and its stream's number.
- **Priority**: this PhotoFinish's number; a smaller one the more trusted.

## Success Criteria

- **SC-001**: A correction of a crossing is on the site within a minute, with a network.
- **SC-002**: After an hour without a network the site holds the output's latest state within a minute of the
  network's return.
- **SC-003**: A meeting where the site's settings are empty runs as today, byte for byte in the output.
- **SC-004**: With the photo finish at a smaller number than the chronometer whose file it reads, the protocol
  generator's results carry the photo finish's times and no doubled crossing.

## Assumptions

Each stands until the maintainer confirms it (asked 2026-12-14).

- The chronometer the photo finish reads keeps uploading its own marks; the referee gives the photo finish the
  smaller number where its times are to win.
- The line `number#time#action#` stays as it is; the priority travels beside the lines.
- What the phone camera app (PhotoFinish Camera) does is unchanged: it sends frames to PhotoFinish, not marks to
  the site.
