# Architecture

The analyzer is not built yet (M2). What exists is the measurement around it.

```mermaid
flowchart LR
    apps[evals/fixtures/apps] --> run[harness: stand-in model and wire]
    run --> proofs[proofs: what each app lets happen]
    labels[faults.yaml] --> proofs
    labels --> score[score.py: precision and recall]
    findings[a scanner's findings] --> score
```

The planned shape of the tool itself:

```mermaid
flowchart LR
    input[Input] --> core[core: pure logic]
    adapters[adapters: all I/O] --> core
    core --> output[Result]
```

## Rules

- `core/` is pure logic: no network, no disk, no model calls. It never imports from `adapters/`.
- `adapters/` does all I/O and is passed into `core/`. That is what keeps unit tests and evals cheap.
- `cli.py` and `server.py` stay thin: parse, call `core/`, print. Logic that grows there moves to `core/`.
