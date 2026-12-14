# Workspace study example

Two experiment folders, each with its own `runevidence.json`, composed by `rungraph.json`:

```
workspace-study/
  rungraph.json          workspace document
  baseline/              member manifest and metrics
  tuned/                 member manifest and metrics
```

```bash
flagmark workspace validate examples/workspace-study --strict
flagmark workspace report examples/workspace-study
flagmark workspace impact examples/workspace-study --from result:tuned#tuned-accuracy
flagmark workspace compare examples/workspace-study --metric test_accuracy
```

The legacy `rungraph` command accepts the same routes and arguments.

The workspace claim `tuned-higher` cites a result in the `tuned` member. All commands are
read-only and work offline; none rewrites a member manifest.
