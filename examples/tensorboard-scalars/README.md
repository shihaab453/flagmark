# TensorBoard scalars example

Two runs (`baseline`, `tuned`) written as TensorBoard event files. The event bytes are
committed fixtures produced by the repository's test-only writer; no TensorFlow is needed.

```bash
pip install -e . -e ./packages/runevidence-tensorboard
flagmark experiment validate examples/tensorboard-scalars --strict
flagmark experiment inspect examples/tensorboard-scalars
flagmark experiment matrix examples/tensorboard-scalars
```

The legacy `runevidence validate`, `runevidence inspect` and `runevidence matrix`
commands remain supported.

The committed `runevidence.json` is schema 0.5: one `tensorboard` locator per scalar with
`tag`, `step` and `occurrence`. `validate` re-reads the event files and checks each recorded
value.
