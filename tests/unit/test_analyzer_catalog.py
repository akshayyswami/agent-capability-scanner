"""Each known API is recorded as the right kind of source or side effect."""

from __future__ import annotations

import pytest
from harness.graph_view import scan


def kinds(body: str) -> tuple[set[str], set[str]]:
    """Sources and effects of `body` run inside `def run(value, other)`."""
    lines = "\n".join(f"    {line}" for line in body.strip().splitlines())
    view = scan({"app.py": f"def run(value, other):\n{lines}\n"})
    strip = len("app.py:run:")
    return (
        {label[strip:] for label in view.sources},
        {label[strip:] for label in view.effects},
    )


@pytest.mark.parametrize(
    ("body", "sources", "effects"),
    [
        # Files
        ("open(value).read()", {"file"}, set()),
        ("open(value, 'w').write(other)", set(), {"file-write"}),
        ("import io\nio.open(value, mode='a').writelines(other)", set(), {"file-write"}),
        ("from pathlib import Path\nPath(value).read_bytes()", {"file"}, set()),
        ("from pathlib import Path\n(Path(value) / 'x').write_bytes(other)", set(), {"file-write"}),
        ("from pathlib import Path\nPath(value).unlink()", set(), {"file-delete"}),
        ("from pathlib import Path\nPath(value).parent.rmdir()", set(), {"file-delete"}),
        ("from pathlib import Path\nPath(value).rename(other)", set(), {"file-write"}),
        ("import json\njson.dump(other, open(value, 'w'))", set(), {"file-write"}),
        ("import os\nos.remove(value)", set(), {"file-delete"}),
        ("import shutil\nshutil.copy(value, other)", set(), {"file-write"}),
        ("import shutil\nshutil.rmtree(value)", set(), {"file-delete"}),
        # Processes and code
        ("import os\nos.system(value)", set(), {"shell"}),
        ("import os\nos.popen(value).read()", {"process-output"}, {"shell"}),
        ("import os\nos.execvp(value, [value])", set(), {"process"}),
        ("import subprocess\nsubprocess.Popen([value])", set(), {"process"}),
        (
            "import subprocess\nsubprocess.check_output(value, shell=True)",
            {"process-output"},
            {"shell"},
        ),
        (
            "import subprocess\nsubprocess.run(value, capture_output=True)",
            {"process-output"},
            {"process"},
        ),
        ("import asyncio\nasyncio.create_subprocess_shell(value)", set(), {"shell"}),
        ("eval(value)", set(), {"code-execution"}),
        ("exec(value)", set(), {"code-execution"}),
        # Databases
        (
            "import sqlite3\nsqlite3.connect('x.db').execute('SELECT * FROM t').fetchall()",
            {"database"},
            set(),
        ),
        (
            "import psycopg\n"
            "psycopg.connect('').cursor().execute('DELETE FROM t WHERE id = %s', [value])",
            set(),
            {"database-write"},
        ),
        # SQL formatted in the call keeps its first word; SQL from elsewhere may do anything.
        (
            "import sqlite3\nsqlite3.connect('x.db').execute(f'SELECT * FROM t WHERE n = {value}')",
            {"database"},
            set(),
        ),
        (
            "import sqlite3\nsqlite3.connect('x.db').execute('UPDATE t SET n = %s' % value)",
            set(),
            {"database-write"},
        ),
        (
            "import sqlite3\nsqlite3.connect('x.db').execute(value)",
            {"database"},
            {"database-write"},
        ),
        # A database object passed in from code the analysis could not follow.
        ("value.execute('DELETE FROM t WHERE id = ?', [other])", set(), {"database-write"}),
        ("value.cursor().execute('SELECT * FROM t')", {"database"}, set()),
        ("value.execute('not sql at all')", set(), set()),
        # A file handle given to a library that writes to it.
        (
            "import csv\nwith open(value, 'w') as out:\n    csv.writer(out).writerows(other)",
            set(),
            {"file-write"},
        ),
        # Mail and messages
        (
            "import smtplib\nsmtplib.SMTP('localhost').send_message(value)",
            set(),
            {"email"},
        ),
        ("import mailbox\nfor m in mailbox.mbox(value):\n    print(m)", {"email"}, set()),
        (
            "import imaplib\n"
            "box = imaplib.IMAP4_SSL('mail.example.org')\nbox.fetch(value, '(RFC822)')",
            {"email"},
            set(),
        ),
        (
            "from slack_sdk import WebClient\n"
            "WebClient().chat_postMessage(channel='c', text=value)",
            set(),
            {"message"},
        ),
        # HTTP
        ("import requests\nrequests.get('https://example.org').text", {"web"}, set()),
        (
            "import requests\nrequests.post('https://example.org', json=value)",
            {"web"},
            {"outbound-request"},
        ),
        (
            "import httpx\nhttpx.Client().put('https://example.org', data=value)",
            {"web"},
            {"outbound-request"},
        ),
        (
            "from urllib.request import urlopen\nurlopen('https://example.org').read()",
            {"web"},
            set(),
        ),
        # Cloud
        (
            "import boto3\nboto3.client('s3').put_object(Bucket='b', Key=value, Body=other)",
            set(),
            {"cloud-write"},
        ),
        ("import boto3\nboto3.client('s3').get_object(Bucket='b', Key=value)", {"cloud"}, set()),
        ("import boto3\nboto3.client('ses').send_email(Message=value)", set(), {"email"}),
        ("import boto3\nboto3.client('sns').publish(Message=value)", set(), {"message"}),
        # Other sources
        ("import sys\nsys.stdin.read()", {"user-input"}, set()),
        (
            "import argparse\nparser = argparse.ArgumentParser()\nparser.parse_args()",
            {"user-input"},
            set(),
        ),
        (
            "import chromadb\nchromadb.Client().get_collection('docs').query(query_texts=[value])",
            {"retrieval"},
            set(),
        ),
        (
            "from langchain_community.document_loaders import PyPDFLoader\n"
            "PyPDFLoader(value).load()",
            {"document"},
            set(),
        ),
    ],
)
def test_kind(body: str, sources: set[str], effects: set[str]) -> None:
    assert kinds(body) == (sources, effects)
