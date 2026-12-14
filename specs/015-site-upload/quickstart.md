# Quickstart: how to prove it works

`uv run pytest`; no network: the uploader's transport is stubbed.

1. **Nothing set** (FR-007, SC-003): with the site section empty, a session of corrections writes the output,
   its journal and its copies byte for byte as before, and sends nothing; the sidecar appears beside the output.
2. **A correction reaches the site** (US1): with the section set, correct a time: one upload of the output's
   lines, the next revision, saved before the send; ten corrections in a second: one upload.
3. **No network** (US1, SC-002): the uploads fail and are tried again every 30 s at most; the output file is
   unaffected; with the network back, the latest state is sent once within a minute. Close the window with a send
   waiting and open it: the list goes at start. A Wi-Fi sign-in page answering 200: still waiting.
4. **The answers**: 400 for a line too long, then the line removed: the next change sends; 401, then the event
   approved: sent within 5 minutes; 409: a new device id, said, and the list under it.
5. **Targets and outputs**: the token typed before the point sends nothing until OK; a new point with lines at the
   old one: the question, "yes" empties the old stream; another output chosen: its lines replace the first's.
6. **The device id**: the folder copied to another computer, or another path: a new id at start; the session is
   written only on the window's thread.
7. **The priority** (US2): change it with no correction: an upload with a new revision and the same lines; the
   sidecar names the new number; a stored 0 reads as 50.
8. **With the generator** (SC-004, in FinishProtocolGeneratorPython): the chronometer at 50, PhotoFinish at 10, a
   rider both marked: the protocol carries PhotoFinish's time and no doubled crossing.
