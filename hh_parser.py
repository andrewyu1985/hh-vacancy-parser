# -*- coding: utf-8 -*-
"""
HH Vacancy Parser — поиск релевантных вакансий через HH API.
Пайплайн: API-поиск (мультизапрос) → дедупликация → rule-based scoring
          → отсев «вне РФ» → HTML-отчёт + JSON.

Запуск:
    pip install -r requirements.txt
    python hh_parser.py                # боевой прогон
    python hh_parser.py --dry          # проверка конфига без сети

Эндпоинт /vacancies отдаёт только АКТИВНЫЕ вакансии — архивные отсеиваются сами.
Если получаешь 403 — твой IP/сеть закрыты для HH (бывает на серверах/части VPN):
запусти с обычной домашней сети или через другой канал.
"""
import sys, os, json, time, html, datetime
import requests
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
UAS = [
    'hh-vacancy-parser/1.0 (gorosromannf07@gmail.com)',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
]
API = 'https://api.hh.ru/vacancies'


def load_profile():
    with open(os.path.join(HERE, 'profile.yaml'), encoding='utf-8') as f:
        return yaml.safe_load(f)


def fetch(query, area, period, pages):
    out = []
    for page in range(pages):
        params = {'text': query, 'area': area, 'period': period,
                  'per_page': 50, 'page': page, 'order_by': 'publication_time'}
        data = None
        for ua in UAS:
            try:
                r = requests.get(API, params=params,
                                 headers={'User-Agent': ua, 'Accept': 'application/json'},
                                 timeout=25)
                if r.status_code == 200:
                    data = r.json(); break
                if r.status_code == 403:
                    continue
            except requests.RequestException as e:
                print('  net-error:', query, e)
        if data is None:
            print(f'  [!] {query!r} page {page}: доступ закрыт (403) или ошибка сети')
            break
        out += data.get('items', [])
        if page >= data.get('pages', 1) - 1:
            break
        time.sleep(0.3)
    return out


def text_of(v):
    sn = v.get('snippet') or {}
    return ' '.join([
        v.get('name') or '',
        sn.get('requirement') or '',
        sn.get('responsibility') or '',
    ]).lower()


def score(v, pos, neg):
    t = text_of(v)
    s = sum(w for k, w in pos.items() if k in t)
    n = sum(w for k, w in neg.items() if k in t)
    foreign = any(k in t for k in ('вне рф', 'за пределами рф', 'вне россии', 'outside russia'))
    return s - n, foreign


def salary_str(v):
    s = v.get('salary')
    if not s:
        return 'не указана'
    a, b, c = s.get('from'), s.get('to'), s.get('currency') or ''
    parts = []
    if a:
        parts.append(f'от {a:,}'.replace(',', ' '))
    if b:
        parts.append(f'до {b:,}'.replace(',', ' '))
    return (' '.join(parts) + ' ' + c).strip() or 'не указана'


def collect(profile):
    pos = {k.lower(): w for k, w in (profile.get('positive_keywords') or {}).items()}
    neg = {k.lower(): w for k, w in (profile.get('negative_keywords') or {}).items()}
    seen, rows = {}, []
    for q in profile['queries']:
        items = fetch(q, profile['area'], profile['period'], profile.get('pages_per_query', 2))
        print(f'  · {q!r}: +{len(items)}')
        for v in items:
            seen[v['id']] = v
        time.sleep(0.2)
    for v in seen.values():
        sc, foreign = score(v, pos, neg)
        if foreign:
            continue
        remote = (v.get('schedule') or {}).get('id') == 'remote'
        if profile.get('only_remote') and not remote:
            continue
        if sc < profile.get('min_score', 3):
            continue
        rows.append({
            'score': sc, 'remote': remote,
            'title': v.get('name'), 'employer': (v.get('employer') or {}).get('name'),
            'city': (v.get('area') or {}).get('name'), 'salary': salary_str(v),
            'schedule': (v.get('schedule') or {}).get('name'),
            'published': (v.get('published_at') or '')[:10],
            'url': v.get('alternate_url'),
        })
    rows.sort(key=lambda r: (r['score'], r['remote']), reverse=True)
    return rows


