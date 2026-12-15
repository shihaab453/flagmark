# flagmark-wandb

A [FlagMark](https://github.com/shihaab453/flagmark/blob/main/README.md) adapter for local Weights & Biases run folders.

A W&B offline/synced run directory in the JSON summary layout contains:

```text
wandb/offline-run-.../
  files/wandb-summary.json     scalar summary values
  files/config.yaml            configuration
  files/wandb-metadata.json    run id and display name
  files/...                    other run files
```

Newer W&B releases that use the `run-<id>.wandb` bundle format may omit those
JSON and YAML files; this was observed with wandb 0.31.3 in offline mode, where
the run folder held only the bundle, logs and `files/requirements.txt`. The
adapter does not read the binary bundle yet. Use `--adapter generic` to hash
such a folder, or provide a run written in the JSON summary layout.

The adapter records one run per folder containing `wandb-summary.json` or
`files/wandb-summary.json`, the YAML configuration as params, every file as a hashed artifact,
and every finite numeric summary value as a schema 0.3 result with a JSON Pointer locator.
Keys beginning with `_` (W&B bookkeeping such as `_runtime`) are skipped. Non-numeric and
non-finite values are skipped. The adapter uses protected descriptor reads and refuses hosts
without POSIX directory-descriptor support.

The core distribution `flagmark` and the adapter distribution `flagmark-wandb`
are published on PyPI at `0.2.0a1`. Install both with explicit pins:

```bash
pip install "flagmark==0.2.0a1" "flagmark-wandb==0.2.0a1"
```

Or from the root of a clone of this repository, install core and the adapter
together in editable mode:

```bash
pip install -e . -e ./packages/runevidence-wandb
flagmark experiment init wandb/ --adapter wandb
flagmark experiment validate wandb/
```

The adapter distribution is `flagmark-wandb` and requires
`flagmark>=0.2.0a1,<0.3.0`. For a regular local install, install the local
core first, then the adapter: `pip install .` and
`pip install ./packages/runevidence-wandb`. The legacy `runevidence init` and
`runevidence validate` commands remain supported with the same arguments and
exit codes.
