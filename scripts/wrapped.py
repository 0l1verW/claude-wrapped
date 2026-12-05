#!/usr/bin/env python3
"""Claude Wrapped: turns a year of Claude history into a story page.

Reads Claude Code session logs (~/.claude/projects/**/*.jsonl, or $CLAUDE_CONFIG_DIR)
and, optionally, a claude.ai data export (zip, folder, or conversations.json).
Standard library only. Read-only. Nothing is uploaded.

Usage:
  python3 wrapped.py [--chat EXPORT] [--year 2026] [--name Alex] [--tz Europe/Berlin]
                    [--out DIR] [--no-open] [--no-code] [--demo]
"""
import argparse, collections, datetime as dt, glob, io, json, os, random, re, sys, webbrowser, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, '..', 'assets', 'story.html')
GAP_MIN = 10            # gaps longer than this many minutes don't count as active time
NOVEL_WORDS = 90_000    # words in an average novel

LANGS = {
    'py': 'Python', 'ipynb': 'Python', 'ts': 'TypeScript', 'tsx': 'TypeScript', 'js': 'JavaScript',
    'jsx': 'JavaScript', 'mjs': 'JavaScript', 'cjs': 'JavaScript', 'go': 'Go', 'rs': 'Rust', 'rb': 'Ruby',
    'java': 'Java', 'kt': 'Kotlin', 'swift': 'Swift', 'c': 'C', 'h': 'C', 'cpp': 'C++', 'cc': 'C++',
    'hpp': 'C++', 'cs': 'C#', 'php': 'PHP', 'dart': 'Dart', 'lua': 'Lua', 'r': 'R', 'jl': 'Julia',
    'ex': 'Elixir', 'exs': 'Elixir', 'scala': 'Scala', 'zig': 'Zig', 'vue': 'Vue', 'svelte': 'Svelte',
    'html': 'HTML', 'css': 'CSS', 'scss': 'CSS', 'md': 'Markdown', 'mdx': 'Markdown', 'json': 'JSON',
    'yaml': 'YAML', 'yml': 'YAML', 'toml': 'TOML', 'sql': 'SQL', 'sh': 'Shell', 'bash': 'Shell',
    'zsh': 'Shell', 'ps1': 'PowerShell', 'tf': 'Terraform', 'tex': 'LaTeX', 'csv': 'CSV',
}

THEMES = [  # (label, keywords) used to tag what a session or chat was about
    ('Building features', r'\b(add|implement|build|create|feature|component|endpoint|page)\b'),
    ('Bug hunting', r'\b(bug|error|fix|broken|crash|fails?|failing|traceback|exception|doesn.t work)\b'),
    ('Refactoring', r'\b(refactor|clean ?up|rename|simplify|restructure|reorgani[sz]e)\b'),
    ('Writing', r'\b(write|draft|email|essay|blog|post|letter|rewrite|proofread|tone)\b'),
    ('Learning', r'\b(explain|what is|how does|why does|understand|teach|learn)\b'),
    ('Data & analysis', r'\b(data|csv|excel|chart|analy[sz]e|query|sql|dashboard|stats?)\b'),
    ('Design', r'\b(design|ui|ux|layout|css|color|font|figma|mockup|style)\b'),
    ('Ops & infra', r'\b(deploy|docker|ci|pipeline|server|kubernetes|aws|config|install)\b'),
    ('Testing', r'\b(tests?|pytest|jest|coverage|spec|unit test)\b'),
    ('Planning', r'\b(plan|roadmap|strategy|brainstorm|ideas?|outline)\b'),
]
THEMES = [(n, re.compile(p, re.I)) for n, p in THEMES]

