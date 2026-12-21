# AI-Prompt

Rules and prompts I use with AI tools, and a script that measures whether the rules change the output.

## What is here

| File | What it is |
|---|---|
| `setup-claude-code.md` | A prompt you give to Claude Code once. It writes five numbered rules into `~/.claude/CLAUDE.md`, the file Claude Code loads in every session: how to write, how to think, how to commit, no tool credit, and how to work with more than one agent. |
| `check-claude-code.py` | Runs one prompt with and without `CLAUDE.md` and counts how often each output breaks rule 1. |
| `setup-notebook-for-student.md` | A tutor profile, in Romanian, for a study notebook that answers from the sources you load into it. |

## Install the rules

Clone the repository, start `claude` in its folder and send:

```
Follow setup-claude-code.md
```

The prompt replaces the sections of your `CLAUDE.md` that cover the same ground, leaves everything else in the file as it is, and reports what it changed. The file loads from the next session.

## Measure a rule

You need Python 3 and `claude` on your PATH.

```
python check-claude-code.py "Write a 500-word launch announcement for a caching library. Include three headed sections." -n 3
python check-claude-code.py "Does the cache here handle expiry? Check." --expect "Assumption:" --tools "Read LS Glob Grep"
```

The script runs each prompt `-n` times normally and `-n` times with `CLAUDE.md` turned off, then prints the count of each marker for both. A rule that scores the same in both conditions changes nothing: the default behaviour already covers it, or the rule never fires. `--expect` checks for a literal string, such as the "Assumption:" line of rule 2.

Seven markers are exact counts. The other twelve are patterns that miss cases, so a zero there means "not detected". The word patterns are English.

## Why the rules say what they say

The [wiki](https://github.com/andreistoicescu74015/AI-Prompt/wiki) gives the reasoning and the sources: how a model works, how to write a request, how to delegate to subagents, what drives token cost, and where the writing rules come from.
