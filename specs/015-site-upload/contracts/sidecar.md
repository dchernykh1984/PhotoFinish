# Contract: what PhotoFinish writes beside its output

Named as the chronometers name it (`side_file(output, "source")`: `finish.txt` -> `finish.source.txt`,
`finish.day1` -> `finish.day1.source.txt`), written in one step when an output is opened and the sidecar is
missing or out of date, and after the priority, the point or the device id changes -- with or without the site's
settings:

```text
device_id=photofinish-2b6e0c41d9a7
priority=10
stream=crossings
point=0
```

The format is FinishProtocolGeneratorPython's `specs/002-source-priorities/contracts/local-sources.md`. A failure
to write it is said and tried again; the output opens whatever happens to it.
