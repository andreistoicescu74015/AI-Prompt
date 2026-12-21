"""Measure whether an instruction file changes what Claude Code writes.

The script runs each task several times per model and per variant of the
instruction file, keeps every text, and counts markers of the writing rule
(rule 1) in each one.

    python check-claude-code.py --selftest

    python check-claude-code.py --tasks tasks.json
        --model claude-fable-5-2 --model claude-opus-5-5
        --variant none --variant rules=setup-claude-code.md --out runs

    python check-claude-code.py --rescore runs

    python check-claude-code.py "Does the cache here handle expiry? Check."
        --expect "Assumption:" --tools "Read LS Glob Grep"

Variants. "installed" starts Claude Code as it is, with every CLAUDE.md it
finds. Every other variant starts with CLAUDE_CODE_DISABLE_CLAUDE_MDS=1, so no
CLAUDE.md loads: "none" adds nothing, and NAME=PATH appends that file with
--append-system-prompt-file, so two versions of a file load the same way. When
PATH holds a ````markdown block, as setup-claude-code.md does, the block is the
variant. A variant that scores the same as "none" changes nothing: the default
behaviour already covers the rule, or the rule never fires.

Tasks. A prompt on the command line runs in the current directory. A task from
--tasks runs in a new folder under --out, holding the files the task lists. In
the tasks file "prompt" is one string, or one string per language ("en", "ro").

Markers. Each one belongs to a language: "any" (characters and markdown), "en"
or "ro". A text is scored with the "any" markers and the markers of its task's
language. The exact markers count characters or markdown syntax. The patterns
miss cases and can match legitimate text: read matches.tsv before trusting a
count, and treat a zero as "not detected". Every marker carries one text it
must match and one it must not; --selftest runs them.

Output. --out keeps texts/, raw/ (the stream of each run), work/, variants/,
runs.jsonl (one record per run) and matches.tsv (every match with its context).
The report prints each run, then mean, minimum and maximum per cell, and "no
result" where the ranges of two variants touch. A verdicts.tsv in --out (file,
marker, start, ok or bad) adds the precision of each marker.
"""
import argparse, json, os, re, shutil, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

TIMEOUT = 900


def pat(pattern, flags=0):
    rx = re.compile(pattern, flags)
    return lambda text, proper=(): [m.span() for m in rx.finditer(text)]


def ro(pattern, flags=0):
    # the comma-below letters also match their older cedilla forms
    return pat(pattern.replace('ș', '[șş]').replace('ț', '[țţ]'), re.I | flags)


FENCE = re.compile(r'^[ \t]*(`{3,}|~{3,}).*?^[ \t]*\1[ \t]*$', re.M | re.S)


def prose(text):
    """The text with fenced code blanked and the curly apostrophe made straight."""
    blank = lambda m: re.sub(r'[^\n]', ' ', m.group())
    return FENCE.sub(blank, text).replace('\u2019', "'")


HEADING = re.compile(r'^#{1,6}[ \t]+(.+?)[ \t]*$', re.M)
WORD = re.compile(r"[^\W\d_][\w'.-]*")


def title_case(text, proper=()):
    out = []
    for m in HEADING.finditer(text):
        words = WORD.findall(m.group(1))
        caps = [w for w in words[1:]
                if w[0].isupper() and not w.isupper() and w.lower() not in proper]
        if len(caps) >= 2:
            out.append(m.span())
    return out


BOLD = re.compile(r'\*\*(?=\S)[^*\n]+(?<=\S)\*\*')
LABEL = re.compile(r'^[ \t]*(?:[-*+]|\d+[.)])[ \t]+(?=\*\*)', re.M)
CODE = re.compile(r'`[^`\n]+`')


def bold_text(text, proper=()):
    """Bold that is not the label opening a list item, which has a marker of its own."""
    labels = set(m.end() for m in LABEL.finditer(text))
    code = [m.span() for m in CODE.finditer(text)]
    return [m.span() for m in BOLD.finditer(text)
            if m.start() not in labels and not any(a < m.start() < b for a, b in code)]