RECEIPTS = {
    'please': re.compile(r'\b(please|pls|plz|bitte)\b', re.I),
    'thanks': re.compile(r'\b(thanks?|thank you|thx|ty|danke)\b', re.I),
    'sorry': re.compile(r'\b(sorry|my bad|oops)\b', re.I),
    'wow': re.compile(r'\b(wow|amazing|awesome|perfect|nice|great job|love it)\b', re.I),
    'again': re.compile(r'\b(still (not|doesn.t|broken)|again|same error|didn.t work)\b', re.I),
}
YOU_RIGHT = re.compile(r"you('| a)re (absolutely|totally|completely) right", re.I)
NOISE = re.compile(r'^\s*<(system-reminder|local-command|command-(message|args|stdout)|user-prompt-submit-hook)', re.I)
SLASH = re.compile(r'<command-name>\s*(/[\w:.-]+)')


def log(*a):
    print('[wrapped]', *a, file=sys.stderr, flush=True)


def words(t):
    return len(t.split())


class Agg:
    """Everything both readers feed into. Times are local datetimes."""
    def __init__(s):
        s.minutes = set()                 # active wall-clock minutes (union across sessions)
        s.days = collections.Counter()    # date -> prompts
        s.day_minutes = collections.Counter()
        s.hours = [0] * 24
        s.weekdays = [0] * 7
        s.prompts = 0
        s.words_you = 0
        s.words_claude = 0
        s.first_prompt = None             # (datetime, text, source)
        s.models = collections.Counter()
        s.model_months = collections.defaultdict(collections.Counter)  # month (1-12) -> model -> replies
        s.tools = collections.Counter()
        s.skills = collections.Counter()
        s.slash = collections.Counter()
        s.mcp = collections.Counter()
        s.langs = collections.Counter()
        s.projects = collections.Counter()  # project -> active minutes
        s.themes = collections.Counter()
        s.receipts = collections.Counter()
        s.tokens = collections.Counter()
        s.sessions = 0
        s.session_minutes = []
        s.subagents = 0
        s.files_touched = set()
        s.chat = None                     # filled by the export reader

    def prompt(s, when, text, source):
        s.prompts += 1
        s.days[when.date()] += 1
        s.hours[when.hour] += 1
        s.weekdays[when.weekday()] += 1
        s.words_you += words(text)
        for k, rx in RECEIPTS.items():
            if rx.search(text):
                s.receipts[k] += 1
        clean = text.strip()
        if clean and (s.first_prompt is None or when < s.first_prompt[0]):
            s.first_prompt = (when, clean[:280], source)

    def activity(s, stamps):
        """stamps: sorted datetimes of one session. Adds gap-capped active minutes."""
        total = 0
        for a, b in zip(stamps, stamps[1:]):
            gap = (b - a).total_seconds() / 60
            if gap <= 0:
                continue
            add = min(gap, GAP_MIN)
            total += add
            start = b - dt.timedelta(minutes=add)
            m = int(start.timestamp() // 60)
            for i in range(m, int(b.timestamp() // 60) + 1):
                s.minutes.add(i)
            s.day_minutes[b.date()] += add
        return total


# ---------------------------------------------------------------- Claude Code

def parse_ts(v, tz):
    if not v:
        return None
    try:
        t = dt.datetime.fromisoformat(str(v).replace('Z', '+00:00'))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.timezone.utc)
    return t.astimezone(tz)


def human_text(content):
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return None
    parts = []
    for b in content:
        if not isinstance(b, dict):
            continue
        if b.get('type') == 'tool_result':
            return None
        if b.get('type') == 'text' and isinstance(b.get('text'), str):
            parts.append(b['text'])
    keep = [p for p in parts if not NOISE.match(p)]
    return '\n'.join(keep) if keep else None


def project_name(cwd, folder):
    if cwd:
        root = re.split(r'[\\/]\.claude[\\/]worktrees[\\/]', cwd)[0]
        name = os.path.basename(root.rstrip('/\\'))
        if name:
            return name
    return folder.split('-')[-1] or folder


def scan_code(agg, year, tz):
    base = os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude')
    files = glob.glob(os.path.join(base, 'projects', '**', '*.jsonl'), recursive=True)
    if not files:
        return {'found': False, 'files': 0}
    log(f'scanning {len(files)} Claude Code session files')
    seen_msg = set()
    first_day = None
    for n, f in enumerate(files, 1):
        if n % 200 == 0:
            log(f'  {n}/{len(files)}')
        is_sub = f'{os.sep}subagents{os.sep}' in f
        if is_sub:
            agg.subagents += 1
        folder = f.split(f'{os.sep}projects{os.sep}')[-1].split(os.sep)[0]
        stamps, cwd, text_blob, prompts = [], None, [], 0
        try:
            fh = open(f, encoding='utf-8', errors='replace')
        except OSError:
            continue
        with fh:
            for line in fh:
                if '"user"' not in line and '"assistant"' not in line:
                    continue
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                kind = o.get('type')
                if kind not in ('user', 'assistant'):
                    continue
                t = parse_ts(o.get('timestamp'), tz)
                if not t or t.year != year:
                    continue
                stamps.append(t)
                cwd = cwd or o.get('cwd')
                msg = o.get('message') or {}
                if kind == 'user' and not is_sub and not o.get('isMeta'):
                    raw = msg.get('content')
                    if isinstance(raw, str) and '<command-name>' in raw:
                        m = SLASH.search(raw)
                        if m:
                            agg.slash[m.group(1)] += 1
                        continue
                    txt = human_text(raw)
                    if txt and txt.strip():
                        prompts += 1
                        agg.prompt(t, txt, 'Claude Code')
                        text_blob.append(txt[:500])
                elif kind == 'assistant':
                    mid = msg.get('id') or o.get('uuid')
                    dup = mid in seen_msg
                    seen_msg.add(mid)
                    model = msg.get('model')
                    if model and not model.startswith('<') and not dup:
                        agg.models[model] += 1
                        agg.model_months[t.month][model] += 1
                    u = msg.get('usage') or {}
                    if not dup:
                        for k in ('input_tokens', 'output_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens'):
                            if isinstance(u.get(k), int):
                                agg.tokens[k] += u[k]
                    for b in msg.get('content') or []:
                        if not isinstance(b, dict):
                            continue
                        if b.get('type') == 'text' and not dup:
                            tx = b.get('text') or ''
                            agg.words_claude += words(tx)
                            if YOU_RIGHT.search(tx):
                                agg.receipts['youre_right'] += 1
                        if b.get('type') == 'tool_use' and not dup:
                            name = b.get('name') or '?'
                            inp = b.get('input') or {}
                            if name.startswith('mcp__'):
                                agg.mcp[name.split('__')[1]] += 1
                                name = 'MCP'
                            agg.tools[name] += 1
                            if name == 'Skill' and inp.get('skill'):
                                agg.skills[str(inp['skill'])] += 1
                            fp = inp.get('file_path') or inp.get('notebook_path')
                            if fp and name in ('Write', 'Edit', 'MultiEdit', 'NotebookEdit'):
                                agg.files_touched.add(fp)
                                ext = fp.rsplit('.', 1)[-1].lower() if '.' in os.path.basename(fp) else ''
                                if ext in LANGS:
                                    agg.langs[LANGS[ext]] += 1
        if is_sub or not stamps:
            continue
        stamps.sort()
        mins = agg.activity(stamps)
        agg.sessions += 1
        agg.session_minutes.append(mins)
        agg.projects[project_name(cwd, folder)] += mins
        tag_themes(agg, ' '.join(text_blob))
        d = stamps[0].date()
        first_day = d if first_day is None or d < first_day else first_day
    return {'found': True, 'files': len(files), 'first_day': first_day.isoformat() if first_day else None}


def tag_themes(agg, blob):
    if not blob:
        return
    best = max(THEMES, key=lambda th: len(th[1].findall(blob)))
    if best[1].search(blob):
        agg.themes[best[0]] += 1


# ---------------------------------------------------------------- claude.ai export

def load_export(path):
    path = os.path.expanduser(path)
    if os.path.isdir(path):
        for root, _, names in os.walk(path):
            if 'conversations.json' in names:
                proj = os.path.join(root, 'projects.json')
                with open(os.path.join(root, 'conversations.json'), encoding='utf-8') as fh:
                    convs = json.load(fh)
                projs = json.load(open(proj, encoding='utf-8')) if os.path.exists(proj) else None
                return convs, projs
        raise ValueError(f'no conversations.json inside {path}')
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            cn = next((n for n in names if n.endswith('conversations.json')), None)
            if not cn:
                raise ValueError('this zip has no conversations.json; is it the claude.ai export?')
            pn = next((n for n in names if n.endswith('projects.json')), None)
            convs = json.loads(z.read(cn).decode('utf-8'))
            projs = json.loads(z.read(pn).decode('utf-8')) if pn else None
            return convs, projs
    with open(path, encoding='utf-8') as fh:
        return json.load(fh), None


def msg_text(m):
    parts = [b.get('text', '') for b in (m.get('content') or []) if isinstance(b, dict) and b.get('type') == 'text']
    if any(parts):
        return '\n'.join(parts)
    return m.get('text') or ''


def scan_chat(agg, path, year, tz):
    convs, projs = load_export(path)
    if isinstance(convs, dict):
        convs = convs.get('conversations') or []
    c = {'chats': 0, 'messages': 0, 'files': 0, 'artifacts': 0, 'projects': 0, 'longest': None}
    for conv in convs:
        msgs = conv.get('chat_messages') or []
        stamps, n_in_year, blob = [], 0, []
        for m in msgs:
            t = parse_ts(m.get('created_at'), tz)
            if not t or t.year != year:
                continue
            n_in_year += 1
            stamps.append(t)
            txt = msg_text(m)
            if m.get('sender') == 'human':
                if txt.strip():
                    agg.prompt(t, txt, 'Claude app')
                    blob.append(txt[:500])
                c['files'] += len(m.get('attachments') or []) + len(m.get('files') or [])
            else:
                cm = m.get('model') or conv.get('model')
                if isinstance(cm, str) and cm.startswith('claude'):
                    agg.models[cm] += 1
                    agg.model_months[t.month][cm] += 1
                agg.words_claude += words(txt)
                if YOU_RIGHT.search(txt):
                    agg.receipts['youre_right'] += 1
                c['artifacts'] += txt.count('<antArtifact') + sum(
                    1 for b in (m.get('content') or []) if isinstance(b, dict) and b.get('type') == 'tool_use'
                    and 'artifact' in str(b.get('name', '')))
        if not n_in_year:
            continue
        c['chats'] += 1
        c['messages'] += n_in_year
        stamps.sort()
        agg.activity(stamps)
        tag_themes(agg, ' '.join(blob))
        if not c['longest'] or n_in_year > c['longest']['messages']:
            c['longest'] = {'title': (conv.get('name') or 'Untitled chat')[:80], 'messages': n_in_year}
    if projs:
        for p in projs:
            t = parse_ts(p.get('created_at'), tz)
            if t and t.year == year:
                c['projects'] += 1
    agg.chat = c
    log(f"read {c['chats']} chats from the export")
    return c


# ---------------------------------------------------------------- stats

def fmt_day(d, with_weekday=False):
    s = f"{d.strftime('%B')} {d.day}"
    return f"{d.strftime('%A')}, {s}" if with_weekday else s


def pretty_model(m):
    m = re.sub(r'-\d{8}$', '', m).replace('claude-', '')
    parts = m.split('-')
    family = next((p for p in parts if p.isalpha()), parts[0])
    ver = '.'.join(p for p in parts if p.isdigit())
    return f'Claude {family.capitalize()} {ver}'.strip()


def merge_models(counter):
    """Same model under different ids (date suffixes, aliases) -> one pretty name."""
    out = collections.Counter()
    for m, c in counter.items():
        out[pretty_model(m)] += c
    return out


def model_list(counter):
    merged = merge_models(counter)
    total = sum(merged.values()) or 1
    return [{'name': n, 'count': c, 'share': round(c / total * 100, 1)} for n, c in merged.most_common(10)]


def streak(days):
    best = cur = 0
    best_end = prev = None
    for d in sorted(days):
        cur = cur + 1 if prev and (d - prev).days == 1 else 1
        if cur > best:
            best, best_end = cur, d
        prev = d
    start = best_end - dt.timedelta(days=best - 1) if best_end else None
    return best, start, best_end


def clock_label(h):
    return ('Night owl' if h < 5 else 'Early bird' if h < 9 else 'Morning person' if h < 12
            else 'Afternoon regular' if h < 17 else 'Evening builder' if h < 21 else 'Night owl')


PERSONAS = {
    'architect': ('The Architect', 'You build in long, deliberate sessions and leave whole systems behind.'),
    'sprinter': ('The Sprinter', 'Short bursts, fast turns, ship and move on. You never let a session get stale.'),
    'polymath': ('The Polymath', 'Many projects, many languages, one restless curiosity.'),
    'conductor': ('The Conductor', 'You hand out the parts: subagents, skills and tools all play from your score.'),
    'confidant': ('The Confidant', 'For you Claude is a thinking partner first: long chats, big questions.'),
    'nightshift': ('The Night Shift', 'Your best ideas arrive after dark, and so does Claude.'),
    'devotee': ('The Devotee', 'Day after day after day. Your streak speaks for itself.'),
    'diplomat': ('The Diplomat', 'Please, thank you, well done. Probably the politest person Claude worked with this year.'),
}


def persona(a, st):
    p = max(a.prompts, 1)
    night = sum(a.hours[h] for h in (*range(21, 24), *range(0, 5))) / p
    avg_sess = sum(a.session_minutes) / len(a.session_minutes) if a.session_minutes else 0
    chat_share = (a.chat or {}).get('messages', 0) / max(1, (a.chat or {}).get('messages', 0) + a.prompts * 2)
    deleg = (a.tools.get('Task', 0) + a.tools.get('Agent', 0) + sum(a.skills.values()) + a.tools.get('MCP', 0)) / max(1, sum(a.tools.values()))
    score = {
        'architect': min(avg_sess / 60, 1.5),
        'sprinter': 1.2 if 0 < avg_sess < 12 and a.sessions > 20 else 0.2,
        'polymath': min((len(a.projects) / 12 + len(a.langs) / 8), 1.6),
        'conductor': deleg * 6,
        'confidant': chat_share * 2.2,
        'nightshift': night * 3,
        'devotee': st['streak'] / 21,
        'diplomat': (a.receipts['please'] + a.receipts['thanks']) / p * 4,
    }
    key = max(score, key=score.get)
    code = ''.join([
        'N' if night > 0.3 else 'D',
        'B' if chat_share < 0.5 else 'T',
        'W' if len(a.projects) > 6 else 'F',
        'M' if avg_sess > 30 else 'S',
    ])
    name, blurb = PERSONAS[key]
    return {'key': key, 'name': name, 'blurb': blurb, 'code': code,
            'codeHelp': ['Night' if code[0] == 'N' else 'Day', 'Builder' if code[1] == 'B' else 'Talker',
                         'Wide' if code[2] == 'W' else 'Focused', 'Marathons' if code[3] == 'M' else 'Sprints']}


def build_stats(a, year, name, code_info):
    days = sorted(a.days)
    s, s_start, s_end = streak(days)
    hours = round(len(a.minutes) / 60, 1)
    peak = max(range(24), key=lambda h: a.hours[h]) if a.prompts else 0
    big = max(a.days, key=lambda d: a.days[d]) if a.days else None
    months = [0] * 12
    for d in days:
        months[d.month - 1] += 1
    tok = a.tokens
    stats = {
        'year': year, 'name': name,
        'generated': dt.datetime.now().isoformat(timespec='minutes'),
        'sources': {'code': code_info.get('found', False), 'chat': a.chat is not None},
        'activeDays': len(days), 'months': months,
        'calendar': {d.isoformat(): a.days[d] for d in days},
        'streak': s, 'streakFrom': s_start.isoformat() if s_start else None,
        'streakTo': s_end.isoformat() if s_end else None,
        'hours': hours, 'prompts': a.prompts, 'wordsYou': a.words_you, 'wordsClaude': a.words_claude,
        'novels': round((a.words_you + a.words_claude) / NOVEL_WORDS, 1),
        'sessions': a.sessions, 'subagents': a.subagents, 'filesTouched': len(a.files_touched),
        'firstPrompt': {'when': fmt_day(a.first_prompt[0]) + a.first_prompt[0].strftime(', %H:%M'), 'text': a.first_prompt[1],
                        'source': a.first_prompt[2]} if a.first_prompt else None,
        'models': model_list(a.models),
        'modelMonths': [{n: c for n, c in merge_models(a.model_months.get(mo, {})).items()} for mo in range(1, 13)],
        'projects': [{'name': p, 'hours': round(m / 60, 1)} for p, m in a.projects.most_common(5) if m > 0],
        'tools': [{'name': t, 'count': c} for t, c in a.tools.most_common(8)],
        'skills': [{'name': t, 'count': c} for t, c in (a.skills + a.slash).most_common(5)],
        'mcp': [{'name': t, 'count': c} for t, c in a.mcp.most_common(5)],
        'langs': [{'name': t, 'count': c} for t, c in a.langs.most_common(6)],
        'themes': [{'name': t, 'count': c} for t, c in a.themes.most_common(5)],
        'clock': a.hours, 'peakHour': peak, 'clockLabel': clock_label(peak),
        'weekdays': a.weekdays,
        'bigDay': {'date': fmt_day(big, True), 'prompts': a.days[big],
                   'hours': round(a.day_minutes[big] / 60, 1)} if big else None,
        'receipts': dict(a.receipts),
        'tokens': {'total': sum(tok.values()), 'output': tok['output_tokens'],
                   'cached': tok['cache_read_input_tokens']},
        'chat': a.chat,
        'coverage': {'codeFirstDay': code_info.get('first_day'),
                     'partial': bool(code_info.get('first_day') and a.chat is None
                                     and code_info['first_day'] > f'{year}-02-01')},
    }
    stats['persona'] = persona(a, stats)
    # three quiz answers for "guess your hours"
    h = max(1, round(hours))
    shape = random.choice([(0.4, 0.65), (0.5, 1.8), (1.6, 2.5)])  # real answer lands low, middle or high
    opts = {h} | {max(1, round(h * f * random.uniform(0.9, 1.1))) for f in shape}
    while len(opts) < 3:
        opts.add(h + 5 * len(opts))
    stats['quiz'] = sorted(opts)
    return stats


def demo_stats(year, name):
    rnd = random.Random(7)
    a = Agg()
    a.chat = {'chats': 212, 'messages': 3140, 'files': 88, 'artifacts': 41, 'projects': 6,
              'longest': {'title': 'Planning the kitchen renovation', 'messages': 96}}
    start = dt.datetime(year, 1, 3, 9, tzinfo=dt.timezone.utc)
    for i in range(330):
        if rnd.random() < 0.25:
            continue
        day = start + dt.timedelta(days=i)
        for _ in range(rnd.randint(2, 30)):
            t = day + dt.timedelta(hours=rnd.choice([9, 10, 11, 14, 15, 16, 21, 22, 23]), minutes=rnd.randint(0, 59))
            a.prompt(t, rnd.choice(['Please fix this test, thanks', 'add a dark mode toggle', 'why does this crash?',
                                    'refactor the api client please', 'nice, thank you!']), 'Claude Code')
        a.activity(sorted(day + dt.timedelta(minutes=m) for m in range(0, rnd.randint(30, 240), 4)))
    a.first_prompt = (start, 'Help me set up a tiny Flask app that tracks my plants and reminds me to water them.', 'Claude Code')
    a.sessions = 640
    a.session_minutes = [rnd.randint(5, 90) for _ in range(640)]
    a.subagents = 120
    mix = {1: {'claude-sonnet-4-5-20250929': 420, 'claude-opus-4-1-20250805': 160, 'claude-haiku-4-5-20251001': 40},
           2: {'claude-sonnet-4-5-20250929': 380, 'claude-opus-4-1-20250805': 120, 'claude-haiku-4-5-20251001': 30},
           3: {'claude-sonnet-4-5-20250929': 300, 'claude-opus-4-5-20251101': 260, 'claude-haiku-4-5-20251001': 35}}
    for mo in range(4, 13):
        mix[mo] = {'claude-opus-4-5-20251101': 480 + mo * 20, 'claude-sonnet-4-5-20250929': 150, 'claude-haiku-4-5-20251001': 30}
    for mo, d in mix.items():
        for m, c in d.items():
            a.models[m] += c
            a.model_months[mo][m] += c
    a.projects.update({'plant-tracker': 4200, 'portfolio-site': 2600, 'thesis-notes': 1900, 'budget-bot': 900, 'dotfiles': 300})
    a.tools.update({'Edit': 4100, 'Read': 3900, 'Bash': 2800, 'Write': 900, 'Grep': 800, 'Task': 300, 'Skill': 140, 'MCP': 220})
    a.skills.update({'frontend-design': 60, 'pdf': 31, 'xlsx': 22})
    a.slash.update({'/review': 18})
    a.mcp.update({'github': 140, 'notion': 80})
    a.langs.update({'Python': 1800, 'TypeScript': 1500, 'CSS': 400, 'Markdown': 380, 'SQL': 120})
    a.themes.update({'Building features': 260, 'Bug hunting': 190, 'Writing': 80, 'Learning': 70, 'Design': 40})
    a.words_you, a.words_claude = 61_000, 540_000
    a.receipts.update({'please': 820, 'thanks': 640, 'sorry': 35, 'wow': 210, 'again': 95, 'youre_right': 57})
    a.tokens.update({'input_tokens': 9_100_000, 'output_tokens': 6_300_000, 'cache_read_input_tokens': 410_000_000})
    return build_stats(a, year, name, {'found': True, 'first_day': f'{year}-01-03'})


def render(stats, out_dir):
    with open(TEMPLATE, encoding='utf-8') as fh:
        html = fh.read()
    blob = json.dumps(stats, ensure_ascii=False, default=str).replace('</', '<\\/')
    html = html.replace('/*__WRAPPED_DATA__*/null', blob)
    os.makedirs(out_dir, exist_ok=True)
    page = os.path.join(out_dir, f"claude-wrapped-{stats['year']}.html")
    with open(page, 'w', encoding='utf-8') as fh:
        fh.write(html)
    with open(os.path.join(out_dir, f"claude-wrapped-{stats['year']}.json"), 'w', encoding='utf-8') as fh:
        json.dump(stats, fh, indent=2, ensure_ascii=False, default=str)
    return page


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--chat', help='claude.ai export: .zip, unzipped folder, or conversations.json')
    ap.add_argument('--year', type=int, default=dt.date.today().year)
    ap.add_argument('--name', default='')
    ap.add_argument('--tz', help='IANA time zone, e.g. Europe/Berlin (default: this computer)')
    ap.add_argument('--out', default=os.path.expanduser('~/claude-wrapped'))
    ap.add_argument('--no-open', action='store_true')
    ap.add_argument('--no-code', action='store_true', help='skip Claude Code logs')
    ap.add_argument('--demo', action='store_true', help='build with made-up sample data')
    args = ap.parse_args()

    if args.tz:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(args.tz)
    else:
        tz = dt.datetime.now().astimezone().tzinfo

    if args.demo:
        stats = demo_stats(args.year, args.name or 'Sample')
    else:
        a = Agg()
        info = {'found': False}
        if not args.no_code:
            info = scan_code(a, args.year, tz)
        if args.chat:
            try:
                scan_chat(a, args.chat, args.year, tz)
            except Exception as e:  # keep going with Claude Code data if there is any
                log(f"couldn't read the export: {e}")
        if a.prompts == 0:
            log(f'no Claude activity found for {args.year}.')
            log('Use Claude Code on this computer, or pass a claude.ai export with --chat.')
            sys.exit(2)
        stats = build_stats(a, args.year, args.name, info)

    page = render(stats, args.out)
    log(f"{stats['prompts']} prompts, {stats['hours']} h, {stats['activeDays']} active days")
    print(page)
    if not args.no_open:
        try:
            webbrowser.open('file://' + os.path.abspath(page))
        except Exception:
            pass


if __name__ == '__main__':
    main()
