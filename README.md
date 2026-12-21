# AI-Prompt

Rules and prompts I use with AI tools, and a script that measures whether the rules change the output.

## What is here

| File | What it is |
|---|---|
| `setup-claude-code.md` | A prompt you give to Claude Code once. It writes five numbered rules into `~/.claude/CLAUDE.md`, the file Claude Code loads in every session: how to write, how to think, how to commit, no tool credit, and how to work with more than one agent. |
| `check-claude-code.py` | Runs a set of tasks with and without an instruction file, keeps every text, and counts markers of rule 1 in each one. |
| `tasks.json` | The fixed set of tasks for the script: four tasks, each in English and in Romanian. |
| `setup-notebook-for-student.md` | A tutor profile, in Romanian, for a study notebook that answers from the sources you load into it. |

## Install the rules

Clone the repository, start `claude` in its folder and send:

```
Follow setup-claude-code.md
```

The prompt replaces the sections of your `CLAUDE.md` that cover the same ground, leaves everything else in the file as it is, and reports what it changed. The file loads from the next session.

## Measure a rule

You need Python 3 and `claude` on your PATH. The script uses only the standard library.

```
python check-claude-code.py --selftest
python check-claude-code.py --tasks tasks.json --model claude-fable-5-2 --model claude-opus-5-5 --variant none --variant rules=setup-claude-code.md --out ../runs
python check-claude-code.py --rescore ../runs
python check-claude-code.py "Does the cache here handle expiry? Check." --expect "Assumption:" --tools "Read LS Glob Grep"
```

The second command runs every task five times per model and per variant: once with no instruction file and once with the rule block from `setup-claude-code.md`. It prints each run, then the mean, the minimum and the maximum of each cell, and "no result" where the ranges of two variants touch. A variant that scores the same as `none` changes nothing: the default behaviour already covers the rule, or the rule never fires.

Keep `--out` outside a git repository, so the sessions the script starts do not see that repository's status. A run that is already recorded there is skipped, so the same command resumes a batch that stopped.

| Option | What it does |
|---|---|
| `prompt` | One task, run in the current directory. |
| `--tasks FILE` | The tasks, from a JSON file. Each run gets a new folder under `--out` with the files the task lists. |
| `--model ID` | A model to run. Repeat it for several. |
| `--variant` | `installed` (Claude Code as it is), `none` (no instruction file) or `NAME=PATH` (that file, loaded with no other instruction file). Repeat it for several. The default is `installed` and `none`. |
| `-n` | Runs per cell. The default is 5. |
| `--out DIR` | Where the texts, the records and the work folders are kept. |
| `--jobs N` | Runs in parallel. |
| `--rescore DIR` | Scores the saved texts again, with no model call. |
| `--selftest` | Runs the positive and the negative example of every marker. |
| `--expect TEXT` | A literal string each run must contain, such as the "Assumption:" line of rule 2. |
| `--tools LIST` | The tools a task may use. |
| `--proper WORDS` | Proper nouns to exempt from the Title Case check. |

The script has 29 markers: 13 for any language, 10 for English and 6 for Romanian. Of the 29, 10 are exact counts of characters or markdown syntax, and 19 are patterns that miss cases and can match legitimate text, so a zero there means "not detected". Every match is written to `matches.tsv` with its context, and a `verdicts.tsv` beside it adds the precision of each marker to the report.

## Why the rules say what they say

The [wiki](https://github.com/andreistoicescu74015/AI-Prompt/wiki) gives the reasoning and the sources: how a model works, how to write a request, how to delegate to subagents, what drives token cost, how memory works, where each rule comes from, and what the script measured.
