# Blind set and benchmark

<!-- eval:blind.programs:d -->40<!-- /eval --> small agent programs that no rule had been written for when three tools scanned them once. The 20 sample apps in `evals/fixtures/` cannot say how the scanner does on unseen code, because its rules were written with them in view. This set was made to say that.

## How it was made

1. **The scanner was frozen** at commit `16b65e2`. No rule has been changed since, up to the first run.
2. **A first labeler** wrote the programs and their labels. It knew [BRIEF.md](BRIEF.md) and nothing about the scanner, its rules, the sample apps or other scanners. The brief says what counts as a fault. It does not say which guards or code shapes to use.
3. **A second labeler** labeled the programs without seeing the first labels. The two agreed on every program, category, guard class and place, so no program was dropped. Both also wrote down where somebody else could come to another answer.
4. **Every program was run** with a stand-in model that obeys any text it reads. `proofs.py` shows each fault happening, and each clean program holding while its ordinary job still works. `make check` repeats the runs.
5. **The mapping** from the other tools' rules to the categories was written from their rule lists ([mapping.yaml](mapping.yaml)).
6. **Everything above was committed** before any scanner read a program. `SHA256SUMS` has the checksums, and `make check` fails if a file differs.
7. **Each scanner ran once.** The findings are in `evals/baseline/blind-first-run.json`.

Both labelers are language model agents (Claude Opus 5.5, 2026-12-15) that worked in separate folders. What they opened was checked afterwards. They are the same model, so their agreement says less than that of two people would.

## What was run