# ─────────────────────────── HTML-отчёт ───────────────────────────
HEAD = """<!DOCTYPE html><html lang=ru><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>HH Vacancy Report</title>
<link href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;600;700;800&family=JetBrains+Mono:wght@500;600&display=swap" rel=stylesheet>
<style>
:root{--paper:#F7F2E8;--card:#FFFDF8;--ink:#241E17;--soft:#6E6051;--amber:#B45309;--amberw:#FBEAD2;--olive:#5A6B2E;--olivew:#EAEEDA;--terra:#9A3412;--line:rgba(36,30,23,.13)}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font-family:Manrope,sans-serif;line-height:1.55}
.wrap{max-width:1000px;margin:0 auto;padding:40px 24px}
h1{font-size:30px;margin:0 0 6px}.sub{font-family:'JetBrains Mono',monospace;font-size:12.5px;color:var(--soft);letter-spacing:.03em}
.card{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--amber);border-radius:12px;padding:16px 20px;margin:12px 0;box-shadow:0 10px 24px -18px rgba(120,75,20,.4)}
.card.hi{border-left-color:var(--olive)}
.row1{display:flex;justify-content:space-between;gap:14px;align-items:baseline;flex-wrap:wrap}
.title{font-size:18px;font-weight:700;margin:0}
.title a{color:var(--ink);text-decoration:none}.title a:hover{color:var(--amber)}
.score{font-family:'JetBrains Mono',monospace;font-size:12px;font-weight:700;color:#fff;background:var(--amber);padding:3px 9px;border-radius:7px;white-space:nowrap}
.card.hi .score{background:var(--olive)}
.meta{font-size:14px;color:var(--soft);margin-top:6px}
.tags{margin-top:9px;display:flex;gap:7px;flex-wrap:wrap}
.tag{font-family:'JetBrains Mono',monospace;font-size:11px;padding:3px 9px;border-radius:6px;background:var(--paper);border:1px solid var(--line);color:var(--ink)}
.tag.rem{background:var(--olivew);color:var(--olive);border-color:rgba(90,107,46,.4)}
.tag.sal{background:var(--amberw);color:var(--amber);border-color:rgba(180,83,9,.3)}
.empty{padding:40px;text-align:center;color:var(--soft)}
footer{margin-top:30px;font-family:'JetBrains Mono',monospace;font-size:11.5px;color:var(--soft)}
</style></head><body><div class=wrap>"""
TAIL = "</div></body></html>"


def render_html(rows, profile):
    now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
    parts = [HEAD,
             f"<h1>Вакансии под профиль</h1>",
             f"<div class=sub>сгенерировано {now} · найдено {len(rows)} · "
             f"регион {profile['area']} · за {profile['period']} дн · min_score {profile.get('min_score',3)}</div>"]
    if not rows:
        parts.append("<div class=empty>Ничего не найдено. Расширь queries / period или снизь min_score в profile.yaml.</div>")
    for r in rows:
        hi = 'hi' if r['remote'] else ''
        tags = []
        if r['remote']:
            tags.append("<span class='tag rem'>REMOTE</span>")
        elif r['schedule']:
            tags.append(f"<span class=tag>{html.escape(r['schedule'])}</span>")
        if r['salary'] != 'не указана':
            tags.append(f"<span class='tag sal'>{html.escape(r['salary'])}</span>")
        if r['published']:
            tags.append(f"<span class=tag>{r['published']}</span>")
        parts.append(
            f"<div class='card {hi}'>"
            f"<div class=row1><h2 class=title><a href='{html.escape(r['url'] or '#')}' target=_blank>"
            f"{html.escape(r['title'] or '—')}</a></h2><span class=score>{r['score']}</span></div>"
            f"<div class=meta>{html.escape(r['employer'] or '—')} · {html.escape(r['city'] or '—')}</div>"
            f"<div class=tags>{''.join(tags)}</div></div>")
    parts.append(f"<footer>HH Vacancy Parser · фильтры из profile.yaml</footer>")
    parts.append(TAIL)
    return ''.join(parts)


def main():
    profile = load_profile()
    if '--dry' in sys.argv:
        print('DRY-RUN. Конфиг загружен успешно.')
        print('Регион:', profile['area'], '| период:', profile['period'], 'дн | min_score:', profile.get('min_score'))
        print('Запросов:', len(profile['queries']))
        for q in profile['queries']:
            print('   -', q)
        print('Позитивных ключей:', len(profile.get('positive_keywords') or {}),
              '| негативных:', len(profile.get('negative_keywords') or {}))
        return
    print('Поиск вакансий через HH API...')
    rows = collect(profile)
    print(f'Релевантных (score >= {profile.get("min_score",3)}): {len(rows)}')
    html_path = os.path.join(HERE, 'report.html')
    json_path = os.path.join(HERE, 'report.json')
    with open(html_path, 'w', encoding='utf-8') as f:
        f.write(render_html(rows, profile))
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    print('Отчёт:', html_path)
    print('JSON :', json_path)
    if rows:
        print('\nТоп-5:')
        for r in rows[:5]:
            print(f"  [{r['score']}] {r['title']} — {r['employer']} ({r['city']}) — {r['salary']}")


if __name__ == '__main__':
    main()
