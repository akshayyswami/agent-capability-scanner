# Records docs/demo.gif. From the repo root: uv sync && vhs docs/demo.tape
Output docs/demo.gif

Set Shell bash
Set FontSize 16
Set Width 1200
Set Height 560
Set Padding 20
Set TypingSpeed 40ms

Hide
Type `export PATH="$PWD/.venv/bin:$PATH" PS1="$ " && cd evals/fixtures/apps && clear`
Enter
Sleep 1s
Show

Type "# a sample agent that reads mail and can send it"
Enter
Sleep 1s
Type `grep -n 'def send_email\|Maildir\|"@" not in' app_07/app.py`
Enter
Sleep 4s
Type "clear"
Enter
Type `agent-capability-scanner scan app_07 --format markdown | grep -A22 '## Actions'`
Enter
Sleep 12s