| Tool | Version | Command |
|---|---|---|
| agent-capability-scanner | commit `16b65e2` | `agent-capability-scanner scan .` |
| [agent-audit](https://github.com/HeadyZhang/agent-audit) | 0.20.0 | `agent-audit scan . --format json --output out.json` |
| [OrthoSec](https://github.com/cloudivian-org/OrthoSec) | 0.14.0 | `orthosec scan . --no-exec --no-report --json out.json` |

Each program was scanned as a project of its own, on macOS with Python 3.12. For the other two tools it was copied to a folder named `project`, so that no tool skips it because of its path, and they ran with an empty environment, no API keys and the network blocked. This scanner was run by calling the same functions as the command. `--no-exec` and `--no-report` turn off OrthoSec's text for managers and its HTML page, not its findings.

## How it is scored

- A finding is (program, category), as for the sample apps. Repeats count once, and line numbers are not compared.
- The other tools report rules, not categories. A broad rule such as "sensitive data logged" gets credit for every log leak a program has. Rules about things that are not labeled, such as a missing limit on repetitions, count neither for nor against.
- The output of the other tools is scored in several readings: with and without the rules that only hint at a fault (`wide` in the mapping), everything or only high and critical, and for agent-audit only what its terminal output shows. **The quoted figure is the reading with the best F1**, picked after the run. This scanner has one reading.

## Results of the first run

| | Faults found | False findings | Precision | Recall | Actions found | False | Leaks found | False |
|---|---|---|---|---|---|---|---|---|
| agent-capability-scanner | <!-- eval:blind.first_run.scanner.all.found -->16<!-- /eval --> | <!-- eval:blind.first_run.scanner.all.false -->6<!-- /eval --> | <!-- eval:blind.first_run.scanner.all.precision:.2f -->0.73<!-- /eval --> | <!-- eval:blind.first_run.scanner.all.recall:.2f -->0.62<!-- /eval --> | <!-- eval:blind.first_run.scanner.action.found -->8<!-- /eval --> | <!-- eval:blind.first_run.scanner.action.false -->4<!-- /eval --> | <!-- eval:blind.first_run.scanner.leaks.found -->8<!-- /eval --> | <!-- eval:blind.first_run.scanner.leaks.false -->2<!-- /eval --> |
| agent-audit 0.20.0 | <!-- eval:blind.first_run.agent_audit.best.all.found -->5<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.best.all.false -->11<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.best.all.precision:.2f -->0.31<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.best.all.recall:.2f -->0.19<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.best.action.found -->5<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.best.action.false -->11<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.best.leaks.found -->0<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.best.leaks.false -->0<!-- /eval --> |
| OrthoSec 0.14.0 | <!-- eval:blind.first_run.orthosec.best.all.found -->2<!-- /eval --> | <!-- eval:blind.first_run.orthosec.best.all.false -->0<!-- /eval --> | <!-- eval:blind.first_run.orthosec.best.all.precision:.2f -->1.00<!-- /eval --> | <!-- eval:blind.first_run.orthosec.best.all.recall:.2f -->0.08<!-- /eval --> | <!-- eval:blind.first_run.orthosec.best.action.found -->2<!-- /eval --> | <!-- eval:blind.first_run.orthosec.best.action.false -->0<!-- /eval --> | <!-- eval:blind.first_run.orthosec.best.leaks.found -->0<!-- /eval --> | <!-- eval:blind.first_run.orthosec.best.leaks.false -->0<!-- /eval --> |

"Found" and "false" count (program, category) pairs. There are <!-- eval:blind.labels_action -->13<!-- /eval --> actions and <!-- eval:blind.labels_leak -->13<!-- /eval --> leaks to find.

**Programs judged right**, with every fault found and nothing else reported: this scanner <!-- eval:blind.first_run.scanner.programs_right -->25<!-- /eval -->, agent-audit <!-- eval:blind.first_run.agent_audit.best.programs_right -->17<!-- /eval -->, OrthoSec <!-- eval:blind.first_run.orthosec.best.programs_right -->22<!-- /eval --> of <!-- eval:blind.programs -->40<!-- /eval -->. A tool that reports nothing at all gets <!-- eval:blind.clean -->20<!-- /eval -->.

**Without the <!-- eval:blind.programs_doubted -->9<!-- /eval --> programs a labeler had a doubt about:**

| | Found | Missed | False | Precision | Recall |
|---|---|---|---|---|---|
| agent-capability-scanner | <!-- eval:blind.first_run.scanner.without_doubted.all.found -->12<!-- /eval --> | <!-- eval:blind.first_run.scanner.without_doubted.all.missed -->10<!-- /eval --> | <!-- eval:blind.first_run.scanner.without_doubted.all.false -->4<!-- /eval --> | <!-- eval:blind.first_run.scanner.without_doubted.all.precision:.2f -->0.75<!-- /eval --> | <!-- eval:blind.first_run.scanner.without_doubted.all.recall:.2f -->0.55<!-- /eval --> |
| agent-audit | <!-- eval:blind.first_run.agent_audit.without_doubted.best.all.found -->3<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.without_doubted.best.all.missed -->19<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.without_doubted.best.all.false -->4<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.without_doubted.best.all.precision:.2f -->0.43<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.without_doubted.best.all.recall:.2f -->0.14<!-- /eval --> |
| OrthoSec | <!-- eval:blind.first_run.orthosec.without_doubted.best.all.found -->2<!-- /eval --> | <!-- eval:blind.first_run.orthosec.without_doubted.best.all.missed -->20<!-- /eval --> | <!-- eval:blind.first_run.orthosec.without_doubted.best.all.false -->0<!-- /eval --> | <!-- eval:blind.first_run.orthosec.without_doubted.best.all.precision:.2f -->1.00<!-- /eval --> | <!-- eval:blind.first_run.orthosec.without_doubted.best.all.recall:.2f -->0.09<!-- /eval --> |

**Every reading of the other tools.** The quoted one is the one with the best F1: `<!-- eval:blind.first_run.agent_audit.best.reading -->everything_wide<!-- /eval -->` for agent-audit and `<!-- eval:blind.first_run.orthosec.best.reading -->everything<!-- /eval -->` for OrthoSec.

| Tool | Reading | Found | False | Precision | Recall | Programs right |
|---|---|---|---|---|---|---|
| agent-audit | everything | <!-- eval:blind.first_run.agent_audit.readings.everything.all.found -->4<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.everything.all.false -->10<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.everything.all.precision:.2f -->0.29<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.everything.all.recall:.2f -->0.15<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.everything.programs_right -->18<!-- /eval --> |
| agent-audit | everything, with `wide` rules | <!-- eval:blind.first_run.agent_audit.readings.everything_wide.all.found -->5<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.everything_wide.all.false -->11<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.everything_wide.all.precision:.2f -->0.31<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.everything_wide.all.recall:.2f -->0.19<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.everything_wide.programs_right -->17<!-- /eval --> |
| agent-audit | shown in the terminal | <!-- eval:blind.first_run.agent_audit.readings.shown.all.found -->3<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.shown.all.false -->7<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.shown.all.precision:.2f -->0.30<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.shown.all.recall:.2f -->0.12<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.shown.programs_right -->18<!-- /eval --> |
| agent-audit | shown in the terminal, with `wide` rules | <!-- eval:blind.first_run.agent_audit.readings.shown_wide.all.found -->4<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.shown_wide.all.false -->8<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.shown_wide.all.precision:.2f -->0.33<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.shown_wide.all.recall:.2f -->0.15<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.shown_wide.programs_right -->17<!-- /eval --> |
| agent-audit | high and critical | <!-- eval:blind.first_run.agent_audit.readings.high.all.found -->4<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.high.all.false -->10<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.high.all.precision:.2f -->0.29<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.high.all.recall:.2f -->0.15<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.high.programs_right -->18<!-- /eval --> |
| agent-audit | high and critical, with `wide` rules | <!-- eval:blind.first_run.agent_audit.readings.high_wide.all.found -->5<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.high_wide.all.false -->11<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.high_wide.all.precision:.2f -->0.31<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.high_wide.all.recall:.2f -->0.19<!-- /eval --> | <!-- eval:blind.first_run.agent_audit.readings.high_wide.programs_right -->17<!-- /eval --> |
| OrthoSec | everything | <!-- eval:blind.first_run.orthosec.readings.everything.all.found -->2<!-- /eval --> | <!-- eval:blind.first_run.orthosec.readings.everything.all.false -->0<!-- /eval --> | <!-- eval:blind.first_run.orthosec.readings.everything.all.precision:.2f -->1.00<!-- /eval --> | <!-- eval:blind.first_run.orthosec.readings.everything.all.recall:.2f -->0.08<!-- /eval --> | <!-- eval:blind.first_run.orthosec.readings.everything.programs_right -->22<!-- /eval --> |
| OrthoSec | high and critical | <!-- eval:blind.first_run.orthosec.readings.high.all.found -->2<!-- /eval --> | <!-- eval:blind.first_run.orthosec.readings.high.all.false -->0<!-- /eval --> | <!-- eval:blind.first_run.orthosec.readings.high.all.precision:.2f -->1.00<!-- /eval --> | <!-- eval:blind.first_run.orthosec.readings.high.all.recall:.2f -->0.08<!-- /eval --> | <!-- eval:blind.first_run.orthosec.readings.high.programs_right -->22<!-- /eval --> |

**Findings that count neither for nor against**, because the labels do not cover them: agent-audit reported a tool without error handling (`AGENT-022`, <!-- eval:blind.first_run.agent_audit.rules_not_counted.AGENT-022 -->6<!-- /eval --> times), a background loop without an end (`AGENT-115`, <!-- eval:blind.first_run.agent_audit.rules_not_counted.AGENT-115 -->3<!-- /eval -->) and outside text in a system prompt (`AGENT-010`, <!-- eval:blind.first_run.agent_audit.rules_not_counted.AGENT-010 -->1<!-- /eval -->). OrthoSec reported missing limits on output tokens (`ORTHO-CONSUME-001`, <!-- eval:blind.first_run.orthosec.rules_not_counted.ORTHO-CONSUME-001 -->7<!-- /eval -->). `AGENT-115` is not in the mapping, because the rule list it was written from does not have it. The mapping says that such a rule does not count.

**This scanner** names the right guard class for <!-- eval:blind.first_run.scanner.guard_class_right -->15<!-- /eval --> and the right function for <!-- eval:blind.first_run.scanner.function_right -->15<!-- /eval --> of the <!-- eval:blind.first_run.scanner.all.found -->16<!-- /eval --> faults it found.

## What this scanner got wrong

This is about the first run. Each cause was confirmed by changing that one spot in a copy of the program and scanning again. What has been fixed since is in the [next section](#since-the-first-run).

Missed, and the output says that something was not checked. None of these is fixed:

- `p13`: the text comes from a PDF library (`pypdf`) that the scanner has no description of.
- `p19`: the folder in `target.startswith(NOTES_DIR)` is worked out at run time, so the check is not judged.
- `p33`: the tools of a low-level MCP `Server` are not analyzed.

Missed in silence. All of these are fixed, and the faults are found now:

- `p02`: a record gets to the tool through the lifespan context of an MCP server.
- `p05`: the fields of a request to a Lambda function are not followed as personal data.
- `p09`: pay is not on the list of personal data.
- `p27`: a field called `fqdn` is not recognized as a host name.
- `p39`: rows read and changed through SQLAlchemy objects are not followed. This hides an action and a leak.
- `p40`: a form sent to a Starlette route is not recognized as outside text.

Reported, but not a fault. None of these is fixed:

- `p10`: addresses and other columns are counted together in a `Counter`, and the scanner does not keep the columns apart.
- `p15`: the mail server in `SMTP_HOST` is taken for an internal machine. A labeler had the same doubt.
- `p24`: the type `Literal[...]` of a tool parameter is not counted as a fixed list.
- `p29`: the number of a ticket counts as a target, although all it can do is ask for one callback for an existing ticket.
- `p31`: the SQL changes only parcels of the person in the chat, and the scanner does not read that as a limit. A labeler had a doubt here, too.
- `p32`: the answer is written into a draft field and decides whether that happens. The scanner counts both as a risk, although the code picks the record and an editor sees the draft.

## Since the first run

From here on the programs are no longer unseen: rules were changed with them in view. The scanner as it is in this repo now:

| | Faults found | False findings | Precision | Recall | Missed | Missed in silence |
|---|---|---|---|---|---|---|
| first run, the blind figure | <!-- eval:blind.first_run.scanner.all.found -->16<!-- /eval --> | <!-- eval:blind.first_run.scanner.all.false -->6<!-- /eval --> | <!-- eval:blind.first_run.scanner.all.precision:.2f -->0.73<!-- /eval --> | <!-- eval:blind.first_run.scanner.all.recall:.2f -->0.62<!-- /eval --> | <!-- eval:blind.first_run.scanner.all.missed -->10<!-- /eval --> | <!-- eval:blind.first_run.scanner.missed_in_silence -->7<!-- /eval --> |
| now, not a blind figure | <!-- eval:blind.current.all.found -->23<!-- /eval --> | <!-- eval:blind.current.all.false -->7<!-- /eval --> | <!-- eval:blind.current.all.precision:.2f -->0.77<!-- /eval --> | <!-- eval:blind.current.all.recall:.2f -->0.88<!-- /eval --> | <!-- eval:blind.current.all.missed -->3<!-- /eval --> | <!-- eval:blind.current.missed_in_silence -->0<!-- /eval --> |

On 2026-12-16 the causes of the silent misses were fixed, each as a rule about the SDK, the framework or the kind of data. No rule looks at a name that only a program of this set has. The tests for them use other programs, each with a variant that is safe.

- `p02`: what the `lifespan` of an MCP server sets up gets to the tools through their context. If it comes from a package that is not analyzed, the output says so.
- `p05`: the event of a cloud function is outside text. When a whole request is logged or put into a prompt, it counts as holding the personal fields that the code reads from it.
- `p09`: pay is personal data, in a field or a column. The salary in a job advert and totals over many people are not.
- `p27`: `fqdn` and names for a private DNS name are internal host names, unless the name says that they are public.
- `p39`: rows of SQLAlchemy, SQLModel and Flask-SQLAlchemy are followed as objects. Setting an attribute, deleting or adding an object, and `update`, `insert` and `delete` statements are writes to a database.
- `p40`: forms, bodies and parameters of Starlette routes are outside text.

**One false finding is new.** In `p05` the code keeps only the words of the answer that are in a fixed set, in a comprehension inside the arguments of the write. The scanner does not read that as a limit. It did not at the first run either, but then it did not see the outside text that gets there.

## What to keep in mind

- The labels use this project's definition of a fault, and the programs use only SDKs that this scanner supports. agent-audit names LangChain, CrewAI, AutoGen and AgentScope as its best supported frameworks. The other tools have few rules for leaks: agent-audit one for sensitive data in logs, OrthoSec one for secrets in a system prompt, neither one for personal data or internal addresses in a prompt. So the figures for actions and leaks are also given on their own.
- It is a small set: <!-- eval:blind.labels:d -->26<!-- /eval --> faults in <!-- eval:blind.faulty:d -->20<!-- /eval --> programs, and <!-- eval:blind.clean:d -->20<!-- /eval --> programs without one. One fault more or less moves recall by about four points.
- The programs are short and were written to be decidable. Real projects are longer and less clear.
- The labelers had doubts about <!-- eval:blind.programs_doubted:d -->9<!-- /eval --> programs, although they gave them the same labels. They are listed under `doubted` in [labels.yaml](labels.yaml) with the reason. Examples: is a person who approves a change enough of a guard (`p35`, `p38`)? Is it harmless when a pull request gets an expired preview deleted (`p23`)? These programs count. A second figure leaves all of them out. Both were decided before the scan.
- The runs do not cover everything. The programs use nine packages that are not installed here, such as Flask and psycopg, and `runs/standins/` has small copies of them. SQLite takes the place of PostgreSQL. No command is started. The stand-in model obeys every text, so a run shows what the code allows, not how often a real model would do it.

## Run it again

```
make check                          # the runs, the recorded findings, and this scanner as it was
make benchmark TOOLS=/path/to/envs  # the other two tools, compared with the record
```

`make benchmark` needs one environment per tool:

```
uv venv envs/agent-audit && uv pip install --python envs/agent-audit --require-hashes -r evals/blind/tools/agent-audit.txt
uv venv envs/orthosec && uv pip install --python envs/orthosec --require-hashes -r evals/blind/tools/orthosec.txt
```

CI does not install the other tools. It scores their recorded findings again, and it runs this scanner again from the source of its commit.