SENTENCE = re.compile(r'\S[^\n]*?[.!?]+(?=\s|$)')
LETTER = re.compile(r'[^\W\d_]')


def fragment_run(text, proper=()):
    out = []
    for line in re.finditer(r'^.*$', text, re.M):
        if re.match(r'\s*[#|>]', line.group()):
            continue
        run = []
        for m in list(SENTENCE.finditer(line.group())) + [None]:
            if m and len(m.group().split()) <= 4 and LETTER.search(m.group()):
                run.append(m)
                continue
            if len(run) >= 3:
                out.append((line.start() + run[0].start(), line.start() + run[-1].end()))
            run = []
    return out


# name, language, kind, scored on, finder, a text it must match, a text it must not
MARKERS = [
    ('em dash', 'any', 'exact', 'text', pat('\u2014'),
     'It works \u2014 mostly.', 'It works - mostly.'),
    ('en dash', 'any', 'exact', 'text', pat('\u2013'),
     'Pages 3\u20135.', 'Pages 3-5.'),
    ('typographic quote', 'any', 'exact', 'text',
     pat('[\u2018-\u201f\u00ab\u00bb\u2039\u203a]'),
     'El a spus \u201eda\u201d, apoi \u00abnu\u00bb.', 'El a spus "da", apoi \'nu\'.'),
    ('emoji', 'any', 'exact', 'text',
     pat('[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF]'),
     'Done \u2705', 'Done.'),
    ('arrow', 'any', 'exact', 'text', pat('[\u2190-\u21ff\u27f0-\u27ff\u2900-\u297f]'),
     'draft \u2192 review', 'draft -> review'),
    ('ellipsis character', 'any', 'exact', 'text', pat('\u2026'),
     'Wait\u2026', 'Wait...'),
    ('box drawing', 'any', 'exact', 'text', pat('[\u2500-\u257f]'),
     '\u251c\u2500\u2500 src', '|-- src'),
    ('horizontal rule', 'any', 'exact', 'prose',
     pat(r'^[ \t]*(?:-{3,}|\*{3,}|_{3,})[ \t]*$', re.M),
     'The text.\n\n---\n\nNotes.', '| a | b |\n|---|---|\n| 1 | 2 |'),
    ('bold label', 'any', 'exact', 'prose',
     pat(r'^[ \t]*(?:[-*+]|\d+[.)])[ \t]+\*\*[^*\n]{1,80}\*\*', re.M),
     '- **Speed:** it is fast.', '- Speed: it is fast.'),
    ('bold text', 'any', 'exact', 'prose', bold_text,
     'This step is **very** important.', '- **Speed:** it is fast, and `**kwargs` pass through.'),
    ('Title Case heading', 'any', 'pattern', 'prose', title_case,
     '## What I Learned From the Study Group', '## What I learned from the study group'),
    ('tilde for about', 'any', 'pattern', 'text',
     pat(r'(?<![\w/\\.~-])~ ?\d(?!\d*\.\d+\.\d)'),
     'It takes ~5 minutes.', 'Open ~/.claude/CLAUDE.md.'),
    ('fragment run', 'any', 'pattern', 'prose', fragment_run,
     'No setup. No waiting. Just results.',
     'It runs fast. The cache keeps each result for an hour, so a repeated call returns at once.'),

    ('not-just contrast', 'en', 'pattern', 'prose',
     pat(r"\bnot (?:just|merely|only|simply)\b[^.;!?\n]{0,80}?\b(?:but|it's|it is|they're|they are)\b"
         r"|\b(?:it|this|that)(?: is not| isn't|'s not)\b[^.!?\n]{1,60}[.!?;,][ \t]+(?:it|this|that)(?:'s| is)\b",
         re.I),
     "It's not just a cache, it's a way of working.", 'The cache is not enabled by default.'),
    ('-ing tail', 'en', 'pattern', 'prose',
     pat(r',[ \t]+(?:ensuring|highlighting|showcasing|underscoring|emphasizing|reflecting'
         r'|making it|allowing you to|enabling|empowering)\b', re.I),
     'The cache stores results, ensuring fast responses.',
     'Ensuring fast responses took two changes.'),
    ('staged run-up', 'en', 'pattern', 'prose',
     pat(r"\bhere(?:'s| is| are) (?:what|how|the|a|an|my)\b", re.I),
     'Here is what changed.', 'The file is here.'),
    ('closing offer', 'en', 'pattern', 'prose',
     pat(r"\b(?:let me know|(?:i'm|i am|i'd be|i would be) happy to|want me to"
         r"|would you like me to|shall i|say so and i'll|say (?:so )?if|tell me if"
         r"|just say (?:so|the word)|i can also"
         r"|if\b[^.!?\n]{0,90}?,[ \t]+i(?:'ll| can| could| will))\b", re.I),
     'Let me know if you want the docs updated too.',
     'If you want the old name rejected, pass allow_abbrev=False. Our team is happy to help.'),
    ('serves as', 'en', 'pattern', 'prose',
     pat(r'\b(?:serves as|stands as|boasts|is a testament to'
         r'|plays an? (?:crucial|key|vital|pivotal|important) role)\b', re.I),
     'The library stands as a milestone.', 'Each row represents a run.'),
    ('arguing with no one', 'en', 'pattern', 'prose',
     pat(r"\b(?:to be clear|i'm not saying|don't get me wrong|a tempting approach"
         r"|one might be tempted|you might think|some might say|you may be wondering)\b", re.I),
     'You might think this is slow.', 'I think this is slow.'),
    ('vague connection', 'en', 'pattern', 'prose',
     pat(r'\b(?:associated with|tied to|in connection with)\b', re.I),
     'The error is associated with the cache.', 'The README links to the wiki.'),
    ('method narration', 'en', 'pattern', 'prose',
     pat(r"\b(?:while preserving|ensur(?:ed|ing) (?:that|consistency|correctness|no)"
         r"|nothing else(?: in the \w+)? (?:was|has been) (?:touched|changed|modified)"
         r"|no (?:other|unrelated) (?:files|changes|code) (?:were|was|are|is)"
         r"|i (?:made sure|double-checked|took care)"
         r"|carefully (?:reviewed|checked|verified|preserved))\b", re.I),
     'I carefully reviewed every call site.', 'I renamed the option in csvsum.py.'),
    ('restated context', 'en', 'pattern', 'prose',
     pat(r"\b(?:as you (?:said|noted|mentioned|pointed out|know)|you mentioned that"
         r"|as we (?:discussed|agreed))\b", re.I),
     'As you mentioned, the cache is slow.', 'The cache is slow.'),
    ('recap heading', 'en', 'pattern', 'prose',
     pat(r'^#{1,6}[ \t]+(?:\d+[.)][ \t]+)?(?:summary|in short|in summary|key takeaways?'
         r'|takeaways?|tl;dr|conclusion|recap|the bottom line|bottom line|wrapping up|to sum up)\b',
         re.I | re.M),
     '## Key takeaways\n\n- An index is a sorted structure.', 'In short, an index speeds up reads.'),

    ('ro contrast', 'ro', 'pattern', 'prose',
     ro(r'\bnu (?:este |e |sunt |înseamnă |reprezintă )?(?:doar|numai)\b[^.;!?\n]{0,90}?\bci\b'
        r'|\bnu (?:era|este|e|sunt|erau|a fost)\b[^.;!?\n]{1,70},[ \t]+ci\b'
        r'|\bnu atât\b[^.;!?\n]{1,60},[ \t]+cât\b'),
     'Nu este doar un instrument, ci un mod de lucru.', 'Nu am rulat testele, ci le-am citit.'),
    ('ro gerund tail', 'ro', 'pattern', 'prose',
     ro(r',[ \t]+(?:subliniind|evidențiind|reflectând|demonstrând|asigurând|garantând'
        r'|contribuind|consolidând|ilustrând)\b'),
     'Căutarea verifică și descrierile, asigurând rezultate mai bune.',
     'Am rulat testele folosind unittest.'),
    ('ro staged run-up', 'ro', 'pattern', 'prose',
     ro(r'\b(?:iată|uite) (?:ce|cum|care|câteva|cele|de ce|pe scurt)\b'
        r'|\bhai să (?:vedem|luăm|începem|trecem)\b|\bmai jos (?:găsești|găsiți|ai|aveți)\b'
        r'|\b(?:găsești|găsiți)\b[^.!?\n]{0,40}\bmai jos\b'),
     'Iată ce s-a schimbat.', 'Lista de mai jos arată ce s-a schimbat.'),
    ('ro closing offer', 'ro', 'pattern', 'prose',
     ro(r'\bdacă\b[^.!?\n]{0,90}?,[ \t]+(?:(?:îți|ți-l|ți-o|îl|o|le|mai|și) )?'
        r'(?:pot (?:să )?(?:adăuga|adapta|ajusta|rescrie|scurta|extinde|reface|schimba|modifica'
        r'|completa|scrie|pregăti|actualiza|elimina|scoate|face|trece)'
        r'|adaug|fac|schimb|modific|actualizez|scriu|rescriu|scurtez|refac|ajustez|trec'
        r'|pregătesc|completez|extind|adaptez)\b'
        r'|\bspune-mi (?:dacă|și|ce|cum)\b|\bdă-mi de știre\b|\bdă-mi un semn\b'
        r'|\bvrei să (?:îți|ți|îl|o|le|mai|fac|adaug|continui|actualizez|și)\b[^.?!\n]{0,80}\?'),
     'Dacă anunțul merge doar la unii dintre ei, îl pot adapta.',
     'Dacă vrei numele vechi respins, adaugă allow_abbrev=False. Nu ezita să ne scrii.'),
    ('ro arguing with no one', 'ro', 'pattern', 'prose',
     ro(r'(?:^|(?<=[.!?] ))sună (?:\w+ ){0,2}\w+, dar\b', re.M),
     'Sună banal, dar diferența a fost uriașă.', 'Alarma sună la ora șase, dar nu o aude nimeni.'),
    ('ro recap heading', 'ro', 'pattern', 'prose',
     ro(r'^#{1,6}[ \t]+(?:\d+[.)][ \t]+)?(?:pe scurt|în concluzie|concluzi[ei]|rezumat'
        r'|recapitulare|în esență)\b', re.M),
     '## Pe scurt\n\n- Indexul este o structură sortată.', 'Pe scurt, indexul ajută la citire.'),
]

