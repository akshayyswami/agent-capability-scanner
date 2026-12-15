# Blind set and benchmark

<!-- eval:blind.programs:d -->40<!-- /eval --> small agent programs that no rule was written for, scanned once by three tools. The 20 sample apps in `evals/fixtures/` cannot say how the scanner does on unseen code, because its rules were written with them in view. This set was made to say that.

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

## What to keep in mind

- The labels use this project's definition of a fault, and the programs use only SDKs that this scanner supports. agent-audit names LangChain, CrewAI, AutoGen and AgentScope as its best supported frameworks. Neither tool describes rules for personal data, internal host names or addresses, so the figures for actions and leaks are also given on their own.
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
