# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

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
