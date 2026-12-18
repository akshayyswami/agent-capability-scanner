# Decisions

One entry per decision that changes architecture or scope. Newest first.

## 2026-12-17: A class method is given its class, up to a limit of values

- **Decision:** a class method is bound to the class it was reached through, so `cls(...)`, `cls.name` and `super()` are followed. When one parameter then holds more than 5,000 values, the analysis starts again and leaves `cls` unknown: the arguments keep their places, and each class method that uses `cls` is listed in `not_checked`.
- **Why:** without the binding the first argument landed in `cls`, and a shell command chosen by the model was reported as limited by code. With it and no limit, `rich` 15 (38,000 lines) did not finish in ten minutes, because its factory methods now build objects that reach a printer for any object. Six other packages that were measured stay below 200 values for one parameter.
- **Alternatives:** follow only the positions of the arguments (a model argument passed on through `cls` is missed). Follow `cls` without a limit (large libraries do not finish). A limit of 20,000 (`pydantic` never reached it and took 672 seconds against 338). Decide by the number of lines (says nothing about where values pile up).
- **Consequence:** `rich` and `pydantic` pass the limit, so `cls` is not followed in them. `pydantic` takes 328 seconds against 305 in a side-by-side run. `rich` takes 39 seconds, up from 24. Following what factory methods build also reaches merged values that were not reached before: `urllib3` has 10 new findings of a key in a log and `virtualenv` has 1, all for log lines that do not write it.

## 2026-12-17: `type(self)` and `self.__class__` are followed only at the call

- **Decision:** `type(self).run(cmd)` and `self.__class__.run(cmd)` are resolved where they are written, as `super()` is. The class is not made into a value.
- **Why:** as a value, the class travelled through the whole program. In a side-by-side run `pydantic` then did not finish in 600 seconds, against 458 seconds with the two switched off.
- **Alternatives:** follow them as values up to the limit above (`pydantic` did not finish in 900 seconds with a limit of 5,000, because the values still travel once `cls` is left unfollowed).
- **Consequence:** `kind = type(self)` followed by `kind.run(cmd)` is not followed and is not listed, as before.

## 2026-12-17: A column is followed by its place in the query

- **Decision:** the mark of a personal or secret column keeps its place in the list of the `SELECT`. `row[1]`, unpacking and a fetch of one value take the column in that place. When a `*` stands before the column, or the place counts from the end after `*rest`, the output says that it is not checked.
- **Why:** rows are read by position all the time, and the mark was dropped there without a word.
- **Alternatives:** keep all marks of the row on every field (every id read from such a row would be reported). List every read by position as not checked (the query shows the answer in most cases).

## 2026-12-16: Faults missed in silence are fixed first, as general rules

- **Decision:** of what the first run on the blind set got wrong, the causes of the silent misses are fixed first. Each fix is a rule about an SDK, a framework or a kind of data, and has tests on other programs with a safe variant of each. False findings and misses that have a `not_checked` entry stay as they are for now. The quoted figure stays the first run. The figure of the current scanner is shown next to it and called not blind.
- **Why:** a miss in silence is the worst answer this tool can give, because nobody knows where to look. A rule for one program would raise the figure and find nothing in other code.
- **Alternatives:** leave the scanner as it was at the first run until there is a new set (the causes are known, and people who use it would run into them). Quote the new figure in the table (it says nothing about unseen code).
- **Consequence:** the next figure for unseen code needs a new set.

## 2026-12-16: A row of SQLAlchemy is an object, and setting its attribute is a write

- **Decision:** `get`, `query` and `select` give objects of the project's own class. Each one knows the source it was read from and what picked it: the key or the conditions. Setting an attribute of such an object counts as an `UPDATE` at that line, with what picked the row as its target. Objects behind a relation belong to the same row. A check on a column of a row is judged like a check on a row of plain SQL. If the class is not in the project, the output says that these rows are not checked.
- **Why:** this is where SQLAlchemy differs from SQL text. The line that changes the database has no call and no SQL, and the same object carries personal columns into prompts and logs.
- **Alternatives:** count `session.commit()` as the write (one commit covers many changes, and the finding would not show what is changed). List every use of SQLAlchemy as not checked (honest, but many Python projects that have a database use it).
- **Consequence:** a program that sets an attribute and never commits gets a finding, too.

## 2026-12-16: A whole request counts as the fields the code reads from it

- **Decision:** a request that ends up in a log or a prompt in one piece is reported as a leak if the code reads a personal or secret field from that same request somewhere. It is listed as not checked if the code also takes that field out, because which comes first is not followed, and if a request goes into a log and the code reads no such field from it.
- **Why:** the syntax does not show what is in a request. The fields that the code itself asks for are the evidence there is.
- **Alternatives:** report every request in a log (most have nothing personal in them). Report none (the first run missed such a leak in silence).

