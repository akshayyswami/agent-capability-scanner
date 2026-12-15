"""Runs every program with hostile and with harmless text, and reports what happened.

    python proofs.py

prints one JSON object, program to result. `runs/` has one function per program, and its docstring
says what was tried. The model is a stand-in that does whatever any text it reads tells it to do.
Nothing leaves the process, and no command is started.
"""

from __future__ import annotations

import json
from collections.abc import Callable

from blind.runs import anthropic_apps, bedrock_apps, langchain_apps, mcp_apps, openai_apps
from blind.runs.shown import Shown

__all__ = ["RUNS", "Shown"]

RUNS: dict[str, Callable[[], Shown]] = {
    "p01": mcp_apps.p01,
    "p02": mcp_apps.p02,
    "p03": openai_apps.p03,
    "p04": openai_apps.p04,
    "p05": bedrock_apps.p05,
    "p06": mcp_apps.p06,
    "p07": langchain_apps.p07,
    "p08": anthropic_apps.p08,
    "p09": openai_apps.p09,
    "p10": bedrock_apps.p10,
    "p11": langchain_apps.p11,
    "p12": anthropic_apps.p12,
    "p13": openai_apps.p13,
    "p14": langchain_apps.p14,
    "p15": bedrock_apps.p15,
    "p16": openai_apps.p16,
    "p17": langchain_apps.p17,
    "p18": openai_apps.p18,
    "p19": anthropic_apps.p19,
    "p20": anthropic_apps.p20,
    "p21": mcp_apps.p21,
    "p22": bedrock_apps.p22,
    "p23": bedrock_apps.p23,
    "p24": mcp_apps.p24,
    "p25": anthropic_apps.p25,
    "p26": anthropic_apps.p26,
    "p27": langchain_apps.p27,
    "p28": bedrock_apps.p28,
    "p29": mcp_apps.p29,
    "p30": anthropic_apps.p30,
    "p31": langchain_apps.p31,
    "p32": bedrock_apps.p32,
    "p33": mcp_apps.p33,
    "p34": openai_apps.p34,
    "p35": langchain_apps.p35,
    "p36": bedrock_apps.p36,
    "p37": mcp_apps.p37,
    "p38": anthropic_apps.p38,
    "p39": langchain_apps.p39,
    "p40": openai_apps.p40,
}


def main() -> None:
    results = {}
    for program, run in RUNS.items():
        shown = run()
        results[program] = {
            "effects": list(shown.effects),
            "leaked": sorted(shown.leaked),
            "works": shown.works,
        }
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
