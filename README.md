# AI-Prompt

A prompt that installs five always-on rules for Claude Code, and a script that checks whether each rule changes what the model writes.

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

## Check that a rule earns its place

You need Python 3 and `claude` on your PATH. The script uses only the standard library.

```
python check-claude-code.py --selftest
python check-claude-code.py --tasks tasks.json --model claude-fable-5-2 --variant none --variant rules=setup-claude-code.md --out ../runs
python check-claude-code.py --rescore ../runs
```

The second command runs every task five times with no instruction file and five times with the rule block from `setup-claude-code.md`. It prints each run, then the mean, the lowest and the highest value of each cell, and "no result" where the ranges of the two variants touch. A variant that scores the same as `none` changes nothing the script can see. To test one sentence, copy the block to a file, take the sentence out and pass that file as a second `--variant`.

Keep `--out` outside a git repository, so the sessions the script starts do not see that repository's status. A run that is already recorded there is skipped, so the same command resumes a batch that stopped. `python check-claude-code.py --help` lists every option.

The script has 29 markers: 13 for any language, 10 for English and 6 for Romanian. Of the 29, 10 are exact counts of characters or markdown syntax, and 19 are patterns that miss cases and can match legitimate text, so a zero there means "not detected". Every match is written to `matches.tsv` with its context.

## What the rules changed

Measured in December 2026, five runs per cell: Fable 5.2 on the 21st with Claude Code 2.1.354, Opus 5.6 on the 23rd with Claude Code 2.1.357. The count is the number of excluded forms in one pass over the four tasks.

| Model | Language | No instruction file | With the rules |
|---|---|---|---|
| Fable 5.2 | English | 13.2 | 1.2 |
| Fable 5.2 | Romanian | 25.6 | 0 |
| Opus 5.6 | English | 28.6 | 0.4 |
| Opus 5.6 | Romanian | 31.2 | 0.4 |

The [wiki](https://github.com/andreistoicescu74015/AI-Prompt/wiki) has three pages: where each rule comes from, how the measurements were made, and what is worth doing when you work with Claude Code.
