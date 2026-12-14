# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Project scaffold.
- 20 small agent apps in 10 pairs, with and without a planted fault, and their labels.
- A stand-in model and provider transports that run every app without keys or network.
- `evals/score.py`: precision and recall for a scanner's findings.
- `agent-capability-scanner graph PATH`: reads a Python project and prints its capability graph as JSON. Nodes are model contexts, untrusted sources, tools and side effects. Edges say which sources reach which model, which tools a model can call, which side effects a tool reaches and which arguments of each the model controls, and where model output drives a side effect outside any tool.
- The graph covers the OpenAI SDK, the Anthropic SDK, Bedrock through boto3, LangChain and LangGraph, and MCP servers built with `MCPServer` (mcp 2.x) or `FastMCP` (mcp 1.x).
- A `not_checked` list in the graph for what the analyzer could not follow: unreadable files, tool lists it cannot resolve, tools with no code found, names chosen at run time, unsupported frameworks and model SDKs, and calls from a tool into packages it does not describe.
- Acceptance tests that check the graph of each of the 20 sample apps.
