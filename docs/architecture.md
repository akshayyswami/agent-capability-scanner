# Architecture

The analyzer reads a project's source and builds a capability graph. It does not run the project. Findings, guards and SARIF are M3.

```mermaid
flowchart LR
    disk[project folder] --> files[adapters/files.py: read .py files]
    files --> project[core/project.py: modules, functions, classes]
    project --> interp[core/interpreter.py and evaluate.py: data flow to a fixed point]
    catalog[core/catalog: known APIs] --> interp
    interp --> record[core/record.py: model calls, sources, effects, calls, tools]
    record --> graph[core/graph.py: nodes, edges, not_checked]
    graph --> cli[cli.py: JSON]
```

The measurement around it:

```mermaid
flowchart LR
    apps[evals/fixtures/apps] --> run[harness: stand-in model and wire]
    run --> proofs[proofs: what each app lets happen]
    labels[faults.yaml] --> proofs
    labels --> score[score.py: precision and recall]
    findings[a scanner's findings] --> score
```

## The analyzer

- `core/values.py`: the abstract values. Each is named by the place in the code that created it, so there are finitely many and the loop ends.
- `core/project.py`: parses every file, names every function and class (`module:Class.method`), and resolves project imports, including relative imports and re-exports.
- `core/interpreter.py`, `core/evaluate.py`, `core/expressions.py`: evaluate each module and function, bind arguments to parameters, and repeat until nothing changes. A function gets one context per call site; one nobody calls is evaluated with its annotations, and a tool's parameters carry model output.
- `core/catalog/`: what the SDKs and the standard library do. `providers.py` has model calls and tool registration, `sinks.py` sources and side effects, `builtins.py` containers and built-ins. A call the catalog does not describe passes its arguments' data to its result and nothing else.
- `core/tools.py`: reads a tool list (dicts, decorated functions, `BaseTool` classes, `ToolNode`) into named tools.
- `core/graph.py`: links tools to their code and builds the nodes and edges. Every edge and node id is sorted, so the same project gives the same JSON on every run.

## Rules

- `core/` is pure logic: no network, no disk, no model calls. It never imports from `adapters/`.
- `adapters/` does all I/O and is passed into `core/`. That is what keeps unit tests and evals cheap.
- `cli.py` and `server.py` stay thin: parse, call `core/`, print. Logic that grows there moves to `core/`.
