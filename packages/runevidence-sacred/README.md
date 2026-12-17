# flagmark-sacred

A [FlagMark](https://github.com/shihaab453/flagmark/blob/main/README.md) adapter for
[Sacred](https://sacred.readthedocs.io/) `FileStorageObserver` run folders.

A Sacred base directory contains one numeric folder per run:

```
runs/1/run.json       experiment, status, command, start/stop times
runs/1/config.json    the flattened configuration
runs/1/metrics.json   {metric: {values, steps, timestamps}}
runs/1/cout.txt       captured output
runs/1/<artifact>     files saved by the run
```

## Install and use

The core distribution `flagmark` and the adapter distribution
`flagmark-sacred` are published on PyPI at `0.2.0a1`. Install both with
explicit pins:

```bash
pip install "flagmark==0.2.0a1" "flagmark-sacred==0.2.0a1"
```

Or from the root of a clone of this repository, install core and the adapter
together in editable mode:

```bash
pip install -e . -e ./packages/runevidence-sacred
flagmark experiment init runs/ --adapter sacred
flagmark experiment validate runs/
```

The adapter distribution is `flagmark-sacred` and requires
`flagmark>=0.2.0a1,<0.3.0`. For a regular local install, install the local
core first, then the adapter: `pip install .` and
`pip install ./packages/runevidence-sacred`. The legacy `runevidence init` and
`runevidence validate` commands remain supported with the same arguments and
exit codes.

The adapter records every file as a hashed artifact, one run per folder containing
`run.json`, the configuration as run params, and every scalar metric value as a schema 0.3 result
with a JSON Pointer locator into `metrics.json`. Result names are `<metric> @ <step>`; when no
step was recorded, the array index is used, and repeated names get a stable `#2`, `#3` suffix.
Non-scalar values and parseable non-finite values are skipped. A file that fails the strict
JSON locator profile (duplicate keys, underflow/overflow, oversized integers, bare CR or excessive
nesting) is retained as an artifact but listed under `metadata.sacred.unreadable`; `inspect` shows
the note. Content files are read through the protected descriptor walk with a 50 MiB cap, artifacts
are stream-hashed through the same walk, an unreadable file or directory refuses `init` with exit
2 and no manifest, and a host without POSIX directory-descriptor support refuses the adapter
rather than using an unprotected fallback. Configuration files use the same strict profile, and an external symlink is
not read.

No Sacred installation is required, and nothing is read outside the folder.
