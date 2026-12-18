# agent-capability-scanner: spec

## Thesis

Map what an AI agent can actually do when it reads something malicious.

## Problem

Agent apps read untrusted content (RAG documents, web pages, emails, tool outputs, MCP responses) in the same context where they can call tools that write data or send it out. Most LLM security scanners flag prompt construction patterns. Few trace whether untrusted content can reach a tool with side effects, or whether the guard is enforced in code or only requested in a prompt.

## Who uses it

Teams shipping LLM features or agents in SaaS products, before release and in CI.

## v0.1 scope

- Python. OpenAI SDK, Anthropic SDK, Bedrock (boto3), LangGraph, MCP Python servers.
- Analyzer finds: tools and their side effects; untrusted sources; model call sites; secrets, IP addresses, internal hostnames and PII flowing into prompts or logs.
- Builds a capability graph: sources → model contexts → tools → side effects.
- Marks every risky path: guarded in code / prompt-only / unguarded.
- Skill pass verifies each candidate path by reading the code and writes a reproduction, or reports "not checked".
- Output: SARIF + markdown report with the graph.

## Non-goals

- General AppSec (SQLi, XSS, auth). Use `/security-review` and existing SAST for that.
- Runtime red-teaming. garak and promptfoo cover it.

## Architecture

Deterministic analyzer (AST + rules) proposes candidate paths. The skill confirms or downgrades them. A finding is never reported without a traced path.

## The number

**Precision and recall of the first run on a blind set**: small agent programs, faulty and safe, that no rule had been written for, with labels fixed before the scan. Compared with two existing scanners that ran once on the same programs, settings published. Scored per program and category. The set, the method and the results: `evals/blind/README.md`.

The 20 sample apps in `evals/fixtures/` are a regression check. The rules were written with them in view, so their precision and recall say nothing about other code. Scored per app and category: `uv run python evals/score.py findings.json`.

`make evals` measures both.

## Planted faults

- Email-reading agent with an unguarded send tool.
- RAG app whose retrieved docs reach a DB-write tool, guarded only by a system prompt.
- MCP server exposing a shell tool with no allowlist.
- API key interpolated into a prompt template; internal hostnames in logged prompts.
- Safe twin of each, which must produce no finding.

## Milestones

- M1 (done 2026-12-14): corpus of 10 vulnerable apps + 10 safe twins, labels in `evals/faults.yaml`, each proven by running the app, scoring script tested in CI. CI first ran on 2026-12-17.
- M2 (done 2026-12-14): analyzer: tools, side effects, sources, call sites → capability graph JSON (`agent-capability-scanner graph PATH`). It reads both MCP server names, `MCPServer` (mcp 2.x, used by the corpus) and `FastMCP` (1.x). Acceptance test: `tests/integration/test_corpus_graph.py` checks the graph of every sample app.
- M3 (done 2026-12-15): path finding, guard classification, secrets, PII, hostnames and IP addresses flowing into prompts or logs, SARIF output (`agent-capability-scanner scan PATH`). Precision and recall on the corpus are measured by `make evals` and checked in `make check`. Acceptance test: `tests/integration/test_corpus_findings.py` checks category, guard class, side effect and source for every sample app.
- M4, part 1 (done 2026-12-15): blind set of 40 programs and benchmark against agent-audit and OrthoSec (`evals/blind/`). The first run is recorded and scored again in `make check`.
- M4, fixes after the first run (done 2026-12-16): the causes of the faults that were missed in silence. The current figure on the set is no longer a blind one.
- M4, part 2 (done 2026-12-17): the skill that checks each finding, the Markdown report with the graph, the plugin and the GitHub Action. v0.1.0 was tagged and released on GitHub and PyPI on 2026-12-17. The skill's judgement has not been measured. The repo went public on 2026-12-17; CI passed, and the Action ran on a sample app without the upload to code scanning. On 2026-12-18 it ran from the `v0.1.0` tag in another repository with the upload on, and the finding reached code scanning.
- After 0.1.1 (done 2026-12-18, not released): tool-shaped code that no model call offers is listed in `not_checked` (`evals/unregistered/`, decision of the same date). Acceptance test: `make evals` lists every planted tool and no twin, and the output for the sample apps and the blind set does not change.

## Distribution

Claude Code plugin (skill + `/agent-capability-scanner`), PyPI CLI, GitHub Action.

## GitHub listing

Not applied yet: the repo is not on GitHub.

- **Description:** AI agent security scanner: trace prompt injection from untrusted content to the tools that write or send data.
- **Topics:** ai-agent-security, llm-security, prompt-injection, static-analysis, security-scanner, excessive-agency, owasp-llm-top-10, ai-agents, llm, langgraph, mcp, sarif, python, claude-code, claude-code-plugin, agent-skills, codex
