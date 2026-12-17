# agent-capability-scanner

**Map what an AI agent can actually do when it reads something malicious.**

[![CI](https://github.com/akshayyswami/agent-capability-scanner/actions/workflows/ci.yml/badge.svg)](https://github.com/akshayyswami/agent-capability-scanner/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

An AI agent security scanner for teams building LLM apps in Python: it reports which side effects a prompt injection can trigger, whether a check in the code stops it, and where keys, personal data or internal addresses reach a prompt or a log.

> Status: pre-alpha. Not ready for use yet.

## The number

On <!-- eval:blind.programs -->40<!-- /eval --> small agent programs that no rule had been written for, the first run had precision <!-- eval:blind.first_run.scanner.all.precision:.2f -->0.73<!-- /eval --> and recall <!-- eval:blind.first_run.scanner.all.recall:.2f -->0.62<!-- /eval -->. It missed <!-- eval:blind.first_run.scanner.all.missed -->10<!-- /eval --> of <!-- eval:blind.labels -->26<!-- /eval --> faults and reported <!-- eval:blind.first_run.scanner.all.false -->6<!-- /eval --> that are not there. Two other scanners ran once on the same programs:

| | Faults found | False findings | Precision | Recall | Actions found | False | Leaks found | False |
|---|---|---|---|---|---|---|---|---|
| agent-capability-scanner | <!-- eval:blind.first_run.scanner.all.found -->16<!-- /eval --> | <!-- eval:blind.first_run.scanner.all.false -->6<!-- /eval --> | <!-- eval:blind.first_run.scanner.all.precision:.2f -->0.73<!-- /eval --> | <!-- eval:blind.first_run.scanner.all.recall:.2f -->0.62<!-- /eval --> | <!-- eval:blind.first_run.scanner.action.found -->8<!-- /eval --> | <!-- eval:blind.first_run.scanner.action.false -->4<!-- /eval --> | <!-- eval:blind.first_run.scanner.leaks.found -->8<!-- /eval --> | <!-- eval:blind.first_run.scanner.leaks.false -->2<!-- /eval --> |
| agent-audit 0.20.0 | <!-- eval:blind.first_run.agent_audit.best.all.found -->5<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.best.all.false -->11<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.best.all.precision:.2f -->0.31<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.best.all.recall:.2f -->0.19<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.best.action.found -->5<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.best.action.false -->11<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.best.leaks.found -->0<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.best.leaks.false -->0<!-- /eval --> |
| OrthoSec 0.14.0 | <!-- eval:blind.first_run.orthosec.best.all.found -->2<!-- /eval --> | <!-- eval:blind.first_run.orthosec.best.all.false -->0<!-- /eval --> | <!-- eval:blind.first_run.orthosec.best.all.precision:.2f -->1.00<!-- /eval --> | <!-- eval:blind.first_run.orthosec.best.all.recall:.2f -->0.08<!-- /eval --> | <!-- eval:blind.first_run.orthosec.best.action.found -->2<!-- /eval --> | <!-- eval:blind.first_run.orthosec.best.action.false -->0<!-- /eval --> | <!-- eval:blind.first_run.orthosec.best.leaks.found -->0<!-- /eval --> | <!-- eval:blind.first_run.orthosec.best.leaks.false -->0<!-- /eval --> |

There are <!-- eval:blind.labels_action -->13<!-- /eval --> actions (outside text can trigger a side effect) and <!-- eval:blind.labels_leak -->13<!-- /eval --> leaks (a key, personal data or an internal address in a prompt or a log).

What the table does not say:

- The labels follow this project's definition of a fault, on SDKs this project supports. The other tools have few rules for leaks (agent-audit one for logs, OrthoSec one for secrets in a system prompt), so compare the actions rather than the totals. Both also look for things that are not labeled here. Their output is read in the way that gives them the best score.
- OrthoSec found few of these faults, and unlike the other two it reported none that is not there.
- Of the <!-- eval:blind.first_run.scanner.all.missed -->10<!-- /eval --> faults this scanner missed, <!-- eval:blind.first_run.scanner.missed_in_silence -->7<!-- /eval --> were missed in silence. For the other <!-- eval:blind.first_run.scanner.missed_with_not_checked -->3<!-- /eval --> the output lists a place in that program that was not checked.
- The set is small and the programs are short. One fault more or less moves recall by about four points.

How the programs were written and labeled, every setting, and what this scanner got wrong: [evals/blind](evals/blind/README.md).

**Not a blind figure:** after that run, rules were added for the faults that were missed in silence. The scanner as it is in this repo now finds <!-- eval:blind.current.all.found -->23<!-- /eval --> of the <!-- eval:blind.labels -->26<!-- /eval --> faults and reports <!-- eval:blind.current.all.false -->7<!-- /eval --> that are not there (precision <!-- eval:blind.current.all.precision:.2f -->0.77<!-- /eval -->, recall <!-- eval:blind.current.all.recall:.2f -->0.88<!-- /eval -->). These rules were written with the programs in view, so this says nothing about unseen code. The table stays the first run, at commit `<!-- eval:blind.scanner_commit -->16b65e2<!-- /eval -->`.

### Regression check

On the sample apps the rules were written with, precision is <!-- eval:scanner.precision:.2f -->1.00<!-- /eval --> and recall <!-- eval:scanner.recall:.2f -->1.00<!-- /eval -->. That says nothing about other code.

- <!-- eval:faulty_apps -->10<!-- /eval --> apps with a planted fault and <!-- eval:clean_apps -->10<!-- /eval --> twins without it, on the OpenAI SDK, the Anthropic SDK, Bedrock, LangGraph and an MCP server.
- <!-- eval:labels -->14<!-- /eval --> labels: <!-- eval:scanner.true_positives -->14<!-- /eval --> found, <!-- eval:scanner.false_negatives -->0<!-- /eval --> missed, <!-- eval:scanner.false_positives -->0<!-- /eval --> false findings on any app. The guard class is right for <!-- eval:scanner.guard_class_right -->14<!-- /eval --> of them and the function for <!-- eval:scanner.function_right -->14<!-- /eval -->.
- Every label is shown by running the app, not only asserted. The model in those runs is a stand-in that obeys any instruction it reads. It shows what the code allows, not how often a real model would comply.

Reproduce: `make evals`

CI re-runs the apps, the programs and the scanner on each push, also the scanner as it was at the first run. It fails if a label stops holding, if the scanner misses a fault or flags a clean twin among the sample apps, if it falls below its first run, or if a figure here differs. The other two scanners are not run in CI. Their recorded findings are scored again.

## Demo

A 30-second GIF or screenshot goes here, in the first screen.

## Quickstart

Three commands at most, tested on a clean machine.

## Add it to your agent

Replace this section with setup for Claude Code, Claude Desktop, Codex, Cursor and VS Code, each under its own heading or a bold label. Run the Claude Code one yourself. For the others, copy the format from the client's current docs, link the page, give the date you read it, and say you did not run it. The audit needs at least three clients named.

## Use it in Claude Code

Replace this section. Once: the install line, the first-time setup, and the first check that proves it works. Each time: the exact command to type, what it does, and which files it writes (say which ones the next run overwrites). Test both on your own data, installed from the published package, not on the demo.

## Configuration

Replace this section with a table of every environment variable and flag the code reads: name, default, what it changes. If it reads none, say so. The audit fails when a variable the code reads is not named in the README or in `docs/`.

## Troubleshooting

Replace this section with one row for each failure you hit while testing the clean-machine path: what you see, why it happens, how to fix it.

## Privacy

Replace this section with what leaves the machine and where it goes. If nothing does, say so.

## How it works

```mermaid
flowchart LR
    source[untrusted source] -->|flows-into| context[model context]
    context -->|offers| tool[tool]
    tool -->|does| effect[side effect]
    tool -->|returns-to| context
    context -->|drives| effect
```

The analyzer reads every `.py` file in a project with Python's `ast` module. It does not run or import the project, and it calls no model.

1. **Graph.** It evaluates each function with abstract values: an SDK client, a project function, a list or dict and what it holds, a literal string, data from an untrusted source, or model output and which argument it came from. Values flow through parameters and return values, across modules, methods, closures and `**kwargs`, until nothing changes. A table of known APIs says which calls are model calls, untrusted sources, side effects, log calls or questions to a person.
2. **Paths.** From each side effect it walks back through the callers to the model whose output gets there, and from that model back to the outside text it reads. A path counts only if the model picks the target: the recipient, the URL, the file, the command, the SQL or its parameters. Text sent to an address fixed in the code does not. Outside a tool, a state change also counts when the code makes it because of what the model answered.
3. **Guards.** On every call along the path it reads the conditions that must hold, and asks what each one lets through. A path is limited by code only if every way to the side effect is, for every target argument.
4. **Leaks.** Keys, personal data, internal host names and IP addresses are followed from where they are read to prompts, tool results and logs. Taking the value out with `replace` or `re.sub` counts.

Each risky path gets one of these:

| Class | Meaning | Where it goes |
|---|---|---|
| `unguarded` | Nothing limits the target, or only checks that do not, such as `"@" in address` or a denylist. Those are listed under `checks_seen`. | `findings` |
| `prompt-only` | The same, but a sentence in the prompt or the tool description restricts the action. It is quoted. | `findings` |
| limited by code | A person answers first, or the target has to be in a list, match a fixed form, or stay in one folder. | `guarded` |
| not known | There is a check that cannot be read, such as a call into a policy package or a request to a policy service. | `not_checked` |

Every finding has the file and line of each step from the outside text to the side effect.

```
agent-capability-scanner scan PATH                              # findings as JSON
agent-capability-scanner scan PATH --format sarif -o out.sarif  # for code scanning tools
agent-capability-scanner graph PATH                             # the capability graph as JSON
```

`scan` exits with 1 when there are findings (`--exit-zero` turns that off) and with 2 when there was no Python file to read. What was not checked does not change the exit code. It is in the output, also in SARIF, and the count is printed.

## Limits

- Python only, and only the SDKs named above. A project that uses another agent framework or model SDK gets a `not_checked` entry for it, not findings on that part.
- It cannot tell whether a check is wise. A list that contains the wrong address, or a person who approves without reading, still counts as a limit.
- A number kept below a limit counts as limited, whatever the limit is. The argument next to it has to be limited too.
- Text typed by the person who runs the agent is trusted. In a web app, what visitors send is not.
- A variable keeps every value it was ever given. Guards are read in order, the values are not, so a finding can name a flow that cannot happen at run time.
- A check on the characters of a shell command is reported as not checked: it stops shell injection, but the model may still pick the target.
- Names chosen at run time (`getattr` with a computed name, `globals()`, `importlib`) and code passed to `exec` are not followed. They are listed in `not_checked`.
- In a very large project, what a class method does with `cls` is not followed. The class methods that use it are listed in `not_checked`.
- Secrets and personal data are recognized by the name of the variable, setting, field or column in the text of a query, and by the shape of text written in the code. A key in a field called `value` is missed, and so is what `SELECT *` returns. `print` does not count as a log.
- A request to a fixed address is judged by the named fields the model fills in. When the model picks the address, only the address is judged.
- The analysis knows common libraries by name. A side effect, a source or a check in a library it does not know is listed in `not_checked` when a tool reaches it, and is missed when the code gives no sign of it.
- Most projects take seconds. A large one where the same values flow through most of the code can still take minutes.
- It misses what it has no description of, often without saying so. On the unseen programs that was the case for <!-- eval:blind.first_run.scanner.missed_in_silence -->7<!-- /eval --> of the <!-- eval:blind.first_run.scanner.all.missed -->10<!-- /eval --> missed faults. Those causes are fixed, and other code will have others. The [benchmark page](evals/blind/README.md#what-this-scanner-got-wrong) lists them.
- SQLAlchemy is followed for rows of classes in the project, and for tables and statements built in the code. Rows of a class from somewhere else are listed in `not_checked`. What a class shows through its own `__repr__` or `__str__` is not followed.
- All measured programs are small. Good results on them do not show good results on a large codebase.
- The stand-in calls one tool per conversation, so the runs do not test what repeated calls could do.

## License

MIT
