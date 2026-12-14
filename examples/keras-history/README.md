# Keras history example

A Keras training history saved with `index_label="epoch"`:

```bash
flagmark experiment init examples/keras-history --adapter keras \
  --name "Keras history" --id keras-history
flagmark experiment validate examples/keras-history --strict
```

The legacy `runevidence init` and `runevidence validate` commands remain supported.

Each numeric metric cell becomes a schema 0.4 result with a `csv-cell` locator.
