"""One summary engine, two consumers: the panel's Summary tab and the
form-portal's. Extracted so the aggregation logic exists exactly once
(Tier 0.2 shipped it inside the viewset; the portal made it shared)."""
from django.core.cache import cache

TEXT_SAMPLE = 50
CHOICE = ('multiple_choice', 'dropdown', 'checkboxes')
NUMERIC = ('number', 'rating')
LAYOUT = ('heading', 'section', 'paragraph')


def build_form_summary(form):
    ck = f'form-sum:v1:{form.pk}'
    cached = cache.get(ck)
    if cached is not None:
        return cached

    fields = [f for f in (form.schema or []) if f.get('type') not in LAYOUT]
    rows = list(form.responses.all().order_by('-submitted_at')
                .values('answers', 'submitted_at', 'utm_source', 'edited_at'))
    total = len(rows)

    questions = []
    for f in fields:
        fid = str(f.get('id'))
        ftype = f.get('type') or 'short_text'
        opts = [str(o).strip() for o in (f.get('options') or []) if str(o).strip()]
        counts = {o: 0 for o in opts}
        other = {}
        samples = []
        numbers = []
        answered = 0
        for r in rows:
            ans = (r['answers'] or {}).get(fid)
            if ans is None or ans == '' or ans == []:
                continue
            vals = ([str(a).strip() for a in ans if str(a).strip()]
                    if isinstance(ans, list) else [str(ans).strip()])
            vals = [v for v in vals if v]
            if not vals:
                continue
            answered += 1
            if ftype in CHOICE:
                for v in vals:
                    if v in counts:
                        counts[v] += 1
                    else:
                        other[v] = other.get(v, 0) + 1
            elif ftype in NUMERIC:
                try:
                    numbers.append(float(vals[0]))
                except ValueError:
                    pass
            elif len(samples) < TEXT_SAMPLE:
                samples.append(vals[0])
        q = {'label': f.get('label') or 'Untitled', 'type': ftype,
             'answered': answered, 'skipped': total - answered,
             'options': [{'label': o, 'count': counts[o]} for o in opts],
             'other_options': [{'label': k, 'count': v}
                               for k, v in sorted(other.items(), key=lambda kv: -kv[1])],
             'samples': samples}
        if numbers:
            dist = {}
            for n in numbers:
                key = str(int(n)) if float(n).is_integer() else str(n)
                dist[key] = dist.get(key, 0) + 1
            q['options'] = [{'label': k, 'count': v}
                            for k, v in sorted(dist.items(), key=lambda kv: float(kv[0]))]
            q['stats'] = {'min': min(numbers), 'max': max(numbers),
                          'avg': round(sum(numbers) / len(numbers), 2)}
        questions.append(q)

    tally = {}
    by_day = {}
    tagged = edited = 0
    for r in rows:
        src = (r['utm_source'] or '').strip().lower() or 'direct or untagged'
        tally[src] = tally.get(src, 0) + 1
        if (r['utm_source'] or '').strip():
            tagged += 1
        if r['edited_at']:
            edited += 1
        d = str(r['submitted_at'])[:10]
        if d:
            by_day[d] = by_day.get(d, 0) + 1
    meta = {'sources': sorted(tally.items(), key=lambda kv: -kv[1]),
            'by_day': sorted(by_day.items())[-14:],
            'tagged': tagged, 'edited': edited}

    payload = {'total': total, 'questions': questions, 'meta': meta}
    cache.set(ck, payload, 60)
    return payload
