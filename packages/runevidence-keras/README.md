# flagmark-keras

A [FlagMark](https://github.com/shihaab453/flagmark/blob/main/README.md) adapter for a Keras training-history CSV, typically written by
`pd.DataFrame(history.history).to_csv("history.csv", index_label="epoch")`.

The core distribution `flagmark` and the adapter distribution `flagmark-keras`
are published on PyPI at `0.2.0a1`. Install both with explicit pins:

```bash
pip install "flagmark==0.2.0a1" "flagmark-keras==0.2.0a1"
```

Or from the root of a clone of this repository, install core and the adapter
together in editable mode:

```bash
pip install -e . -e ./packages/runevidence-keras
flagmark experiment init runs/ --adapter keras
flagmark experiment validate runs/
```

The adapter distribution is `flagmark-keras` and requires
`flagmark>=0.2.0a1,<0.3.0`. For a regular local install, install the local
core first, then the adapter: `pip install .` and
`pip install ./packages/runevidence-keras`. The legacy `runevidence init` and
`runevidence validate` commands remain supported with the same arguments and
exit codes.

The adapter finds one history CSV (`history.csv` by preference, otherwise a single `*.csv` with an
`epoch` header) directly in the selected folder, records every file as a hashed artifact, and
records every numeric metric cell as a schema 0.4 result with a `csv-cell` locator. Nested run
folders are not searched; when runs live in subfolders such as `runs/a/history.csv` and
`runs/b/history.csv`, point `init` at each run folder separately. Keras' default `to_csv` writes an empty index
header; save it with `index_label="epoch"` so the strict CSV profile can address the column. Names are `<metric> @ <epoch>`;
non-numeric cells are skipped. The CSV is parsed with the same strict profile that verification
uses, so a malformed file is refused rather than partially imported.

The adapter uses the core protected descriptor walk. On hosts without POSIX directory-descriptor
support it refuses with a clear error; use `--adapter generic` there. Nothing is read outside the
selected folder.
