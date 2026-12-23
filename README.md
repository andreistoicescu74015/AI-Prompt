# AI-Prompt

A prompt that installs five always-on rules for Claude Code, and a script that runs the same tasks with and without the rules and counts the forms the writing rule excludes. The [wiki](https://github.com/andreistoicescu74015/AI-Prompt/wiki) says what each rule asks for, where it comes from and how you can tell that it works.

## What is here

| File | What it is |
|---|---|
| `setup-claude-code.md` | A prompt you give to Claude Code once. It writes five numbered rules into `~/.claude/CLAUDE.md`, the file Claude Code loads in every session: how to write, how to think, how to commit, no tool credit, and how to work with more than one agent. |
| `check-claude-code.py` | Runs a set of tasks with and without an instruction file, keeps every text, and counts in each one the forms that rule 1 excludes. |
| `tasks.json` | The fixed set of tasks for the script: four tasks, each in English and in Romanian. Running the same tasks again makes two measurements comparable. |
| `setup-notebook-for-student.md` | A tutor profile, in Romanian, for a study notebook that answers from the sources you load into it. It is independent of the rules. |

## Install the rules

Clone the repository, start `claude` in its folder and send:

```
Follow setup-claude-code.md
```

The prompt replaces the sections of your `CLAUDE.md` that cover the same ground, leaves everything else in the file as it is, and reports what it changed. The file loads from the next session.

## Check the rules

Most rules leave a sign you can see in any session, such as a reply that opens with "Assumption:" or a commit subject in the form `type: description`. [The rules](https://github.com/andreistoicescu74015/AI-Prompt/wiki/The-rules) lists the sign of each one.

To count instead of read, you need Python 3 and `claude` on your PATH. The script uses only the standard library.

```
python check-claude-code.py --selftest
python check-claude-code.py --tasks tasks.json --model claude-opus-5-6 --variant none --variant rules=setup-claude-code.md -n 1 --out ../runs
```

The first command tests the script's markers and calls no model. The second starts 16 paid sessions: the four tasks in two languages, once with no instruction file and once with the rule block from `setup-claude-code.md`. In December 2026 that cost about 2.50 USD on Opus 5.6 and about 9 USD on Fable 5.2. Without `-n 1` every task runs five times.

The report gives the count of each form per variant. A variant that scores the same as `none` changes nothing the script can see. To test one sentence, copy the block to a file, take the sentence out and pass that file as another `--variant`.

Keep `--out` outside a git repository, so the sessions the script starts do not see that repository's status. `python check-claude-code.py --help` lists every option.
