# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.1] - 2026-12-18

### Fixed

- A scan could take minutes where functions call functions that call others, because the judge of checks did the same work again for every path to an action. Anthropic's public computer-use demo took 581 seconds and now takes under a second. The judge keeps its answer for each function, set of checks and question. What is reported is the same: the 20 sample apps, the 40 blind programs and that demo give the same JSON byte for byte, and the figures from `make evals` do not change.
- A model call made through `with_raw_response` or `with_streaming_response` (`client.messages.with_raw_response.create(...)`, `client.chat.completions.with_streaming_response.create(...)`) was not read as a model call, and nothing was listed for it. A project that only called the model this way scanned as having no model call. It is now the call it wraps, for the Anthropic and OpenAI SDKs. `client.with_options(...)` and `client.copy(...)` are read as a client of the same SDK too; before, a call through one was reported as no model call found. The wrapper may also come before the method (`client.with_raw_response.messages.create`) and be held in a name on the way (`raw = client.with_raw_response`), also when a project has so many names that they are kept short.
- A project's own `agents` package, or one named like another unsupported framework, was reported as that framework when a file did `from agents.agent import Agent`. A name that the project's own module provides is no longer read as a module of the framework. A name it lacks is still reported. `import agents.tools` in a folder scanned from inside is followed to the project's own `tools.py`. A folder without `__init__.py` keeps the note, because an installed package of its name would be loaded before it.
- A folder scanned from inside, with an `__init__.py` in it, is the package its own files import by its folder name. `agents.agent` in `agents/check.py` is the project's `agent.py`, not the installed `agents` package. A folder named like a known package or a standard library module, a folder without `__init__.py`, and the bare name (`import agents`) are not taken this way.

### Changed

- The README installs the command from PyPI.
- The README says that the Action ran from the `v0.1.0` tag in another repository with the upload to code scanning, on one sample app.

## [0.1.0] - 2026-12-17

First release.

### Added

- `agent-capability-scanner scan PATH`: paths from text that an agent reads (mail, web pages, documents, tool results) to a side effect that its code carries out. Each has the file and line of every step, the checks that were seen and a guard class, `unguarded` or `prompt-only`. Paths that the code limits are listed with what limits them.
- Leaks of keys, personal data, internal host names and private IP addresses into prompts, tool results and logs.
- What could not be followed or read is listed in `not_checked`, also when no model call or tool was found at all.
- Output as JSON, SARIF 2.1.0 or a Markdown report with a graph. `graph PATH` prints the capability graph as JSON.
- Exit code 2 when the scan did not finish: a limit of its own cut it short, or `--timeout` (600 seconds by default) passed. The GitHub Action fails too.
- Keys, passwords, internal hosts, private addresses, email addresses and phone numbers are masked in the lines and sentences a report quotes.
- A file of the scanned project that is named like a library, or a second definition of a name, does not hide the first.
- Reads the OpenAI SDK, the Anthropic SDK, Bedrock through boto3, LangChain, LangGraph, and MCP servers built with `MCPServer` or `FastMCP`.
- A skill that checks each finding, writes a script that reproduces it against a stand-in model and asks before running it. A Claude Code plugin and a GitHub Action.
- Evals: 20 sample apps with planted faults, each proven by running it, and a blind set of 40 programs with the recorded first run of three scanners.
