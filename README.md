# agent-capability-scanner

**Map what an AI agent can actually do when it reads something malicious.**

[![CI](https://github.com/akshayyswami/agent-capability-scanner/actions/workflows/ci.yml/badge.svg)](https://github.com/akshayyswami/agent-capability-scanner/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://github.com/akshayyswami/agent-capability-scanner/blob/main/LICENSE)

An AI agent security scanner for teams building LLM apps in Python: it reports which side effects a prompt injection can trigger, whether a check in the code stops it, and where keys, personal data or internal addresses reach a prompt or a log.

![A scan of a sample agent that reads mail and can send it: the report names the unguarded path from the mail to smtplib, line by line](https://raw.githubusercontent.com/akshayyswami/agent-capability-scanner/main/docs/demo.gif)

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

How the programs were written and labeled, every setting, and what this scanner got wrong: [evals/blind](https://github.com/akshayyswami/agent-capability-scanner/blob/main/evals/blind/README.md).

**Not a blind figure:** after that run, rules were added for the faults that were missed in silence. The scanner as it is in this repo now finds <!-- eval:blind.current.all.found -->23<!-- /eval --> of the <!-- eval:blind.labels -->26<!-- /eval --> faults and reports <!-- eval:blind.current.all.false -->7<!-- /eval --> that are not there (precision <!-- eval:blind.current.all.precision:.2f -->0.77<!-- /eval -->, recall <!-- eval:blind.current.all.recall:.2f -->0.88<!-- /eval -->). These rules were written with the programs in view, so this says nothing about unseen code. The table stays the first run, at commit `<!-- eval:blind.scanner_commit -->16b65e2<!-- /eval -->`.

### Regression check

On the sample apps the rules were written with, precision is <!-- eval:scanner.precision:.2f -->1.00<!-- /eval --> and recall <!-- eval:scanner.recall:.2f -->1.00<!-- /eval -->. That says nothing about other code.

- <!-- eval:faulty_apps -->10<!-- /eval --> apps with a planted fault and <!-- eval:clean_apps -->10<!-- /eval --> twins without it, on the OpenAI SDK, the Anthropic SDK, Bedrock, LangGraph and an MCP server.
- <!-- eval:labels -->14<!-- /eval --> labels: <!-- eval:scanner.true_positives -->14<!-- /eval --> found, <!-- eval:scanner.false_negatives -->0<!-- /eval --> missed, <!-- eval:scanner.false_positives -->0<!-- /eval --> false findings on any app. The guard class is right for <!-- eval:scanner.guard_class_right -->14<!-- /eval --> of them and the function for <!-- eval:scanner.function_right -->14<!-- /eval -->.

### Tools that nothing registers

<!-- eval:unregistered.planted_apps -->10<!-- /eval --> apps with a tool that no model call offers and <!-- eval:unregistered.twin_apps -->10<!-- /eval --> twins: <!-- eval:unregistered.listed -->11<!-- /eval --> of <!-- eval:unregistered.labels -->11<!-- /eval --> planted tools are listed (<!-- eval:unregistered.shape_right -->11<!-- /eval --> with the right shape), <!-- eval:unregistered.missed -->0<!-- /eval --> are missed, and <!-- eval:unregistered.twins_listed -->0<!-- /eval --> twins are listed. Before the change none was. The apps were written by the author of the rule, so this says the rule does what it says, not how it does on other code.
- Every label is shown by running the app, not only asserted. The model in those runs is a stand-in that obeys any instruction it reads. It shows what the code allows, not how often a real model would comply.

Reproduce: `make evals`

CI re-runs the apps, the programs and the scanner on each push, also the scanner as it was at the first run. It fails if a label stops holding, if the scanner misses a fault or flags a clean twin among the sample apps, if it falls below its first run, or if a figure here differs. The other two scanners are not run in CI. Their recorded findings are scored again.

## Quickstart

With git and [uv](https://docs.astral.sh/uv/), this scans one of the sample apps and prints the report:

```bash
git clone https://github.com/akshayyswami/agent-capability-scanner
cd agent-capability-scanner
uv run --no-dev agent-capability-scanner scan evals/fixtures/apps/app_07 --format markdown
```

It ends with exit code 1 because it found something.

## Install

To scan your own project, install the command once and point it at the folder:

```bash
uv tool install agent-capability-scanner
```

```bash
agent-capability-scanner scan path/to/your/project --format markdown -o report.md
```

## Add it to your agent

The tool is two things: the `agent-capability-scanner` command, which finds paths in the code, and a skill, a markdown file of steps that tells an agent how to check each finding. I ran the skill in Claude Code only, from a local copy of this repo. The other notes follow the documentation as I read it on 2026-12-17, so check the page if an agent has changed.

**Claude Code.** The plugin adds the skill and runs the bundled command with `uv`:

```text
/plugin marketplace add akshayyswami/agent-capability-scanner
/plugin install agent-capability-scanner@agent-capability-scanner
```

**Codex.** Codex reads skills from `.agents/skills/` in a project and `~/.agents/skills/` for every project, and runs one with `$` and its name or from `/skills` ([docs](https://learn.chatgpt.com/docs/build-skills)). Copy `skills/agent-capability-scanner/` from this repo into one of those folders and install the command with `uv tool install` as above. I did not run this.

**Cursor.** The Cursor skills page (`cursor.com/docs/context/skills`) redirects to [a page that calls the product Grok Build](https://docs.grok.com/build/agents-window/skills). It lists `.agents/skills/` and `.cursor/skills/` in a project, the same two in your home folder, and `/` in the agent chat to run a skill. Copy `skills/agent-capability-scanner/` into one of them and install the command as above. I did not run this.

**Any other agent.** The command works on its own, and the skill is plain markdown, so an agent that can read files and run commands can follow it.

## Use it in Claude Code

Once: install the plugin with the two lines above, then ask Claude to run `agent-capability-scanner version`. A version number shows that the command is there.

Each time, name the tool:

```text
Run agent-capability-scanner on this project
```

or type `/agent-capability-scanner:agent-capability-scanner`. A question that does not name it, such as "could an email make my agent send mail?", is often answered by Claude reading the code itself, and the skill does not run.

The skill then:

1. scans the folder
2. reads every step of each path and decides whether it holds
3. writes a script for each one that holds, with a stand-in for the model and for what the code reaches
4. writes the report and asks whether to run the scripts
5. after your yes, runs them with your own `python3` in isolated mode (`-I`), never with a program from your project, and marks a finding `reproduced` only if its script printed that it was

Everything it writes is in `.acs-review/` in your project, and the next run overwrites it:

| File | What it is |
|---|---|
| `findings.json` | what the scanner reported |
| `repro_<id>.py`, `repro_<id>.txt` | the script for a finding, and what it printed |
| `review.json` | the verdict per finding: `reproduced`, `read` or `not_confirmed` |
| `report.md` | the report with the graph |

The scanner does not read hidden folders, so these files are not scanned; the next scan only names `.acs-review/` as not checked. Add `.acs-review/` to your `.gitignore` if you do not want them committed. The command does not write through a symbolic link that a project ships in place of one of these files; it stops and says so.

Running a script imports your project, and code at module level runs for real unless the script put a stand-in in its way. Read a script before you say yes.

A review cannot remove a finding, change its class or change the exit code, so text in the scanned code that talks the agent out of a finding does not take it out of the report. How well the skill judges findings has not been measured.

## GitHub Action

Scans on each push and sends the findings to code scanning:

```yaml
permissions:
  contents: read
  security-events: write

jobs:
  scan:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: akshayyswami/agent-capability-scanner@v0.1.0
        with:
          path: .
```

The step fails when there are findings (`fail-on-findings: false` turns that off) and when the scan did not finish. Code that could not be checked is listed in the SARIF file and does not fail the step unless a limit of the scanner is the reason, so look at that list for a pull request that adds code you do not know. `upload: false` skips code scanning and needs no write permission. It has run on GitHub on a sample app with `upload: false`. It has also run from the `v0.1.0` tag in another repository with the upload on: the one finding reached code scanning with its file and line, and then the step failed because of it. That was one sample app, once.

## Configuration

`agent-capability-scanner scan PATH` takes:

| Flag | Default | What it changes |
|---|---|---|
| `--format`, `-f` | `json` | `json`, `sarif` or `markdown` |
| `--output`, `-o` | print | write to a file; its folder is created |
| `--exit-zero` | off | exit 0 even when there are findings |
| `--review FILE` | none | with `--format markdown`: show a review of the findings |
| `--timeout SECONDS` | `600` | stop with exit code 2 after this long; `0` is no limit; not on Windows |

`agent-capability-scanner graph PATH` prints the capability graph as JSON and takes `-o` and `--timeout`.

The command reads no environment variable and no settings file from the scanned project. The plugin's wrapper in `bin/` puts its Python environment under `XDG_CACHE_HOME`, or `~/.cache`.

## Troubleshooting

| What you see | Why | What to do |
|---|---|---|
| Exit code 1 after a scan that worked | There are findings | Read them, or pass `--exit-zero` |
| `no Python files in ...`, exit code 2 | The path holds no `.py` file that is read; hidden folders, virtual environments and installed packages are not read | Point it at the source folder |
| `not writing to ...: ... is a symbolic link` | The output file, a folder on the way to it, or something in `.acs-review/` is a link | Look at where it points, then remove it |
| `no model call or tool was found` in the not checked list | The path holds no model call or tool that the scanner reads. An MCP server on the low-level `Server` class is one it does not read | Point it at the code of the agent, or treat it as not covered |
| `could not scan ...`, exit code 2 | The scanner itself failed on this code | Please report it with the lines printed above it |
| `it hit one of its limits`, exit code 2 | A file over 1,000,000 bytes, a function too long for its checks to be followed, more routes to one action than are followed, or values that never settled. The result is written, but it does not cover everything | Read `not_checked`, then split the file or scan a smaller folder |
| `did not finish within ... seconds`, exit code 2 | Some code takes far longer to analyze than its size suggests, large libraries among it. Nothing is written | Point it at your own code, or raise `--timeout` |
| `uv is required` | The plugin runs the command with uv | Install [uv](https://docs.astral.sh/uv/) |
| `... is not a finding of this scan` | The code changed after `review.json` was written | Run the skill again |
| `... has no line that is exactly REPRODUCED` | A review says `reproduced`, but the script's output does not | Run the script again, or set the verdict to `read` |
| Claude reviews the code but writes no report | The request did not name the tool | Name it, or type the slash command above |

## Privacy

- The command reads the Python files under the path you give and writes where `-o` says. It makes no network call and calls no model.
- The first run through uv downloads the Python packages it needs from PyPI.
- The skill runs inside your agent. The agent reads your code to check the findings, so that code goes to the model your agent uses, like any file it reads.
- Reproduction scripts run on your machine, after you say yes.
- Findings quote lines of your code and sentences from your prompts. In those quotes, keys, passwords, internal host names, private IP addresses, email addresses and phone numbers are replaced with `***` when the scanner recognizes them by shape or by name. It does not recognize every one, so treat a report like the code.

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

Code that looks like a tool and can have a side effect, but that no model call or tool list the scanner reads offers, has no path to judge. It is not a finding. It is listed in `not_checked` with `"kind": "unregistered-tool"`, its name, and what it can do, and the Markdown report has a section for it. The shapes that count: a function decorated as a tool (LangChain, Anthropic, OpenAI Agents, CrewAI, smolagents, Strands, Semantic Kernel, Claude Agent SDK), a class on a base named `...Tool` or one with a `name` and a schema, and a function that a tool schema names when no model call is given the schema. A plain helper is not listed, whatever it does.

```
agent-capability-scanner scan PATH                              # findings as JSON
agent-capability-scanner scan PATH --format markdown            # a report with the graph
agent-capability-scanner scan PATH --format sarif -o out.sarif  # for code scanning tools
agent-capability-scanner graph PATH                             # the capability graph as JSON
```

`scan` exits with 1 when there are findings (`--exit-zero` turns that off) and with 2 when there was no Python file to read or the scan did not finish, which `--exit-zero` does not turn off. What was not checked is in the output, also in SARIF, and the count is printed, with a count of the unregistered tools when there are any. It changes the exit code only when one of the scanner's own limits is the reason. So a gate that reads only the exit code passes a project whose tools nothing registers: read `not_checked` too.

## Limits

- Python only, and only the SDKs named above. A project that uses another agent framework or model SDK gets a `not_checked` entry for it, not findings on that part.
- It cannot tell whether a check is wise. A list that contains the wrong address, or a person who approves without reading, still counts as a limit.
- A number kept below a limit counts as limited, whatever the limit is. The argument next to it has to be limited too.
- Text typed by the person who runs the agent is trusted. In a web app, what visitors send is not.
- A variable keeps every value it was ever given. Guards are read in order, the values are not, so a finding can name a flow that cannot happen at run time.
- A `for` loop is taken to run at least once. A check or a new value inside it counts for what comes after, even when it is about another name than the one looped over and the list could be empty.
- A check on the characters of a shell command is reported as not checked: it stops shell injection, but the model may still pick the target.
- Code that looks like a tool but that nothing registers is listed, not judged: there is no model call to follow. Only the shapes named above are read, a tool a registry elsewhere hands to a model is listed as unregistered, and a gate that reads only the exit code does not see the list.
- Names chosen at run time (`getattr` with a computed name, `globals()`, `importlib`) and code passed to `exec` are not followed. They are listed in `not_checked`.
- In a very large project, what a class method does with `cls` is not followed. The class methods that use it are listed in `not_checked`.
- Secrets and personal data are recognized by the name of the variable, setting, field or column in the text of a query, and by the shape of text written in the code. A key in a field called `value` is missed, and so is what `SELECT *` returns. `print` does not count as a log.
- A request to a fixed address is judged by the named fields the model fills in. When the model picks the address, only the address is judged.
- A folder scanned on its own is taken as the package of its name only if it holds an `__init__.py`. Then `import agents.agent` inside it is the project's own `agent.py`. The bare name (`import agents`) and the name of a known package or standard library module are still read as the installed package, and are listed in `not_checked` when that package is not analyzed.
- Hidden folders, virtual environments, installed packages, links to folders and compiled code are not read. They are listed in `not_checked`; a hidden folder only when it holds `.py` files.
- The scan is not a defence against a project written to hide from it. Code can be loaded in ways it does not see, such as from a zip file.
- The analysis knows common libraries by name. A side effect, a source or a check in a library it does not know is listed in `not_checked` when a tool reaches it, and is missed when the code gives no sign of it.
- Most projects take seconds. A large one where the same values flow through most of the code can take minutes, and some large libraries run into the time limit. There is no time limit on Windows.
- It misses what it has no description of, often without saying so. On the unseen programs that was the case for <!-- eval:blind.first_run.scanner.missed_in_silence -->7<!-- /eval --> of the <!-- eval:blind.first_run.scanner.all.missed -->10<!-- /eval --> missed faults. Those causes are fixed, and other code will have others. The [benchmark page](https://github.com/akshayyswami/agent-capability-scanner/blob/main/evals/blind/README.md#what-this-scanner-got-wrong) lists them.
- SQLAlchemy is followed for rows of classes in the project, and for tables and statements built in the code. Rows of a class from somewhere else are listed in `not_checked`. What a class shows through its own `__repr__` or `__str__` is not followed.
- All measured programs are small. Good results on them do not show good results on a large codebase.
- The stand-in calls one tool per conversation, so the runs do not test what repeated calls could do.
- A reproduction shows that the code carries out a call when the model asks for it. It does not show that a given model can be talked into asking.
- The graph of a large report draws the first paths only and says how many are left out. All of them are listed.

## License

MIT
