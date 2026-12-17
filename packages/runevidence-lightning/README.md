# flagmark-lightning

A [FlagMark](https://github.com/shihaab453/flagmark/blob/main/README.md) adapter for PyTorch Lightning `CSVLogger` logs.

```
lightning_logs/
  version_0/metrics.csv
  version_0/hparams.yaml
  version_1/metrics.csv
```

The core distribution `flagmark` and the adapter distribution
`flagmark-lightning` are published on PyPI at `0.2.0a1`. Install both with
explicit pins:

```bash
pip install "flagmark==0.2.0a1" "flagmark-lightning==0.2.0a1"
```

Or from the root of a clone of this repository, install core and the adapter
together in editable mode:

```bash
pip install -e . -e ./packages/runevidence-lightning
flagmark experiment init lightning_logs/ --adapter lightning
flagmark experiment validate lightning_logs/
```

The adapter distribution is `flagmark-lightning` and requires
`flagmark>=0.2.0a1,<0.3.0`. For a regular local install, install the local
core first, then the adapter: `pip install .` and
`pip install ./packages/runevidence-lightning`. The legacy `runevidence init`
and `runevidence validate` commands remain supported with the same arguments
and exit codes.

One run is recorded per folder containing `metrics.csv` (`CSVLogger`'s `version_*` folders are the common layout); every file is hashed, and
every numeric CSV cell is a schema 0.4 result with a `csv-cell` locator. Names are
`<metric> @ <step>`; when no step is recorded, the epoch or row index is used. Sparse/empty cells
are skipped. The adapter uses the protected descriptor walk, refuses unreadable directories/files, and refuses on hosts
without POSIX directory-descriptor support; use `--adapter generic` there.