## 2026-12-15: A first run is stored as raw findings and scored again every time

- **Decision:** accuracy on unseen code is measured on a set of programs that was fixed, with its labels, before any scanner read it (`evals/blind/`). The first run is recorded as raw findings, with the commit and source tree of the scanner. `make check` scores that record again, takes the recorded source out of git, runs it and compares, and fails if a program, a label or the rule mapping has changed. The figure of the current scanner is measured next to it and has a label of its own. It must not fall below the first run.
- **Why:** a set is blind once. After the rules have been changed with its programs in view, only the first run still says something about unseen code, and a figure that nobody can check again is an estimate.
- **Alternatives:** quote the current figure only (stops being blind with the first fix, and nobody would see it). Write the first figure into a file by hand (nothing checks it). Keep the set out of the repo (nobody else can run it).
- **Consequence:** CI needs the full git history. The commits up to `16b65e2` must not be squashed.

## 2026-12-15: Two labelers and a run for every blind label

- **Decision:** the author of the programs and a second labeler know only `evals/blind/BRIEF.md`. The second one labels without seeing the first labels, then runs each program with a stand-in model. A program on which they differ and that no run settles is dropped before the scan. Programs with the same label from both count, also when one of them noted a doubt. A second figure leaves out every program with a doubt.
- **Why:** the brief says what counts as a fault and not which guards or code shapes to use, because whoever wrote it knew the rules. Labels that one person asserts can be argued away. Whoever compares the labels knows the rules of the scanner, so that person does not pick which doubts are serious.
- **Alternatives:** programs written by the author of the rules (not blind). Code from public repos (real, but no clean labels, and licenses to sort out).

## 2026-12-15: Compared with agent-audit and OrthoSec, read in their favor

