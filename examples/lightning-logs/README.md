# PyTorch Lightning CSVLogger example

A `CSVLogger` run with one version:

```bash
flagmark experiment init examples/lightning-logs --adapter lightning \
  --name "Lightning metrics" --id lightning-metrics
flagmark experiment validate examples/lightning-logs --strict
```

The legacy `runevidence init` and `runevidence validate` commands remain supported.

Each numeric cell becomes a schema 0.4 `csv-cell` result named `<metric> @ <step>`;
sparse cells are skipped.