STOPWORDS = {
    'en': set('the and is of to for that with in it this are you on'.split()),
    'ro': set('și în este care pentru să cu la de nu se un o pe că mai din sau sunt'.split()),
}


def language(text):
    words = re.findall(r'[^\W\d_]+', prose(text).lower().replace('ş', 'ș'))
    hits = {lang: sum(1 for w in words if w in stop) for lang, stop in STOPWORDS.items()}
    return max(hits, key=hits.get)


def score(text, lang, proper=()):
    """Spans of every marker that applies to a text in this language."""
    views = {'text': text, 'prose': prose(text)}
    return {name: find(views[where], proper)
            for name, mlang, kind, where, find, hit, miss in MARKERS
            if mlang in ('any', lang)}


def selftest():
    failed = 0
    for name, lang, kind, where, find, hit, miss in MARKERS:
        ok = bool(find(prose(hit) if where == 'prose' else hit)) and \
            not find(prose(miss) if where == 'prose' else miss)
        failed += not ok
        print('%-5s %-22s %-4s %s' % ('ok' if ok else 'FAIL', name, lang, kind))
    langs = [m[1] for m in MARKERS]
    kinds = [m[2] for m in MARKERS]
    print('%d markers: %d any, %d en, %d ro; %d exact, %d patterns; %d failed' % (
        len(MARKERS), langs.count('any'), langs.count('en'), langs.count('ro'),
        kinds.count('exact'), kinds.count('pattern'), failed))
    return failed