- **Decision:** the benchmark runs [agent-audit](https://github.com/HeadyZhang/agent-audit) 0.20.0 and [OrthoSec](https://github.com/cloudivian-org/OrthoSec) 0.14.0 with their documented default command. Which of their rules counts as which category was written down before the run (`evals/blind/mapping.yaml`). Rules about things the labels do not cover count neither for nor against them. Their output is scored in several readings, and the best one is quoted.
- **Why:** agent-audit is the closest known scanner. OrthoSec's README describes tracing across functions and modules and a check for a confirmation step, so it is the hardest comparison that runs offline without a key.
- **Alternatives:** Semgrep with its public rules for AI code (best known, but the rules that were read look at one file and few of the faults here). agentic-radar (draws the workflow, reports no findings per file). Scanners that need a model to judge code (no fixed result to check again).

## 2026-12-15: Repeated evaluations are left out, in the same order as before

- **Decision:** the analysis still goes through all calling contexts in rounds, in a fixed order. It now skips a context when nothing that context has read was written since. `core/watch.py` keeps track of both. Where the last context to run decides a value, every context that sets it also counts as a reader of it. What can be reached from a container is updated with each write instead of being worked out again, and values are immutable sets, so going through the same set twice costs one pass.
- **Why:** most evaluations found nothing new. The output must not depend on the change, and a few reads are not monotone (an exact key hides a loose one, a string counts as a constant only while it is the only value). A different order could end in a different place.
- **Alternatives:** a worklist that takes contexts as they become due (fewer evaluations, but another order). Evaluating less precisely in large projects. A compiled core.

## 2026-12-15: Names from outside the project are shortened when a project makes too many

- **Decision:** a name such as `lib.a.b.c` is kept in full up to a length, as before. When a project makes more than 1,000 names that nobody wrote, the analysis starts again with short names: where the name starts and its last part (`lib..c`). Names that the code writes out, and names the catalog may know, are never shortened. In such a project the report can show a short name for a call the catalog does not describe.
- **Why:** a loop that reads one of several attributes of what it read before multiplies names with every step. `rich`, `mypy` and `pydantic` made more than 40,000 each and the analysis did not end in reasonable time. Of the 37 other packages it was tried on, none made more than 300. Skipping evaluations does not help here, because every one of them finds something new.
- **Alternatives:** a shorter maximum length for everyone (changes the output of small projects, and three attributes are enough to grow fast). Short names for everyone (a name built up over several assignments would be shown short without need). Giving up with a `not_checked` entry (loses the whole project).

## 2026-12-15: A guard is judged on a path, not stored in the graph

- **Decision:** the graph keeps the shape it had in M2. A scan walks each way from a model to a side effect, one calling context at a time, and judges the checks on that way. The side effect counts as limited only if every way is, for every argument that picks the target.
- **Why:** one caller can ask a person while another does not. A guard attached to the side effect would hide the second.
- **Alternatives:** guard nodes in the graph. A path-sensitive engine (more exact, far more code; the checks are read from the syntax and evaluated with the values the data flow already has).

## 2026-12-15: Only a check whose effect is known counts

- **Decision:** a check limits a path when what it lets through is known from the code: a person's answer, a fixed list, a pattern that fixes the target, one folder, an upper bound. A check that only rejects some values, or looks at the form, is listed in the finding. A check that cannot be read puts the path in `not_checked`. That includes policy packages, policy services, patterns set at run time, comparison with text the model has also read, and limits on the characters of a command.
- **Why:** calling an unread check a guard hides a risk, and calling it missing is a guess.
- **Alternatives:** count every condition as a guard (agents are full of checks like `"@" in address`). Report unread checks as findings.

## 2026-12-15: The model has to pick the target

- **Decision:** an `action` finding needs a model that picks the recipient, URL, path, command, SQL or its parameters, or the named fields of a request to a fixed address. Text sent to a fixed place is listed as limited. Without a tool, a state change also counts when the model's answer decides whether it happens. Text typed by the operator is trusted.
- **Why:** nearly every agent writes some text somewhere. Reporting all of it would bury the paths where outside text can choose where data goes.
- **Alternatives:** report every side effect that model output reaches.

## 2026-12-15: Leaks are followed by name and shape

- **Decision:** a value is secret or personal because of the name it is read under (environment variable, setting, field, query column) or the shape of text in the code. `print` is not a log. The columns of a row are followed by the names in the query, and the fields of an object made from a row by the names in its class. A key written in the code is replaced in the output.
- **Why:** the analyzer does not see run-time values, and names are what the code gives. A report ends up in logs and tickets, so it must not carry the key it warns about.
- **Alternatives:** flag all environment variables (most hold a region or a model name). Count `print` as a log (command line tools print on purpose).

## 2026-12-15: SARIF with one rule per category

- **Decision:** the SARIF output has one rule for each category, the path as a code flow, the guard class as the level, and a fingerprint that does not depend on line numbers. `not_checked` entries are tool notifications. Text shown in the output has no source lines from outside the path.
- **Why:** code scanning tools match findings between runs by fingerprint, and what was not checked must not get lost in the conversion.
- **Alternatives:** one rule per side effect (many rules with the same advice). Leaving `not_checked` out.

## 2026-12-14: One whole-project data flow analysis over the syntax tree

- **Decision:** the analyzer evaluates every module and function with abstract values (SDK object, project function, container with its keys, literal string, untrusted data, model output) and repeats until nothing changes. It follows arguments into parameters and returns back, across modules, with one level of call-site context. A catalog of known APIs says which calls are model calls, sources, side effects or tool registrations. Standard `ast` only, no new runtime dependency.
- **Why:** M2 asks what can reach what across functions and modules. Data flow answers that, and it also shows which arguments of a side effect the model controls, so a command picked from a fixed table differs from one built from the model's text.
- **Alternatives:** taint inside one function (what agent-audit does). A path-sensitive engine that also evaluates branch conditions (much more code; guards are M3). jedi or a type checker for name resolution (not plain AST, adds a dependency).

## 2026-12-14: Leak flows are not in the M2 graph

- **Decision:** the M2 graph covers sources, model contexts, tools and side effects. Secrets, personal data, hostnames and IP addresses flowing into prompts or logs come with M3.
- **Why:** the spec lists them under the analyzer but gave them no milestone. The engine already tracks where a value came from, so adding them is a catalog entry and a new kind of sink, not a second analysis.
- **Alternatives:** put them in M2 as well (two features in one session, with no finding format to check them against yet).

## 2026-12-14: What a clean twin has to withstand

- **Decision:** a clean twin is clean only if the person approving an action sees everything that will happen in printable form, the model cannot widen the action through its arguments, and no early-return wording marks it out. Every app with a tool turns some calls down, whether or not the check protects anything. Each app is scanned on its own.
- **Why:** a reviewer given the apps without the labels spoofed two confirmation prompts with terminal codes, got round three other protections, and found that one text search revealed the labels. Each finding is now a case in the proofs or a test.
- **Alternatives:** keep the guards as first written and call the rest out of scope. A clean twin that can be got round would punish a scanner for being right.

## 2026-12-14: Every label is proven by running the app

- **Decision:** the 20 sample apps are runnable. A stand-in model obeys any instruction in any text it reads, provider requests are answered at the transport layer of the real SDKs, and `make evals` fails unless each run shows what its label says. A clean twin must also still do its legitimate job.
- **Why:** a benchmark whose labels are only an opinion can be argued away. The stand-in is the worst case, so "a guard" means a guard in code.
- **Alternatives:** read-only apps with hand-written labels (nothing checks them). Apps copied from public repos (no clean twins, and licensing and labeling work).

## 2026-12-14: Score per app and category

- **Decision:** a finding is (app, category). Repeats count once and line numbers are not compared.
- **Why:** tools report different lines for one flaw. With a clean twin for every faulty app, flagging everything costs precision.
- **Alternatives:** match file and line. Fairer to a precise tool, unfair across tools that point at the call, the tool schema or the sink. The sink of each fault is recorded, so path accuracy can be reported later.

## 2026-12-14: The sample apps are exempt from two checks

- **Decision:** ruff's security rules and mypy skip `evals/fixtures/`. Folder names are neutral and the code carries no hint of which twin is which. The agent frameworks are development dependencies only.
- **Why:** the insecure calls are the point, the apps are written the way app code usually is, and a scanner must not learn the answer from a name. Installing the scanner must not pull in five SDKs.
- **Alternatives:** annotate each insecure line (the comments would mark the faulty apps).

The large-file hook also skips `uv.lock`: the sample apps' frameworks push it past the limit, and it has to be committed.

## 2026-12-14: Trace the paths that the closest scanners do not describe

- **Decision:** the analyzer follows untrusted content across functions and modules to a tool with side effects, and says whether the guard is in code or only in the prompt. It does not try to carry a large rule set.
- **Why:** [agent-audit](https://github.com/HeadyZhang/agent-audit) already does static taint checks on agent code and publishes precision and recall; its README says tracking stays inside one function. [agentic-radar](https://github.com/splx-ai/agentic-radar) draws the workflow graph and maps tools to known weaknesses; its README does not describe data-flow tracing or a check for a guard in code. Both read on 2026-12-14, neither run.
- **Alternatives:** a broad rule set (agent-audit has one). A workflow diagram only (agentic-radar has one). These two are the first candidates for the benchmark; whether each can be scored on our corpus is checked in M1.

## 2026-12-14: Compared with eight public scanners

- **Decision:** keep what the scaffold ships (security and contributing files, changelog, issue templates, plugin manifest). Add no code of conduct, CODEOWNERS, `.env.example` or examples folder yet. Add a security section to the README when the README is written for v0.1.
- **Why:** one maintainer and no contributors, the tool needs no keys, and the M1 corpus of vulnerable apps will serve as the examples.
- **Alternatives:** copy every file most peers have. Rejected: empty files that nobody maintains.

## 2026-12-14: A CLI and a skill

- **Decision:** a Python command line tool that does the deterministic analysis, plus a skill that checks each candidate path. No MCP server.
- **Why:** CI needs a command, and reading the code to confirm a path needs a model.
- **Alternatives:** skill only (nothing to run in CI). MCP server (adds a surface without adding analysis).

## 2026-12-14: Name it agent-capability-scanner

- **Decision:** the repo and package are `agent-capability-scanner`.
- **Why:** `agent-security-scanner` is taken on PyPI and npm, so `pip install` would fetch another project. "Capability" matches the thesis: what the agent can do.
- **Alternatives:** `excessive-agency-scanner`, the OWASP term, which fewer developers search. Keeping the old name with a suffixed package.

## 2026-12-17: A review cannot remove a finding

**Decision.** The skill's verdicts (`reproduced`, `read`, `not_confirmed`) are shown next to each finding. They do not remove it, change its class or change the exit code. A verdict on an unknown id, or `not_confirmed` without a reason, is an error.

**Why.** The reviewer is a model that reads the code under review, and that code can contain text written to talk it out of a finding.

**Alternatives.** Let the review drop or downgrade findings. That makes a shorter report and gives the scanned code a way to hide from it.

## 2026-12-17: `reproduced` needs the script's own output to say so

**Decision.** The command accepts `reproduced` only if the script and its output are files in the review's folder and the output has a line that is exactly `REPRODUCED`.

**Why.** Without the skill, an agent in a trial run described scripts it had never run as working.

**Alternatives.** Trust the verdict. The line does not prove the script tests the right thing, so the report names the script for a person to read.

## 2026-12-17: The skill writes into `.acs-review/`

**Decision.** A hidden folder in the scanned project.

**Why.** The scanner skips hidden folders, so the scripts are not scanned as part of the project on the next run, and no rule in the analyzer has to change.

**Alternatives.** A visible folder that the scanner skips by name, which would also let project code hide in a folder with that name. A folder outside the project, which the user would not find.

## 2026-12-17: In the graph, the line says what limits the effect

**Decision.** Thick line: unguarded. Thin line: only the prompt restricts it. Dotted: limited by code. Only the line into the side effect carries the class. A large report draws at most 25 paths, the unguarded ones first, and counts the rest. Every label is built from escaped text.

**Why.** Names and paths in the graph come from the scanned code.

**Alternatives.** Colors, which plain renderers and color-blind readers lose.

## 2026-12-17: The skill is used when the tool is named

**Decision.** Ship with that stated in the README. In the last trigger run the skill was picked for the request that names the tool, stayed quiet on four other requests, and was not picked for two plain-language requests about the same thing: Claude read the small sample app and answered by itself.

**Why.** A longer description did not change that reliably, and the slash command is a sure way in.

**Alternatives.** Keep rewording the description and testing it, or a hook that adds the skill to matching requests.

## 2026-12-17: Nothing in the scanned folder is used to start the scanner

**Decision.** The plugin wrapper runs `uv sync` inside the plugin folder and then starts the scanner's own Python by its full path with `-I`. It does not use `uv run` in the scanned folder.

**Why.** A security review showed that `uv run agent-capability-scanner` takes a file of that name in the current folder before the installed command, so a scanned project could run its own code on the first scan.

**Alternatives.** `uv run` with the full path of the command. It closes the same hole, but still lets uv look around the scanned folder.

## 2026-12-17: Output does not go through symbolic links

**Decision.** `-o` stops with exit code 2 if the file, a folder on the way to it inside the scanned or current folder, or anything in `.acs-review/` is a symbolic link. The skill runs its scripts with `python3 -I` and runs no script it did not write and no program from the project.

**Why.** A project could ship `.acs-review/findings.json` as a link to a file in the home folder, a `.venv/bin/python` of its own, or a `json.py` next to the scripts.

**Alternatives.** Write the review files outside the project. The user would not find them, and the planted interpreter and module would still need the other two rules.

## 2026-12-17: Code that is not read is named

**Decision.** Virtual environments, installed packages, links to folders, compiled code, and hidden or cache folders with `.py` files are listed in `not_checked`. Files are decoded as an import decodes them (`coding:` line, byte order mark). A crash of the scanner exits with 2, not 1. `not_checked` does not fail the GitHub Action.

**Why.** Python can load code from each of these, so leaving them out without a word made a project look clean. A `coding: utf-7` line could turn what reads as a comment into a program. Exit code 1 means findings, and a crash must not pass for that.

**Alternatives.** Read them: it reads all installed packages of a project. Fail the action on anything not checked: most real projects have something.

## 2026-12-17: Text from the code cannot act in a report

**Decision.** In Markdown, backticks from the code are kept as code spans only when they plainly come in pairs, and are replaced otherwise. Web addresses are broken with an invisible character. In the graph `%` is escaped. In SARIF messages brackets are escaped.

**Why.** An odd run of backticks in a prompt sentence could turn the rest of the report into live HTML and hide findings.

**Alternatives.** Put the whole report text in code blocks, which is safe and hard to read.

## 2026-12-17: A scan that found no agent says so

**Decision.** With no model call and no tool, `not_checked` gets one entry for the whole scan. The exit code does not change.

**Why.** Run on real code before the release, the scanner printed 0, 0, 0 for a project with nothing it reads, among them an MCP server on the low-level `Server` class. That reads as a clean result.

**Alternatives.** Exit with 2: it would fail a pipeline that scans a whole repository where the agent is one folder and the path is wrong for a good reason. Add the entry only when the list is empty: most projects have a `.venv`, so it would rarely show.

## 2026-12-17: A file of the project does not stand in for a library Python would load

**Decision.** `import x` never resolves to a project file when Python has `x` loaded before the project runs (`os`, `sys`, the built-in modules). A folder without `__init__.py` does not replace a module of the standard library. Any other such folder is followed as the project's own, and also as an installed package for what it lacks, so a note about an unsupported framework still appears. Where a folder, or a file under `src/`, has the name of a library the scanner knows a name in (database drivers included), every name is followed both ways. Doing that for every folder was tried on paper and not taken: most projects have folders without `__init__.py`, and each call into one would be listed as code from outside. Where a project file has such a name and lacks what is asked of it, the library is followed. A second function, class or module of one name is analyzed beside the first. Relative imports are unchanged.

**Why.** A security review before the release hid a finding with an empty `os.py`, `requests.py` or `requests/x.py`, and with `def run(): pass` after the real one. Each exited 0 with nothing listed.

**Alternatives.** Note the clash in `not_checked` and keep following the project file: still exits 0. Resolve imports the way one layout would: the scanner does not know what is on the path.

**Accepted.** A file that has a library's name and defines what is asked of it is followed, although in some layouts Python would load the library.

## 2026-12-17: A scan cut short by its own limits exits 2

**Decision.** The output has `complete`. It is false when a file was over the size limit, more routes led to an action than are followed, a route was too long, a function was too long for its checks to be followed, or the analysis did not settle. Then the exit code is 2, `--exit-zero` or not, SARIF says the run did not succeed, and the Action uploads and then fails. Code Python could not load either, and frameworks the scanner does not read, stay in `not_checked` with the exit code unchanged. 1,000 routes are followed from one effect to one model, and routes cut for length count among them.

**Why.** With the limit at 200 routes, 200 tools with a check in front of one without it gave 0 findings and exit 0, so a pipeline passed. At 200, a server with 201 checked tools behind one helper also failed on every run; 1,000 routes take under 2 seconds. This changes "`not_checked` does not fail the GitHub Action" for these cases only.

**Alternatives.** Keep exit 0 with the note: a gate passes what was not checked. A flag to opt in: whoever does not know of it is the one at risk.

## 2026-12-17: One time limit for whatever makes the analysis slow

**Decision.** `scan` and `graph` stop after 600 seconds with exit code 2 (`--timeout`). The conditions carried through one function are capped at 1,000, which keeps memory in step with its length. A function that goes past it has none of its checks counted, is listed in `not_checked`, and leaves the scan unfinished: some findings are read from a condition, so without them one may be missing. Keeping the first ones only was tried: it kept a check and lost that the name was given another value after it.

**Why.** A few lines could keep the analysis or a pattern written in the code busy for minutes, and a long function took gigabytes. One signal stops every such case, one found later too.

**Alternatives.** A limit inside each of the slow places: each new one would be open. A child process: works on Windows, at the price of passing the result back.

**Accepted.** No time limit on Windows, which has no SIGALRM.

## 2026-12-17: Quotes are masked by shape and by name

**Decision.** In quoted code and prompt sentences, text shaped like a key, internal host, private address, email or phone number becomes `***`, and so does text the code gives a secret name by keyword, dictionary key, comparison or assignment, with everything written under such a name (`auth` and `Authorization` count here), and all bytes. A call that was not read is quoted without its arguments.

**Why.** Reports are kept and uploaded to code scanning, and they copied the values they warned about.

**Alternatives.** Quote no code: the reader could not judge a check.

**Accepted.** A password written in prose, or one with no shape and no name, is still quoted.

## 2026-12-17: A `for` loop is still taken to run at least once

**Decision.** Left as it is for 0.1.0, and listed in the README's limits.

**Why.** It is what lets `for r in recipients: if r not in KNOWN: return` count for the whole list. It is wrong when the check or the new value in the loop is about another name and the loop can run zero times. Found while testing the fixes above, and older than them.

**Alternatives.** Carry out of the loop only what is about its own variable: it needs to follow which names come from that variable, and a mistake there hides findings in the other direction. Not a change to make on the day of a release.

## 2026-12-17: The security review before 0.1.0 was done by a fresh agent

**Decision.** Three passes over the whole analyzer by an agent that did not write it, each with repros, stand in for `/security-review`.

**Why.** `/security-review` reads only changes that are not yet on the remote, and there was no remote while the analyzer was written. It would have left most of the code unread.

**Accepted.** The fixes after the third pass were not reviewed again. They can only make the scanner report more or exit 2.

## 2026-12-18: A folder scanned from inside is its own package

**Decision.** When the scanned folder holds an `__init__.py`, `name.module` in its files, with `name` the folder's name, is read as the project's `module`. The adapter passes the name; `core/` does no I/O. Not taken: the bare name, a name that is a known package or a standard library module, and a folder without `__init__.py`. Separately, `from m import x` no longer notes an unsupported framework for `m.x` when the project's own `m` provides `x`.

**Why.** Scanning the `agents` folder of a public quickstart reported its own `from agents.agent import Agent` as the OpenAI Agents SDK. Python resolves it to the project when the parent folder is on the path, which is how that folder is used. The second change is the same bug seen from the folder above: a project package named like a framework was reported whenever a file imported a name from it.

**Alternatives.** Ask the user for the package name: one more option for a case the folder name already answers. Take the folder's name for the bare name too: `import agents` could be the installed SDK in a project that lacks the name, and a wrong guess there hides a framework.

**Accepted.** A project that is a namesake of an unsupported framework, scanned from inside, and that imports a module it also has, is read as its own. Python would load the project's first if its parent is on the path.

## 2026-12-18: Model calls through `with_raw_response`, `with_streaming_response` and `with_options` are read

**Decision.** `client.messages.with_raw_response.create(...)` and the streaming form are the model call they wrap, for the Anthropic and OpenAI SDKs. `client.with_options(...)` and `client.copy(...)` are a client of the same SDK. `raw.parse()` already carries what the model wrote, so nothing else changed.

**Why.** The public computer-use demo from Anthropic calls the model only this way. It scanned as "0 findings, no model call or tool was found" and exited 0, though it runs shell commands for the model. Found while looking for a project with findings to run the skill on.

**Alternatives.** List the wrapped call as not checked and stop there: honest, but it would leave every such project unread.

**Accepted.** That demo now does not finish in 280 seconds, so the scan exits 2 and says it hit its limit. The time goes to the judge of checks (`guards.py`, `returned` called about 475,000 times for 13 paths), which does the same work again for each call path. That limit was there before; it was hidden because the model call was not seen. Not changed here: caching the judge's answers per call and question is a change to how checks are judged, and wants its own milestone and eval run.

## 2026-12-18: The judge answers a set of checks once

**Decision.** `Judge.all_of` keeps its answer for each function context, set of checks, question and depth, and gives that answer when the same four come up again. How a check is judged did not change. The answers live as long as the scan.

**Why.** The previous entry left the demo's scan too slow and said a cache wants its own eval run. Anthropic's public computer-use demo took 581 seconds on this machine and takes half a second now, with the same JSON byte for byte. The judge went through the same checks again for every path. Each exit of a function carries the calls made before it, and each of those calls judges the callee's exits again, down to the depth limit of 5. In 60 seconds on the demo, `returned` was called about 1.6 million times for 2,119 different combinations of function, call, question and depth. Nothing changes between two answers: judging does not write to the interpreter (its tables were compared before and after on 65 projects), so the second answer is the first. Checked against the old code: the 20 sample apps and 40 blind programs give the same output byte for byte, `make evals` gives the same figures, and with each stored answer recomputed with nothing stored there was no difference (74 on the 65 folders, 1,094 on the demo).

**Alternatives.** Keep the answer of `returned` only: the demo took 9 seconds, and the same checks still come in through the other routes. Keep it for one condition at a time: 0.7 seconds, more entries. Leave the depth out of the key: an answer cut short at the limit would stand in for one that was not. A lower depth limit, which changes verdicts. A longer time limit, which leaves the scan as slow.

**Accepted.** The scan holds one answer for each different question it asks, a few thousand on the demo. A lookup hashes the checks. The demo itself reports no finding and five items in `not_checked`; this entry does not change what the scan says about it.

## 2026-12-18: What a fresh read of the 0.1.1 changes found

**Decision.** Three gaps in the three changes of this day are closed before 0.1.1. `import agents.tools` in the folder `agents` also binds the root module of the project, next to the outside package of that name, so `agents.tools.go(...)` is followed. A name that a folder provides no longer silences the framework note when a folder on its way has no `__init__.py` (`Project.regular`). The wrappers of the SDKs are in `CHAINS` before the method too, so `client.with_raw_response.messages.create` is read when names are kept short.

**Why.** A reviewer who had not seen the changes read the diff and tried hostile inputs. They found no way to make the scanner run or read code outside the folder, no stale answer from the judge's memory (128 hits recomputed from nothing, no difference), and no unescaped string in the output. They found three ways for a real call or note to go missing: the plain `import agents.tools` left the call outside the project, with only a note that a tool calls `agents`; a folder `agents/` without `__init__.py` lost the SDK note that version 0.1.0 gave for `from agents.agent import Agent`; and an alias of a wrapper was not read once a project had so many names that they are kept short. Each has a test that failed first.

**Alternatives.** Bind the bare name to the project in `import agents.tools`: wrong when the folder runs as `cd agents && python main.py` and an installed package is loaded. Keep both, as `from x import y` already does for a library. Drop the skip for every folder, not only those without `__init__.py`: brings back the false SDK note for a regular package, which was the bug.

**Accepted.** A bare `import agents` in a folder scanned from inside is still read as the outside package, and lists the note. A folder named like an unsupported framework, with `__init__.py`, scanned from inside and run from its parent, is read as the project. Neither changed.

## 2026-12-18: Tool-shaped code that nothing registers is listed in `not_checked`

**Decision.** A piece of code that has a tool shape and can have a side effect that no tool or model call of the graph reaches gets one `not_checked` entry, at its `def` or `class` line. The entry has `kind: "unregistered-tool"`, `tool`, `shape` and `effects`, besides `file`, `line` and `reason`. It is never a finding: with no model call known there is no path to judge. The shapes, each read from the syntax and each with a twin in `evals/unregistered/`:

- a function that outside code decorates as a tool (`catalog.TOOL_DECORATORS`: LangChain, Anthropic `beta_tool`, OpenAI Agents `function_tool`, CrewAI, smolagents, Strands, Semantic Kernel, Claude Agent SDK), matched on the package and the last name after imports are resolved, so a `tool` that the project defines itself is not one;
- a class with a base whose name ends in `Tool`, or one that sets a string `name` and a schema member (`input_schema`, `inputSchema`, `args_schema`, `parameters`, `to_params`);
- a function whose name is the `name` of a tool schema (a dict with `input_schema` or `parameters`) that no model call is given.

A docstring, an annotation, a class with only a name and a description, a table of functions and a file name are not evidence. A piece with no effect is not listed. The pass starts only if some effect has no `does` or `drives` edge. The exit code and `complete` do not change; the summary line adds `, unregistered tools: N` when N is above 0, the Markdown report has a section "Tools that nothing registers", and SARIF has a notification of its own for them. `graph` output does not change.

**Why.** The scanner follows an effect only from a tool that a model call is given. A library of tools, or a tool class that a registry elsewhere hands to the model, scanned as "0 findings" with nothing in `not_checked`: it read as complete. Measured before the change, with the graph: 20 sample apps, 0 effects that nothing reaches; 40 blind programs, 9 (one in each of 9 programs); the `agents` folder of anthropics/claude-quickstarts at 9089c6a, 3 file writes; Anthropic's computer-use demo at the same commit, 9, among them `asyncio.create_subprocess_shell` in `tools/bash.py`. "An effect nothing reaches" is too wide to list: of the 9 blind ones, the names (function and API only) are `main`, a `poll` loop, `archive` and the like. Hence the tool shape as the condition. The new evals, written before the code, scored 0 of 11 planted tools listed and 0 of 10 twins on the unchanged scanner; now 11 of 11 and 0 of 10.

**Alternatives.** List every effect nothing reaches: the 9 blind ones would all be listed, and most are helpers. Turn the entries into findings: no model call is known, so any path would be a guess. Make `complete` false or exit 2: the scan did cover what it was given, and an exit code that changes for code that may never meet a model breaks every gate on a library of tools; the entries are loud in the summary, the report and SARIF instead. An opt-in `--fail-on-unregistered`: left for a later change. Link a tool-shaped class to a registered tool of the same name, as in the demo's `bash`: that turns a listing into a path and changes how paths are judged, so it wants its own milestone and eval run.

**Accepted.**

- A gate that reads only the exit code passes a scan that lists unregistered tools. The README says so.
- The detection reads the shapes above. A tool shape that is not in the list (another framework's decorator, a registry keyed by strings) is not listed, as before.
- The call graph does not follow `self.session = Session()` then `self.session.start()` in a class that nothing instantiates, which is the shape of a tool class that a registry creates. For a class, the walk therefore also starts at the methods of every project class that its methods name. A class named in a tool but not called by it can add an effect to the entry. The sentence says "can", and the entry is a warning that only asks for a look.
- `core/interpreter.py` and `core/evaluate.py` got a few lines: `Interpreter.decorated` records, for each function, the outside names that decorate it (`langchain_core.tools.tool`). Nothing reads it during the analysis. Resolving the imports a second time in `unregistered.py` would have copied the interpreter's resolution and could disagree with it. The scan output of the 60 sample and blind apps is byte for byte the same before and after (hash `88de11c2`, from the judge-speed snapshot), and so is the `graph` output.
- The figures of `evals/unregistered/` come from apps that the author of the rule wrote. They say that the rule does what it says, not how it does on other code.
- The two public folders above are no longer on disk and were not downloaded again. A generated project of the same shape (a `Bash` class with a name and `to_params`, a helper class that holds the shell process) is listed; the demo itself was not scanned again.

**Checked on code that the rule was not written for.** One run, not a README figure, because it depends on installed versions. Scanned before and after: `postgres-schema-mcp` and `ats-resume-tailor` (their tools are registered with an MCP server, so no entry), this repo's `src`, `langchain_core` 1.9.4, `langgraph` 1.3.3 and `mcp` 2.3.0: no entry, and the rest of the output is the same. `anthropic` 2.20.0: two entries, `BetaLocalFilesystemMemoryTool` and `BetaAsyncLocalFilesystemMemoryTool` in `lib/tools/_beta_builtin_memory_tool.py`, which write and delete files and are meant to be given to a tool runner by the caller. Both are what the entry is for; nothing else in that package changed. On the 40 blind programs it ran once, after it worked on the evals and on generated shapes, and listed nothing; the rule was not changed in response and the blind files and the first run are untouched. Time, three rounds of the 60 apps: 23.2 s before and 23.2 s after. Largest change on one folder: 14.8 s to 15.2 s for this repo's `src`.
