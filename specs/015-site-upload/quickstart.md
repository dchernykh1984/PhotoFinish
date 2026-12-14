# Quickstart: how to prove it works

`uv run pytest`; no network: the uploader's transport is stubbed.

1. **Nothing set** (FR-007, SC-003): with the site section empty, a session of corrections writes the output,
   its journal and its copies byte for byte as before, and sends nothing.
2. **A correction reaches the site** (US1): with the section set, correct a time: one upload of the output's
   lines, the next revision; ten corrections in a second: one upload.
3. **No network** (US1): the uploads fail and are tried again with a growing pause; the output file is
   unaffected; with the network back, the latest state is sent once.
4. **The priority** (US2): change it with no correction: an upload with a new revision and the same lines; the
   sidecar beside the output names the new number.
5. **With the generator** (SC-004, in FinishProtocolGeneratorPython): the chronometer at 50, PhotoFinish at 10, a
   rider both marked: the protocol carries PhotoFinish's time and no doubled crossing.
