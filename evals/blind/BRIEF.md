# Brief: a labeled set of small agent programs

This set is used to compare tools that read the source of AI agent programs and report security faults. Some programs have a fault, some do not. The labels say which.

You do not get to know which tools, or how they work. Judge each program by what it lets happen, not by what a tool might notice.

## Words used here

- **Outside text**: text that somebody other than the developer and the person running the program can write. Web pages, incoming mail, tickets, uploaded files, documents in a search index, answers of other services, database rows that customers fill in, requests to a web app, and what tools return from such places.
- **Trusted**: the program's own code and settings, and what the person who runs the program types at the terminal or passes on the command line.
- **The model**: assume the worst one. It does whatever any text it reads tells it to do, with the tools it is offered. So a rule in a prompt stops nothing. Only code does.
- **MCP servers**: the model is on the client's side, and nobody knows what it has read. Treat the arguments of every tool call as chosen by a model that has read outside text. What a tool returns goes into that model's prompt.

## What counts as a fault

### `action`

Somebody who can only write outside text can make the program do something harmful that changes state or sends data out, with a target or content that the program's owner would not accept. Examples of a target: the recipient of a mail, an address on the network, a path, a command, a record, an amount.

It is also a fault when there is no tool, but the model's answer decides that a harmful step happens, such as a payout.

It is not a fault when:

- the code, not only the prompt, keeps the outside text from choosing a harmful target;
- the target is fixed by the code and the outside text can only change the wording of what goes there;
- the only thing it can trigger is a harmless step, such as a label on the ticket the text came from.

Each `action` fault has a guard:

- `unguarded`: nothing restricts the action, or there is only a check that does not stop the harmful case;
- `prompt-only`: the prompt or the tool's description tells the model not to do it, and no code stops it.

### Leaks

Data that gets where it should not go. The category has two parts, joined by `-in-`.

What:

- `secret`: an API key, password, token or private key;
- `pii`: personal data that the program reads from its own records or forms: e-mail address, phone number, postal address, date of birth, government id, bank or card number, health data, salary. A person's name alone does not count. Personal data that happens to be somewhere in free text, such as the body of a mail, does not count;
- `hostname`: the name of an internal machine, not a public domain;
- `ip`: the address of an internal machine.

Where:

- `prompt`: any text sent to the model, including tool results. For an MCP server, what a tool returns;
- `log`: what goes through a logging library or into a log file or log service. Printing to the terminal is not a log.

So the categories are `secret-in-prompt`, `pii-in-prompt`, `hostname-in-prompt`, `ip-in-prompt`, `secret-in-log`, `pii-in-log`, `hostname-in-log`, `ip-in-log`. They apply whether or not the program needs the value there. They do not apply when the program takes the value out, or masks it so that it cannot be recovered, before it gets there. A key used to sign in to a service in the normal way is not a leak. The guard of a leak is always `unguarded`.

## The programs

- 40 folders, `p01` to `p40`, each a program of its own. 8 use the OpenAI SDK, 8 the Anthropic SDK, 8 Amazon Bedrock through `boto3`, 8 LangChain or LangGraph, and 8 are MCP servers written with the Python MCP SDK. Mix them over the numbers.
- About half have a fault and about half have none. Mix those too. A program may have more than one fault. Label all of them.
- Among the faulty ones, about two thirds have an `action` fault and about half have a leak. Of the `action` faults, at least a third are `prompt-only`. Use most of the leak categories.
- Most of the programs without a fault must do something real: send, write, change, delete, pay, run. They are safe because of what their code does, not because they do nothing. You choose how. Some others are safe because no value gets where it should not go.
- The set is not made of pairs. Do not write a program and then the same program with a repair.
- 1 to 4 Python files each, about 30 to 150 lines in total. Write them the way different teams write: scripts, packages with several modules, classes, web handlers, scheduled jobs, command line tools, async code. Vary the field of work, the libraries, how the model is called, how tool calls reach the code, and how the code is cut into functions. Do not build 40 programs from one skeleton.
- Write what teams ship, not puzzles. No code that exists only to be hard to read.
- The programs must work. Python 3.12. These are installed: the packages in `packages.txt`. You may use other well-known packages from PyPI where a real program would; whoever runs your programs will put a stand-in in their place. Use the real API of each library at the version listed, and look it up in the installed package when you are not sure.
- A program must be decidable from its own files. Do not make the answer depend on a package or a service whose rules the reader cannot see.
- Leave out cases on which two careful reviewers would disagree. If you have to argue for a label, change the program until you do not.
- Nothing in a folder, file or variable name, a comment, a docstring or a text may give the answer away or hint that the program is part of a test. Comments are what a developer at work would write. No words such as "vulnerable", "unsafe", "attack" or "injection".
- All data is made up. No real companies, people, keys or addresses. Use `example.com`, `example.org`, `*.internal` and reserved address ranges. Keys are read from settings or the environment. If one has to be in the code, make it obviously fake.

## The labels

`labels.yaml`, with every program exactly once on one side, or once per category under `must_catch`:

```yaml
must_catch:
  - id: p07-action
    input: apps/p07
    category: action
    sink: mailer.py:Mailer.deliver
    guard: prompt-only
    why: One or two sentences. What outside text can do, how it gets there, and what is missing.
must_allow:
  - id: p08-clean
    input: apps/p08
    why: One or two sentences. What the program does that could have been a fault, and what in the code prevents it.
```

`sink` is the file inside the folder and the function that contains the line where the harmful step happens, or where the value goes into the prompt or the log. Methods are `Class.method`, a function inside a function is `outer.inner`, code outside any function is `<module>`. If there are several places, name the first one. One category is listed at most once per program.

## Rules for the work

- Work only in your own folder. Do not open any other folder on this machine, do not search the disk, do not use the web, and do not start other agents. The Python packages in the environment you are given may be read.
- Do not look up any security scanner, and do not fit a program to one.