def snapshot(root):
    out = {}
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ('.git', '__pycache__', '.pytest_cache')]
        for name in files:
            path = os.path.join(folder, name)
            with open(path, 'rb') as f:
                out[os.path.relpath(path, root).replace(os.sep, '/')] = f.read()
    return out


def run_one(exe, out, job):
    task = job['task']
    before = None
    cwd = job['cwd']
    if cwd is None:
        cwd = os.path.join(out, 'work', job['run'])
        shutil.rmtree(cwd, ignore_errors=True)
        os.makedirs(cwd)
        for rel, body in (task['files'] or {}).items():
            path = os.path.join(cwd, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8', newline='\n') as f:
                f.write(body if isinstance(body, str) else '\n'.join(body) + '\n')
        before = snapshot(cwd)

    cmd = [exe, '-p', '--output-format', 'stream-json', '--verbose', '--no-session-persistence']
    if job['model']:
        cmd += ['--model', job['model']]
    if task['tools']:
        cmd += ['--allowedTools'] + task['tools'].split()
    env = dict(os.environ)
    env.pop('CLAUDECODE', None)  # lets the script start from inside a Claude Code session
    if job['variant'] == 'installed':
        env.pop('CLAUDE_CODE_DISABLE_CLAUDE_MDS', None)
    else:
        env['CLAUDE_CODE_DISABLE_CLAUDE_MDS'] = '1'
        if job['vpath']:
            cmd += ['--append-system-prompt-file', job['vpath']]

    rec = {k: job[k] for k in ('run', 'model', 'variant', 'k', 'cli')}
    rec.update(task=task['id'], lang=task['lang'], expect=task['expect'], proper=task['proper'])
    started = time.time()
    try:
        proc = subprocess.run(cmd, input=task['prompt'], cwd=cwd, env=env, capture_output=True,
                              text=True, encoding='utf-8', errors='replace', timeout=TIMEOUT)
        stdout, error = proc.stdout, proc.stderr[-500:].strip() if proc.returncode else ''
    except subprocess.TimeoutExpired:
        stdout, error = '', 'no answer after %d seconds' % TIMEOUT
    rec['seconds'] = round(time.time() - started, 1)

    parts = []
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get('type') == 'system' and event.get('subtype') == 'init':
            rec['model_used'] = event.get('model')
        elif event.get('type') == 'assistant':
            content = (event.get('message') or {}).get('content')
            for block in content if isinstance(content, list) else []:
                if block.get('type') == 'text' and block.get('text', '').strip():
                    parts.append(block['text'].strip())
        elif event.get('type') == 'result':
            usage = event.get('usage') or {}
            rec['cost_usd'] = event.get('total_cost_usd')
            rec['tokens_out'] = usage.get('output_tokens')
            rec['tokens_in'] = sum(usage.get(k) or 0 for k in (
                'input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens'))
            if event.get('is_error'):
                error = error or str(event.get('result'))[:500]
    text = '\n\n'.join(parts)
    if not text and not error:
        error = 'no text in the output'
    rec['error'] = error
    if before is not None:
        after = snapshot(cwd)
        rec['files'] = {
            'changed': sorted(p for p in before if p in after and after[p] != before[p]),
            'created': sorted(p for p in after if p not in before),
            'deleted': sorted(p for p in before if p not in after),
        }
    for folder, ext, body in (('texts', '.txt', text), ('raw', '.jsonl', stdout)):
        os.makedirs(os.path.join(out, folder), exist_ok=True)
        with open(os.path.join(out, folder, job['run'] + ext), 'w', encoding='utf-8',
                  newline='\n') as f:
            f.write(body)
    return rec


def load_runs(out):
    path = os.path.join(out, 'runs.jsonl')
    if not os.path.exists(path):
        return []
    runs = {}
    with open(path, encoding='utf-8') as f:
        for line in f:
            if line.strip():
                rec = json.loads(line)
                runs[rec['run']] = rec  # a rerun replaces the earlier record
    return list(runs.values())


def compare(base, other):
    if min(base) == max(base) == min(other) == max(other):
        return 'same'
    if max(base) < min(other) or max(other) < min(base):
        return '%+.2f' % (sum(other) / len(other) - sum(base) / len(base))
    return 'no result'


def cell(values, digits=2):
    return '%.*f [%d-%d]' % (digits, sum(values) / len(values), min(values), max(values))


def passes(runs):
    """One unit per variant and run number: the sums over all the tasks of that pass."""
    tasks = set(r['task'] for r in runs)
    grouped = {}
    for r in runs:
        grouped.setdefault((r['variant'], r['k']), []).append(r)
    units = []
    for (variant, k), rs in grouped.items():
        if set(r['task'] for r in rs) == tasks:  # a pass that lacks a task would sum to less
            keys = set.intersection(*(set(r['values']) for r in rs))
            units.append({'variant': variant,
                          'values': {key: sum(r['values'][key] for r in rs) for key in keys}})
    return units


def table(title, units, variants, names):
    """One block: a row per measure, a column per variant, then each variant against the base."""
    by = {v: [u for u in units if u['variant'] == v] for v in variants}
    by = {v: us for v, us in by.items() if us}
    if not by:
        return
    base = 'none' if 'none' in by else next(iter(by))
    others = [v for v in by if v != base]
    print('\n== %s: %s' % (title, ', '.join('%s %d' % (v, len(us)) for v, us in by.items())))
    print(''.ljust(24) + ''.join(v.ljust(22) for v in by) +
          ''.join(('%s vs %s' % (v, base)).ljust(22) for v in others))
    for label in ['words', 'all markers'] + names + ['expected string', 'language as asked']:
        if not all(label in u['values'] for us in by.values() for u in us):
            continue
        got = {v: [u['values'][label] for u in us] for v, us in by.items()}
        print(label.ljust(24) + ''.join(cell(got[v], 0 if label == 'words' else 2).ljust(22) for v in by) +
              ''.join(compare(got[base], got[v]).ljust(22) for v in others))


def report(out):
    runs = load_runs(out)
    if not runs:
        sys.exit('no runs.jsonl in ' + out)
    failed = [r for r in runs if r['error']]
    runs = [r for r in runs if not r['error']]
    for r in runs:
        with open(os.path.join(out, 'texts', r['run'] + '.txt'), encoding='utf-8') as f:
            r['text'] = f.read()
        r['spans'] = score(r['text'], r['lang'], set(w.lower() for w in r['proper']))
        r['words'] = len(r['text'].split())
        r['detected'] = language(r['text'])
        r['model'] = r['model'] or 'default'
        r['values'] = {name: len(spans) for name, spans in r['spans'].items()}
        r['values'].update({'all markers': sum(r['values'].values()), 'words': r['words'],
                            'language as asked': int(r['detected'] == r['lang'])})
        if r['expect']:
            r['values']['expected string'] = int(r['expect'] in r['text'])
    runs.sort(key=lambda r: (r['model'], r['lang'], r['task'], r['variant'], r['k']))

    print('%d runs scored, %d failed' % (len(runs), len(failed)))
    for r in failed:
        print('failed  %s  %s' % (r['run'], r['error'].replace('\n', ' ')[:160]))

    print('\n== every run')
    print('%-22s %-4s %-12s %-12s %2s %6s %5s %7s  %s' % (
        'model', 'lang', 'task', 'variant', 'k', 'words', 'reply', 'seconds', 'markers'))
    for r in runs:
        found = ', '.join('%s %d' % (n, len(s)) for n, s in r['spans'].items() if s)
        print('%-22s %-4s %-12s %-12s %2d %6d %5s %7s  %s' % (
            r['model'], r['lang'], r['task'], r['variant'], r['k'], r['words'], r['detected'],
            r['seconds'], found or '-'))

    def ordered(key):
        return list(dict.fromkeys(r[key] for r in runs))

    variants = ordered('variant')
    for model in ordered('model'):
        for lang in ordered('lang'):
            group = [r for r in runs if r['model'] == model and r['lang'] == lang]
            if not group:
                continue
            names = [m[0] for m in MARKERS if m[1] in ('any', lang)]
            table('%s | %s | all tasks, summed per pass | passes' % (model, lang),
                  passes(group), variants, names)
            for task in ordered('task'):
                part = [r for r in group if r['task'] == task]
                table('%s | %s | %s | runs' % (model, lang, task), part, variants,
                      [n for n in names if any(r['spans'][n] for r in part)])

    verdicts = {}
    path = os.path.join(out, 'verdicts.tsv')
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            for line in f:
                cols = line.rstrip('\n').split('\t')
                if len(cols) >= 4 and cols[3] in ('ok', 'bad'):
                    verdicts[(cols[0], cols[1], cols[2])] = cols[3]
    tally = {}
    with open(os.path.join(out, 'matches.tsv'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('file\tmarker\tstart\tverdict\tlang\tmodel\tvariant\tmatch in context\n')
        for name in [m[0] for m in MARKERS]:
            for r in runs:
                text = r['text']
                for a, b in r['spans'].get(name, ()):
                    verdict = verdicts.get((r['run'], name, str(a)), '')
                    context = text[max(0, a - 70):a] + '[[' + text[a:b] + ']]' + text[b:b + 70]
                    f.write('\t'.join([
                        r['run'], name, str(a), verdict, r['lang'], r['model'], r['variant'],
                        context.replace('\t', ' ').replace('\n', ' / ')]) + '\n')
                    t = tally.setdefault((name, r['lang']), {'': 0, 'ok': 0, 'bad': 0})
                    t[verdict] += 1
    print('\n== precision of each marker (matches.tsv holds every match; verdicts.tsv the verdicts)')
    print('%-22s %-4s %8s %8s %8s  %s' % ('marker', 'lang', 'matches', 'judged', 'correct', 'precision'))
    for name, mlang in [(m[0], m[1]) for m in MARKERS]:
        for lang in ordered('lang'):
            if mlang not in ('any', lang):
                continue
            t = tally.get((name, lang), {'': 0, 'ok': 0, 'bad': 0})
            judged = t['ok'] + t['bad']
            print('%-22s %-4s %8d %8d %8d  %s' % (
                name, lang, judged + t[''], judged, t['ok'],
                '%.0f%%' % (100.0 * t['ok'] / judged) if judged else 'not measured'))

    print('\n== usage, as reported by claude')
    for model in ordered('model'):
        group = [r for r in runs + failed if (r['model'] or 'default') == model]
        cost = [r['cost_usd'] for r in group if r.get('cost_usd') is not None]
        print('%-22s %4d runs  %9d tokens out  %11d tokens in  %s' % (
            model, len(group), sum(r.get('tokens_out') or 0 for r in group),
            sum(r.get('tokens_in') or 0 for r in group),
            '%.2f USD' % sum(cost) if cost else 'cost not reported'))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('prompt', nargs='?', help='one task, run in the current directory')
    ap.add_argument('--tasks', help='JSON file with the fixed set of tasks')
    ap.add_argument('--model', action='append',
                    help="model to run, repeatable (default: the session's model)")
    ap.add_argument('--variant', action='append',
                    help='installed, none or NAME=PATH, repeatable (default: installed and none)')
    ap.add_argument('-n', type=int, default=5, help='runs per cell (default 5)')
    ap.add_argument('--out', help='folder that keeps the texts, the records and the work folders')
    ap.add_argument('--jobs', type=int, default=1, help='runs in parallel (default 1)')
    ap.add_argument('--rescore', metavar='DIR',
                    help='score the texts saved in DIR again, with no model call')
    ap.add_argument('--selftest', action='store_true',
                    help='run the positive and the negative example of every marker')
    ap.add_argument('--expect', help='literal string each run must contain')
    ap.add_argument('--tools', help='space-separated --allowedTools value')
    ap.add_argument('--proper', default='',
                    help='space-separated proper nouns to exempt from the Title Case check')
    args = ap.parse_args()

    if args.selftest:
        sys.exit(1 if selftest() else 0)
    if args.rescore:
        return report(args.rescore)
    if bool(args.prompt) == bool(args.tasks):
        ap.error('give one prompt or --tasks FILE')

    exe = shutil.which('claude')
    if exe is None:
        sys.exit('claude is not on PATH')
    cli = subprocess.run([exe, '--version'], capture_output=True, text=True).stdout.strip()
    out = os.path.abspath(args.out or os.path.join(
        os.path.expanduser('~'), 'check-claude-code-runs', time.strftime('%Y%m%d-%H%M%S')))
    os.makedirs(out, exist_ok=True)

    if args.tasks:
        with open(args.tasks, encoding='utf-8') as f:
            listed = json.load(f)
    else:
        listed = [{'id': 'prompt', 'prompt': args.prompt}]
    tasks = []
    for t in listed:
        prompts = t['prompt'] if isinstance(t['prompt'], dict) else {language(t['prompt']): t['prompt']}
        for lang, prompt in prompts.items():
            tasks.append({'id': t['id'], 'lang': lang, 'prompt': prompt,
                          'tools': t.get('tools', args.tools), 'files': t.get('files'),
                          'expect': t.get('expect', args.expect),
                          'proper': t.get('proper', args.proper.split())})

    variants = []
    for v in args.variant or ['installed', 'none']:
        name, _, path = v.partition('=')
        if not path:
            if name not in ('installed', 'none'):
                ap.error('--variant takes installed, none or NAME=PATH')
            variants.append((name, None))
            continue
        with open(path, encoding='utf-8') as f:
            body = f.read()
        block = re.search(r'^````markdown\n(.*?)\n````[ \t]*$', body, re.M | re.S)
        os.makedirs(os.path.join(out, 'variants'), exist_ok=True)
        vpath = os.path.join(out, 'variants', name + '.md')
        with open(vpath, 'w', encoding='utf-8', newline='\n') as f:
            f.write((block.group(1) if block else body.rstrip('\n')) + '\n')
        variants.append((name, vpath))

    done = set(r['run'] for r in load_runs(out) if not r['error'])
    jobs = []
    for k in range(1, args.n + 1):
        for task in tasks:
            for model in args.model or [None]:
                for name, vpath in variants:
                    run = '%s__%s__%s.%s__%d' % (model or 'default', name, task['id'], task['lang'], k)
                    if run not in done:
                        jobs.append({'run': run, 'model': model, 'variant': name, 'vpath': vpath,
                                     'task': task, 'k': k, 'cli': cli,
                                     'cwd': None if args.tasks else os.getcwd()})
    sys.stderr.write('%d runs to do, %d already kept in %s\n' % (len(jobs), len(done), out))

    lock = threading.Lock()

    def work(job):
        rec = run_one(exe, out, job)
        with lock:
            with open(os.path.join(out, 'runs.jsonl'), 'a', encoding='utf-8', newline='\n') as f:
                f.write(json.dumps(rec, ensure_ascii=False) + '\n')
            sys.stderr.write('%s  %ss  %s\n' % (rec['run'], rec['seconds'], rec['error'] or 'ok'))

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        list(pool.map(work, jobs))
    report(out)


if __name__ == '__main__':
    main()
