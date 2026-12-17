# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Project scaffold.
- `agent-capability-scanner scan PATH --format markdown`: a report with a Mermaid graph of the paths, the steps of each, what is limited by code and what was not checked. `--review FILE` shows the verdicts of a review.
- A skill that checks each finding by reading the path, writes a reproduction script with a stand-in model, asks before running it, and writes the report. A review cannot remove a finding, and `reproduced` needs the script's output to say so.
- A Claude Code plugin with a wrapper that runs the command with uv and reads no configuration from the scanned folder, a trigger test for the skill description, and a GitHub Action that uploads SARIF to code scanning. The action has not run on GitHub yet.
- `-o` creates the folder of the output file.
- Files are decoded as Python decodes them. Virtual environments, installed packages, links to folders, compiled code, and hidden or cache folders with `.py` files are listed as not checked. A crash exits with 2. `-o` does not write through a symbolic link.
- 20 small agent apps in 10 pairs, with and without a planted fault, and their labels.
- A stand-in model and provider transports that run every app without keys or network.
- `evals/score.py`: precision and recall for a scanner's findings.
- `agent-capability-scanner graph PATH`: reads a Python project and prints its capability graph as JSON. Nodes are model contexts, untrusted sources, tools and side effects. Edges say which sources reach which model, which tools a model can call, which side effects a tool reaches and which arguments of each the model controls, and where model output drives a side effect outside any tool.
- The graph covers the OpenAI SDK, the Anthropic SDK, Bedrock through boto3, LangChain and LangGraph, and MCP servers built with `MCPServer` (mcp 2.x) or `FastMCP` (mcp 1.x).
- A `not_checked` list in the graph for what the analyzer could not follow: unreadable files, tool lists it cannot resolve, tools with no code found, names chosen at run time, unsupported frameworks and model SDKs, and calls from a tool into packages it does not describe.
- Acceptance tests that check the graph of each of the 20 sample apps.
- `agent-capability-scanner scan PATH`: findings as JSON or SARIF 2.1.0 (`--format sarif`, `-o FILE`). Exit code 1 when there are findings, unless `--exit-zero` is given.
- `action` findings: untrusted text reaches a model that can pick the target of a side effect, through a tool or in code that acts on its answer. Each has the file and line of every step, the checks that were seen, and a guard class: `unguarded` or `prompt-only`.
- A `guarded` list in the output for the paths that the code limits, and by what: a person's answer, a LangGraph interrupt, a fixed list, a pattern, one folder, an upper bound, or a fixed target.
- Leak findings for keys, personal data, internal host names and private IP addresses that reach a prompt, a tool result or a log, such as `secret-in-prompt`. Values that the code takes out first are not reported.
- `not_checked` entries for checks that cannot be read, such as a policy package, a policy service or a pattern that is only known at run time.
- Precision and recall of the scanner on the sample apps, measured by `make evals`. `make check` fails if a fault is missed or a clean twin is flagged.
- A blind set of 40 small agent programs with labels, fixed before any scanner read them, and a benchmark against agent-audit 0.20.0 and OrthoSec 0.14.0 (`evals/blind/`). Two labelers worked without knowledge of the scanner, and every program is run to show its label. The first run of all three scanners is recorded. `make check` scores it again, repeats this scanner's part from the source it had then, and fails if a program, a label or a recorded finding changes. `make benchmark` runs the other two again.
- The analyzer knows `pandas`, `aiosmtplib`, `boto3.resource`, pydantic settings, `rich` consoles and the column names in the text of a query. It follows rows into dataclasses and pydantic models, defaults of fields, and `@contextmanager` functions.
- SQLAlchemy, SQLModel and Flask-SQLAlchemy: rows are followed as objects of the project's classes, through relations, queries and `select`. Setting an attribute, adding, merging or deleting an object, and `insert`, `update` and `delete` statements are writes to a database. Rows of a class that is not in the project get a `not_checked` entry.
- What the `lifespan` of an MCP server sets up is followed to the tools that read it from their context. If it comes from a package that is not analyzed, there is a `not_checked` entry.
- The event of a cloud function (AWS Lambda) is an untrusted source, `cloud-event`. Forms, bodies and parameters of Starlette routes are `http-request` sources.
- A whole request in a log, a prompt or a tool result counts as the personal fields that the code reads from it.
- Pay is personal data, such as `salary` or `bonus`. The salary in a job advert and a total over many people are not. `fqdn` is an internal host name.

### Changed

- The README quotes precision and recall on the blind set. The figures on the 20 sample apps are now called a regression check.
- The faults that the first run on the blind set missed in silence are found now. The README shows the new figure next to the first run and says that it is not a blind one. One more false finding came with it.
- The answer to a LangGraph `interrupt` is a `user-input` source in the graph.
- A model with one tool is linked to the side effect that uses its arguments, also when the code does not compare the tool's name.
- Large projects are analyzed much faster, with the same output. The analysis skips functions that would find the same values again, and code that reads attributes in a loop no longer makes it go on for hours. In a project where such a loop makes too many names, a call the catalog does not describe can be shown with a short name (`lib..send`).

### Fixed

- A tool wrapped by a decorator of the project was also analyzed without the wrapper.
- Arguments passed through two functions with `**kwargs` were lost.
- `**arguments` from a model could replace an argument that the code had already given.
- A tool handled in a `match` on its name and arguments was reported as having no code.
- Files below `Path.home()` and `Path.cwd()` were not seen as files.
- A scan ended in a `RecursionError` when a call led back to itself, for example after `func = partial(func, *args)`. `starlette` has such code.
- A class method called on its class received the first argument as `cls`. A command that the model chose could be listed as limited by code, or not listed at all. Methods called through `cls` and `super()`, or directly on `type(self)` and `self.__class__`, are followed now, and an override in a subclass is the one that runs. In a very large project `cls` is not followed, and `not_checked` lists the class methods that use it. A large library can take longer to scan than before and can have new findings.
- A column read by its place in a row (`row[1]`, `name, phone = row`, `scalar()`) was dropped without a word. It is followed now when the query lists its columns. When the query does not show which column is in that place, `not_checked` says so.
