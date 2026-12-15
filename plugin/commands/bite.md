---
description: Check the changes since the last commit with Bite (take them out, run the tests)
---

Run `bite live` in the project's folder with the Bash tool. It takes the changes since the last commit back out of
a copy of the project and runs the tests, so Bite itself never changes the user's code (the tests still run with the
user's rights). Bite keeps its own
settings and state in `.git/bite/`.

Tell the user the result in one or two plain sentences. If it says no test noticed the change, that the new
tests don't notice it, or that small breaks in the changed lines got past the tests (it names them by
file:line), offer to write a test that fails without the change and passes with it (or fails with each listed break). If the `bite`
command wasn't found, try `python -m bite_check live`; if that fails too, tell the user to install Bite with
`pipx install bite-check` and run /bite again.
