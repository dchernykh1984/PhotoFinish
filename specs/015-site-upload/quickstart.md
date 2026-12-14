# Quickstart: how to prove it works

`uv run pytest`; no network: the uploader's transport is stubbed.

1. **Nothing set** (FR-007, SC-003): with the site section empty, a session of corrections writes the output,
   its journal and its copies byte for byte as before, and sends nothing; the sidecar appears beside the output.
2. **A correction reaches the site** (US1): with the section set, correct a time: one upload of the output's
   lines, the next revision, saved before the send; ten corrections in a second: one upload; a journal that
   refuses: the upload still goes.
3. **No network** (US1, SC-002): the uploads fail and are tried again every 30 s at most; the output file is
   unaffected; with the network back, the latest state is sent once within a minute. Close the window with a send
   waiting and open it: the list goes at start. A Wi-Fi sign-in page answering 200: still waiting.
4. **The answers**: 400 for a line too long, then the line removed: the next change sends; 401, then the event
   approved: sent within a minute; 409 once: the revision read back and the list sent; 409 twice in ten minutes:
   sending stops and a new id is offered; an upload state that cannot be saved: nothing sent, said, tried again.
5. **Targets and outputs**: a day-2 output under the same token and point: sent, no removal offered; a copy's new
   id: no removal offered; an output opened empty: nothing sent until a change empties it; a new token on OK with
   last week's output chosen, "not now", and a restart: nothing goes to this week's event; "Send" later releases it;
   a new output chosen with last week's token set: nothing goes there unasked, not even as the input fills it; a new
   point with lines at the old one: "remove" empties the old stream once the new target took its first snapshot, and
   the old point set back drops the clear; and a refused clear is
   dropped and said; no output open: nothing sent. An upload state restored at revision 40 against a site at 120:
   one 409, then every next send accepted.
6. **The device id**: the folder moved to another disk with the site set: the question once the window is up,
   recording already running, "the same" keeps the id; copied to another computer: "a second" makes a new one;
   without the site: no question; a broken session keeps the id (`data/site_device.txt`); a Mac joining another
   network: no question; a stored point of 20000 sends nothing and writes no sidecar until set.
7. **The priority** (US2): change it with no correction: an upload with a new revision and the same lines; the
   sidecar names the new number; a stored 0 reads as 50.
8. **With the generator** (SC-004, in FinishProtocolGeneratorPython): the chronometer at 50, PhotoFinish at 10, a
   rider both marked: the protocol carries PhotoFinish's time and no doubled crossing.
