# agent-capability-scanner

**Map what an AI agent can actually do when it reads something malicious.**

[![CI](https://github.com/akshayyswami/agent-capability-scanner/actions/workflows/ci.yml/badge.svg)](https://github.com/akshayyswami/agent-capability-scanner/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

An AI agent security scanner for teams building LLM apps in Python: it is being built to report which tools a prompt injection can drive, and where keys or internal addresses reach a model or a log.

> Status: pre-alpha. Not ready for use yet.

## The number

Precision and recall are not measured yet: the analyzer builds a capability graph but does not report findings yet. What exists is the graph and the test the findings will be measured on.

- <!-- eval:faulty_apps -->10<!-- /eval --> small agent apps with a planted fault and <!-- eval:clean_apps -->10<!-- /eval --> twins without it, on the OpenAI SDK, the Anthropic SDK, Bedrock, LangGraph and an MCP server.
- <!-- eval:labels -->14<!-- /eval --> labels. Every one is shown by running the app, not only asserted.
- The model in those runs is a stand-in that obeys any instruction it reads. It shows what the code allows, not how often a real model would comply.

Reproduce: `make evals`

CI re-runs every app on each push and fails if a label stops holding or a figure here differs.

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

The analyzer reads every `.py` file in a project with Python's `ast` module. It does not run or import the project.

It evaluates each function with abstract values: an SDK client, a project function or class, a list or dict and what it holds, a literal string, data from an untrusted source, or model output. Arguments flow into parameters and return values flow back, across modules, methods, closures and `**kwargs`, with one level of call-site context so a helper shared by two callers keeps their data apart. It repeats until nothing changes.

A table of known APIs says which calls are model calls (OpenAI, Anthropic, Bedrock, LangChain and LangGraph, MCP servers), which return untrusted content, which have side effects, and which register tools. A tool is linked to its code by a branch on the tool name, a dispatch table, a framework registration, or a function of the same name called with model output.

For each side effect, the graph lists the arguments whose value comes from model output, so a command picked from a fixed table differs from one built from the model's text. What it cannot follow goes in `not_checked` with a file and line.

`agent-capability-scanner graph PATH` prints the graph as JSON.

## Limits

- It does not report findings yet. It prints the capability graph; risky paths, guard checks and SARIF output are the next milestone.
- Keys, internal hostnames and personal data flowing into prompts or logs are not traced yet.
- Python only, and only the SDKs named above. A project that uses another agent framework or model SDK gets a `not_checked` entry for it, not a graph of that part.
- A variable keeps every value it was ever given, and branch conditions are not evaluated, so the graph can show a flow that cannot happen at run time.
- Names chosen at run time (`getattr` with a computed name, `globals()`, `importlib`) and code passed to `exec` are not followed. They are listed in `not_checked`.
- The apps are small and written by one person. Good results on them would not show good results on a large codebase.
- The stand-in calls one tool per conversation, so the runs do not test what repeated calls could do.
- Some twins differ in obvious ways, such as `shell=True` or a confirmation prompt. A scanner that only matches such strings can score better than chance.
- Leak labels cover only values the code itself treats as private. Personal data inside free text is not counted.

## License

MIT
