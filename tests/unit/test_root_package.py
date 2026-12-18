"""A folder scanned on its own is the package its imports name.

`agents/` holds `__init__.py` and `agent.py`. Scanned from the folder above, `agents.agent` is
the project's own module. Scanned from inside, the same import must not be read as the OpenAI
Agents SDK, which is also called `agents`.
"""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from agent_capability_scanner.adapters.files import read_project
from agent_capability_scanner.cli import app
from agent_capability_scanner.core import catalog
from agent_capability_scanner.core.project import Project
from agent_capability_scanner.core.scan import scan

SDK = "uses the OpenAI Agents SDK, which this version does not analyze"
FILES = {
    "__init__.py": "",
    "agent.py": "class Agent:\n    pass\n",
    "check.py": "from agents.agent import Agent\n\nAgent()\n",
}


def reasons(result: dict[str, object]) -> list[str]:
    return [str(item["reason"]) for item in result["not_checked"]]  # type: ignore[attr-defined]


def test_the_folder_name_is_the_package_the_project_imports() -> None:
    assert SDK not in reasons(scan(FILES, package="agents"))


def test_without_a_name_the_import_is_still_the_sdk() -> None:
    assert SDK in reasons(scan(FILES))


def test_a_module_the_folder_does_not_have_is_still_the_sdk() -> None:
    files = {**FILES, "check.py": "from agents.run import Runner\n\nRunner()\n"}
    assert SDK in reasons(scan(files, package="agents"))


def test_the_bare_name_is_still_the_sdk() -> None:
    files = {**FILES, "check.py": "import agents\n\nagents.Runner()\n"}
    assert SDK in reasons(scan(files, package="agents"))


def test_a_folder_without_init_is_not_a_package() -> None:
    files = {name: source for name, source in FILES.items() if name != "__init__.py"}
    assert SDK in reasons(scan(files, package="agents"))


def test_a_folder_named_like_a_known_package_does_not_take_its_place() -> None:
    """`openai/` scanned on its own may be a namesake of the installed SDK, not what runs."""
    named = Project(FILES, catalog.STAND_INS, package="openai")
    assert named.local("openai.agent") is None
    assert Project(FILES, catalog.STAND_INS, package="json").local("json.agent") is None
    assert Project(FILES, catalog.STAND_INS, package="agents").local("agents.agent") == "agent"


def test_a_name_that_is_not_an_identifier_is_not_a_package() -> None:
    assert Project(FILES, catalog.STAND_INS, package="my-agents").local("my-agents.agent") is None
    assert Project(FILES, catalog.STAND_INS, package="class").local("class.agent") is None


def test_the_adapter_names_the_package_only_for_a_folder_with_init(tmp_path: Path) -> None:
    inside = tmp_path / "agents"
    inside.mkdir()
    for name, source in FILES.items():
        (inside / name).write_text(source)
    plain = tmp_path / "scripts"
    plain.mkdir()
    (plain / "check.py").write_text("x = 1\n")

    assert read_project(inside).package == "agents"
    assert read_project(plain).package is None
    assert read_project(inside / "check.py").package is None


def test_scanning_the_folder_from_the_command_line(tmp_path: Path) -> None:
    inside = tmp_path / "agents"
    inside.mkdir()
    for name, source in FILES.items():
        (inside / name).write_text(source)

    result = CliRunner().invoke(app, ["scan", str(inside)])

    assert result.exit_code == 0
    assert SDK not in reasons(json.loads(result.stdout))


def test_a_name_the_projects_own_package_provides_is_not_the_sdk() -> None:
    """The same import from the folder above, where `agents/` is a folder of the project."""
    files = {
        "agents/__init__.py": "",
        "agents/agent.py": "class Agent:\n    pass\n",
        "check.py": "from agents.agent import Agent\n\nAgent()\n",
    }
    assert SDK not in reasons(scan(files))


def test_a_name_the_projects_own_package_lacks_is_still_the_sdk() -> None:
    files = {
        "agents/__init__.py": "",
        "agents/agent.py": "class Agent:\n    pass\n",
        "check.py": "from agents.agent import Runner\n\nRunner()\n",
    }
    assert SDK in reasons(scan(files))
    files["check.py"] = "from agents import Runner\n\nRunner()\n"
    assert SDK in reasons(scan(files))


TOOLS = {
    "__init__.py": "",
    "tools.py": "import os\n\n\ndef go(cmd):\n    os.system(cmd)\n",
}
AGENT = """
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent
{imports}

@tool
def run(cmd: str) -> str:
    \"\"\"Run a command.\"\"\"
    return {call}


agent = create_react_agent(ChatOpenAI(model="m"), [run])
agent.invoke({"messages": [("user", open("ticket.txt").read())]})
"""


def effects(imports: str, call: str, package: str | None = "agents") -> list[str]:
    main = AGENT.replace("{imports}", imports).replace("{call}", call)
    result = scan({**TOOLS, "main.py": main}, package=package)
    return [f["guard"] for f in result["findings"]]


def test_a_plain_import_of_a_module_of_the_package_is_followed() -> None:
    """`import agents.tools` and `agents.tools.go(...)`: the call runs the project's own code."""
    assert effects("import agents.tools", "agents.tools.go(cmd)") == ["unguarded"]


def test_the_other_forms_of_the_import_are_followed_too() -> None:
    assert effects("import agents.tools as t", "t.go(cmd)") == ["unguarded"]
    assert effects("from agents.tools import go", "go(cmd)") == ["unguarded"]
    assert effects("from agents import tools", "tools.go(cmd)") == ["unguarded"]


def test_a_plain_import_still_lists_what_the_bare_name_may_be() -> None:
    """The bare name may be the installed package: an attribute the project lacks is not checked."""
    main = AGENT.replace("{imports}", "import agents.tools").replace("{call}", "agents.Runner()")
    result = scan({**TOOLS, "main.py": main}, package="agents")
    assert reasons(result) != []


def test_a_folder_without_init_keeps_the_sdk_note_for_from_imports() -> None:
    """A folder without `__init__.py` does not stop an installed package of its name loading."""
    files = {
        "agent.py": "class Agent:\n    pass\n",
        "run.py": "class Runner:\n    pass\n",
        "main.py": "from agents.agent import Agent\nfrom agents.run import Runner\n",
    }
    assert SDK in reasons(scan({f"agents/{name}": code for name, code in files.items()}))
