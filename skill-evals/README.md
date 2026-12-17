# Trigger test for the skill description

Seven requests. The three `fires-` cases must invoke this plugin's skill, and the four `quiet-`
cases must not. The description is the only thing that decides, so this tests it. A `quiet-` case
only forbids this plugin's skill, so another skill firing is not a failure here.

```bash
uv run python evals/run_trigger.py --runs 2 --max-run-usd 0.35
```

That runs each request through `claude -p` in a clean session: a copy of one sample app, project
settings only, no MCP servers, and this plugin as the only extra source of skills. It calls a
live model and costs money, so it is not run in CI. `last-run.json` records the last run: the
model, the date, the pass count for every case and the skills the session could see. A test fails
when the description changes and the run was not repeated.

It tests whether the skill is picked, not what the skill then does.

## The last run

One run per case. The skill was picked when the request named the tool, and stayed quiet on the
four `quiet-` cases. It was not picked for the two requests that do not name it
(`fires-injection-paths` and `fires-reproduce-finding`): Claude read the small sample app and
answered by itself. One earlier single try did pick it for `fires-injection-paths`, so that case
is not steady. To use the skill, name it.

The cases also work with `claude plugin eval . --ablation none`, which runs in your own
environment with all your plugins loaded.
