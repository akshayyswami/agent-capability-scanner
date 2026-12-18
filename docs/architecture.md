# Architecture

The analyzer reads a project's source, builds a capability graph, and judges the paths in it. It does not run the project.

```mermaid
flowchart LR
    disk[project folder] --> files[adapters/files.py: read .py files]
    files --> project[core/project.py: modules, functions, classes]
    project --> interp[core/interpreter.py and evaluate.py: data flow to a fixed point]
    catalog[core/catalog: known APIs] --> interp
    interp --> record[core/record.py: model calls, sources, effects, calls, tools]
    record --> graph[core/graph.py: nodes, edges, not_checked]
    graph --> paths[core/paths.py: from a source to a side effect]
    conditions[core/conditions.py: what must hold at each call] --> guards[core/guards.py: what a check lets through]
    guards --> paths
    routes[core/routes.py: LangGraph edges] --> paths
    record --> leaks[core/leaks.py: keys and personal data]
    paths --> findings[core/findings.py: findings, guarded, not_checked]
    leaks --> findings
    graph --> cli[cli.py: JSON or SARIF]
    findings --> cli
    review[core/review.py: verdicts a reviewer gives] --> report[core/report.py: Markdown and the graph]
    findings --> report
    report --> cli
```

`cli.py` prints JSON, SARIF or Markdown. The review is read from a file that the skill writes (`skills/agent-capability-scanner/SKILL.md`). The skill scans, reads each path, writes a reproduction script with a stand-in model, and asks before running it, because running it imports the project. Everything it writes is in `.acs-review/` of the scanned folder. The analyzer itself still runs nothing.

The measurement around it:

```mermaid
flowchart LR
    apps[evals/fixtures/apps] --> run[harness: stand-in model and wire]
    run --> proofs[proofs: what each app lets happen]
    labels[faults.yaml] --> proofs
    labels --> score[score.py: precision and recall]
    apps --> scan[scan_corpus.py: this scanner, one app at a time]
    scan --> score
    findings[another scanner's findings] --> score
```

The blind set has a measurement of its own (`evals/blind/`). Dashed arrows run only by hand.

```mermaid
flowchart LR
    sums[SHA256SUMS] --> same[frozen.py: nothing has changed]
    set[programs, labels, mapping] --> same
    set --> runs[proofs.py and runs/: what each program lets happen]
    set -.-> bench[benchmark.py: three scanners, once]
    bench -.-> record[baseline/blind-first-run.json: raw findings]
    git[source tree of 16b65e2] --> replay[replay.py: this scanner as it was]
    replay --> equal[same findings as in the record]
    record --> equal
    record --> scoring[scoring.py: mapping and readings]
    now[this scanner as it is now] --> scoring
    scoring --> figures[figures.py, called by measure.py]
```

`runs/` puts a stand-in in place of everything outside a program: web, AWS, mail, commands, and the packages that are not installed.

## The analyzer

- `core/values.py`: the abstract values. Each is named by the place in the code that created it, so there are finitely many and the loop ends.
- `core/project.py`: parses every file, names every function and class (`module:Class.method`), and resolves project imports, including relative imports and re-exports.
- `core/interpreter.py`, `core/evaluate.py`, `core/expressions.py`: evaluate each module and function, bind arguments to parameters, and repeat until nothing changes. A function gets one context per call site; one nobody calls is evaluated with its annotations, and a tool's parameters carry model output.
- `core/watch.py`: notes what each context reads, so that a round leaves out the contexts that would find the same again. Code that runs during the analysis has to read and write through it: `Interpreter.get`, `Heap.get` and `Heap.entries` to read, `Watch.grow` and `Heap.add` to add values, `Interpreter.keep_last` for an entry that only keeps its last value. A read that goes past it can leave a context with old values.
- `core/names.py`: names of things outside the project. They are kept in full unless a loop in the code makes too many. A new place that compares a name with one of three or more parts needs that name in the catalog or in `STARTS`; a test looks for this.
- `core/catalog/`: what the SDKs and the standard library do. `providers.py` has model calls and tool registration, `sinks.py` sources and side effects, `builtins.py` containers and built-ins, `people.py` questions to a person and what is printed before them, `private.py` environment, settings, redaction and logs, `sql.py` the columns of a query, `orm.py` SQLAlchemy, `requests.py` what web apps and cloud functions are sent, `tables.py` pandas, `runners.py` calls that run a function given to them. A call the catalog does not describe passes its arguments' data to its result and nothing else.
- `core/mapped.py`: the classes of the project that stand for database tables, with their columns and the classes their relations lead to. Read from the source once, before the analysis.
- `core/record.py`: what the analysis writes down for later. `not_checked` only grows. `open_points` is for what a later round can still find out, such as the class of a row: the last evaluation decides.
- `core/tools.py`: reads a tool list (dicts, decorated functions, `BaseTool` classes, `ToolNode`) into named tools.
- `core/graph.py`: links tools to their code and builds the nodes and edges. Every edge and node id is sorted, so the same project gives the same JSON on every run.

## From the graph to findings

`core/scan.py` runs the steps below. The graph itself does not change: a guard belongs to one path, and the same side effect can be guarded on one path and open on another.

- `core/unregistered.py`: after the graph is built and before the paths are judged, lists tool-shaped code that no tool or model of the graph reaches and that has an effect, as `not_checked` entries (`kind: "unregistered-tool"`). It reads the graph's edges, the call table, the classes of the project and `Interpreter.decorated` (the outside names that decorate each function, written during the analysis and read by nothing else). It starts only if some effect has no `does` or `drives` edge, and it never makes a finding. The graph and the `graph` command do not show it.
- `core/redact.py`: values only grow while the analysis runs, so it cannot forget a key halfway. If the first run saw one taken out of a text, the analysis runs a second time with that knowledge.
- `core/paths.py`: walks back from each side effect through its callers to the model, and from the model to the outside text. Every way is judged on its own, and the least protected one is reported.
- `core/targets.py`: which arguments of a side effect decide what it does, and which are only text.
- `core/conditions.py`: for each call in a function, the tests that hold when it runs, from the syntax alone: early returns, loops, `try`, `match`, short circuits.
- `core/guards.py`: evaluates one test with the settled values and says which arguments of the tool call it limits. `core/patterns.py` does this for regular expressions, `core/verdicts.py` combines the answers: all of them on one path, the weakest of several.
- `core/routes.py`: whether a LangGraph graph can get from the model to a node without stopping for a person.
- `core/sensitive.py`, `core/leaks.py`: which names and texts are secret or personal, and where they come out. A whole request, such as the event of a cloud function, has a `record` mark. If it comes out in one piece, it counts as the personal fields that the code reads from it somewhere.
- `core/findings.py`, `core/sarif.py`: the output. A finding without a path cannot be made. Keys and passwords written in the code are replaced in every text that is quoted.

## Rules

- `core/` is pure logic: no network, no disk, no model calls. It never imports from `adapters/`.
- `adapters/` does all I/O and is passed into `core/`. That is what keeps unit tests and evals cheap.
- `cli.py` and `server.py` stay thin: parse, call `core/`, print. Logic that grows there moves to `core/`.
