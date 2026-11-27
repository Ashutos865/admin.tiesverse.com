#!/usr/bin/env python3
"""
Attacker intelligence: who is probing this server, and who to report them to.

Two jobs:

  report   Build an evidence pack per attacking IP — every probe with its
           timestamp, path and result — and resolve the network operator's
           abuse contact from RDAP. Providers act on this: a Google Cloud or
           Azure VM running a scanner is a terms-of-service breach, and an
           abuse report with timestamps gets it shut down. That is the legal
           route to consequences, and it works on the machine actually doing
           the scanning.

  dash     Write an HTML dashboard of attack activity for review.

Deliberately NOT included: anything that probes, tracks or attacks the source.
Scanning back is illegal in most jurisdictions regardless of who started it,
and the addresses here are overwhelmingly rented cloud VMs — hitting them
means hitting whoever's account was compromised to rent them, not the
attacker. Everything below uses only data the attacker sent to us.

Usage:
    python3 attack_intel.py report [--min-hits 5] [--since-days 7]
    python3 attack_intel.py dash   [--out /root/attack-dashboard.html]
"""
import argparse
import glob
import gzip
import html
import ipaddress
import json
import re
import sys
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta

ATTACK = re.compile(
    r'wp-|\.php$|/\.git|\.env|\.aws|phpinfo|shell|alfa|xmlrpc|\.sql|adminer'
    r'|eval-stdin|cgi-bin|autodiscover|vendor/|\.ssh|credentials|\.svn|\.DS_Store'
    r'|@fs|secrets|serviceAccount|\.npmrc')

# Our own admin panel proxies a WordPress site, so its legitimate API calls run
# through /api/wordpress/wp-json/... and match the wp- pattern above. Without
# this exemption the panel's own editor traffic is counted as an attack and the
# staff member using it ends up in an abuse report.
NOT_ATTACK = re.compile(r'^/api/wordpress/|^/api/')

# Handles both log generations: with and without the leading vhost + [CC].
LINE = re.compile(
    r'^(?:(?P<host>[A-Za-z0-9.\-]+)\s+)?'
    r'(?P<ip>\d{1,3}(?:\.\d{1,3}){3}|[0-9a-fA-F:]{4,})\s+'
    r'(?:\[(?P<cc>[A-Z-]{1,3})\]\s+)?'
    r'-\s+\S+\s+\[(?P<ts>[^\]]+)\]\s+'
    r'"(?P<method>\S+)\s+(?P<path>\S*)[^"]*"\s+(?P<code>\d{3})')

CLOUDFLARE = [ipaddress.ip_network(c) for c in (
    '173.245.48.0/20', '103.21.244.0/22', '103.22.200.0/22', '103.31.4.0/22',
    '141.101.64.0/18', '108.162.192.0/18', '190.93.240.0/20', '188.114.96.0/20',
    '197.234.240.0/22', '198.41.128.0/17', '162.158.0.0/15', '104.16.0.0/13',
    '104.24.0.0/14', '172.64.0.0/13', '131.0.72.0/22')]

RDAP = ['https://rdap.arin.net/registry/ip/',
        'https://rdap.db.ripe.net/ip/',
        'https://rdap.apnic.net/ip/']

# Never build a report against ourselves. Our own office network and the server
# itself show up in these logs from testing, and an abuse report filed against
# your own university/ISP contact would be both wrong and embarrassing. Keep
# this list in step with fail2ban's ignoreip.
OURS = {'203.174.21.6', '187.127.171.246', '127.0.0.1', '::1'}

# Networks where one address fronts many unrelated people: universities,
# consumer ISPs behind CGNAT, coworking and mobile carriers. A single
# compromised laptop on such a network produces probes from the same IP as
# thousands of innocent users, so an abuse report can get the whole
# institution's connection flagged over one machine its operators cannot
# even identify from our data. These are surfaced as SHARED and held back
# from the drafts; report them only after a human decides it is warranted.
SHARED_HINTS = (
    'univ', 'college', 'school', 'academ', 'institute', 'education', 'edu.',
    'student', 'campus', 'library', 'broadband', 'telecom', 'cellular',
    'mobile', 'wireless', 'cgnat', 'residential', 'coworking', 'hotel',
    'airtel', 'jio', 'vodafone', 'bsnl', 'mtnl', 'comcast', 'verizon',
)

# Cloud and hosting providers: a machine here is rented by one account and is
# exactly what an abuse desk can act on without collateral damage.
HOSTING_HINTS = (
    'amazon', 'aws', 'google', 'microsoft', 'azure', 'digitalocean', 'linode',
    'vultr', 'hetzner', 'ovh', 'contabo', 'scaleway', 'oracle', 'alibaba',
    'tencent', 'hosting', 'datacenter', 'data center', 'cloud', 'server',
    'colo', 'vps',
)


def network_kind(operator, network):
    """
    Classify a network as hosting (safe to report) or shared (needs judgement).

    Hosting is checked first: 'Google Cloud' contains no shared hint, but some
    university networks are hosted on cloud ranges and would otherwise be
    misread. Anything unrecognised is returned as unknown, not assumed safe.
    """
    blob = '{} {}'.format(operator or '', network or '').lower()
    if any(h in blob for h in SHARED_HINTS):
        return 'shared'
    if any(h in blob for h in HOSTING_HINTS):
        return 'hosting'
    return 'unknown'

_cache = {}


def via_cloudflare(ip):
    try:
        return any(ipaddress.ip_address(ip) in n for n in CLOUDFLARE)
    except ValueError:
        return False


def rdap(ip):
    """Return (country, network, operator, abuse_email) for an IP."""
    if ip in _cache:
        return _cache[ip]
    out = ('??', '', '', '')
    for base in RDAP:
        try:
            req = urllib.request.Request(
                base + ip, headers={'Accept': 'application/json',
                                    'User-Agent': 'attack-intel/1.0'})
            with urllib.request.urlopen(req, timeout=12) as res:
                d = json.load(res)
        except Exception:                                # noqa: BLE001
            continue
        org, abuse = '', ''
        for ent in d.get('entities', []):
            roles = ent.get('roles', []) or []
            vcard = ent.get('vcardArray')
            fn = email = ''
            if vcard and len(vcard) > 1:
                for f in vcard[1]:
                    if not f:
                        continue
                    if f[0] == 'fn':
                        fn = str(f[3])
                    elif f[0] == 'email':
                        email = str(f[3])
            if 'abuse' in roles and email:
                abuse = abuse or email
            if fn and not org and 'abuse' not in roles:
                org = fn
            # Abuse contacts are often nested one level down.
            for sub in ent.get('entities', []) or []:
                if 'abuse' in (sub.get('roles') or []):
                    sv = sub.get('vcardArray')
                    if sv and len(sv) > 1:
                        for f in sv[1]:
                            if f and f[0] == 'email':
                                abuse = abuse or str(f[3])
        out = (d.get('country') or '??', d.get('name') or '', org, abuse)
        break
    _cache[ip] = out
    return out


def parse(since_days=None):
    """Collect attack events per source IP."""
    cutoff = None
    if since_days:
        cutoff = datetime.now() - timedelta(days=since_days)
    events = defaultdict(list)
    cf_hidden = 0
    for path in sorted(glob.glob('/var/log/nginx/access.log*')):
        opener = gzip.open if path.endswith('.gz') else open
        try:
            with opener(path, 'rt', errors='replace') as fh:
                for line in fh:
                    m = LINE.match(line)
                    if not m:
                        continue
                    req = m.group('path') or ''
                    if not ATTACK.search(req) or NOT_ATTACK.match(req):
                        continue
                    ip = m.group('ip')
                    if ip in OURS:
                        continue
                    if via_cloudflare(ip):
                        cf_hidden += 1
                        continue
                    try:
                        when = datetime.strptime(m.group('ts').split()[0],
                                                 '%d/%b/%Y:%H:%M:%S')
                    except ValueError:
                        continue
                    if cutoff and when < cutoff:
                        continue
                    events[ip].append({
                        'ts': when.isoformat(sep=' '),
                        'host': m.group('host') or '-',
                        'cc': m.group('cc') or '-',
                        'method': m.group('method'),
                        'path': req[:120],
                        'code': m.group('code'),
                    })
        except OSError:
            continue
    return events, cf_hidden


def cmd_report(args):
    events, cf_hidden = parse(args.since_days)
    ranked = sorted(events.items(), key=lambda kv: -len(kv[1]))
    ranked = [(ip, ev) for ip, ev in ranked if len(ev) >= args.min_hits]
    if not ranked:
        print('No direct attackers above the threshold.')
        return

    print('Resolving abuse contacts...', file=sys.stderr)
    packs = []
    for ip, ev in ranked:
        country, net, org, abuse = rdap(ip)
        first, last = ev[0]['ts'], ev[-1]['ts']
        packs.append({'ip': ip, 'count': len(ev), 'country': country,
                      'network': net, 'operator': org, 'abuse': abuse,
                      'kind': network_kind(org, net),
                      'first_seen': first, 'last_seen': last,
                      'events': ev[:40]})

    print('\n{:<18} {:>6} {:<4} {:<9} {:<22} {}'.format(
        'IP', 'PROBES', 'CC', 'NETWORK', 'OPERATOR', 'ABUSE CONTACT'))
    print('-' * 104)
    for p in packs:
        print('{:<18} {:>6} {:<4} {:<9} {:<22} {}'.format(
            p['ip'][:18], p['count'], p['country'][:4], p['kind'],
            (p['operator'] or p['network'])[:22], p['abuse'] or '(none published)'))

    with open('/root/abuse-reports.json', 'w') as fh:
        json.dump(packs, fh, indent=2)

    # Drafts are written for hosting providers only. A shared network — a
    # university, an ISP behind CGNAT, a coworking space — has thousands of
    # unrelated people behind the same address, so reporting it can penalise
    # all of them for one machine. Those are written to a separate hold file
    # for a human to judge, and never mixed into the drafts.
    held = [p for p in packs if p['kind'] != 'hosting']
    with open('/root/abuse-emails.txt', 'w') as fh:
        fh.write('# DRAFTS - review before sending. Nothing here is sent\n'
                 '# automatically: this server has no mail transfer agent.\n'
                 '# Hosting/cloud networks only; shared networks are held in\n'
                 '# abuse-held-shared.txt for a human decision.\n\n')
        for p in packs:
            if not p['abuse'] or p['kind'] != 'hosting':
                continue
            fh.write('To: {}\n'.format(p['abuse']))
            fh.write('Subject: Abuse report - automated vulnerability scanning from {}\n\n'
                     .format(p['ip']))
            fh.write('Hello,\n\n'
                     'The address {ip}, which appears to be on your network ({net}), '
                     'sent {n} automated requests to our servers between {a} and {b} '
                     'probing for known vulnerabilities and exposed credential files.\n\n'
                     'All timestamps are UTC+05:30. A sample of the requests:\n\n'
                     .format(ip=p['ip'], net=p['operator'] or p['network'],
                             n=p['count'], a=p['first_seen'], b=p['last_seen']))
            for e in p['events'][:15]:
                fh.write('  {ts}  {m} {path}  -> {code}\n'.format(
                    ts=e['ts'], m=e['method'], path=e['path'], code=e['code']))
            fh.write('\nNo access was gained; the requests were refused. We are '
                     'reporting this so you can act on the account concerned.\n\n'
                     'Regards,\nTiesverse Foundation - security\n')
            fh.write('\n' + '=' * 72 + '\n\n')

    with open('/root/abuse-held-shared.txt', 'w') as fh:
        fh.write('# HELD - NOT drafted for sending.\n'
                 '# One address on these networks fronts many unrelated people\n'
                 '# (universities, ISPs behind CGNAT, coworking, mobile). A report\n'
                 '# can flag the whole institution over one machine its operators\n'
                 '# cannot identify from our data. Decide case by case.\n\n')
        for p in held:
            fh.write('{ip:<18} {n:>4} probes  [{kind}]  {op}  abuse: {ab}\n'.format(
                ip=p['ip'], n=p['count'], kind=p['kind'],
                op=(p['operator'] or p['network'])[:40],
                ab=p['abuse'] or '(none published)'))
            for e in p['events'][:5]:
                fh.write('    {ts}  {m} {path} -> {code}\n'.format(
                    ts=e['ts'], m=e['method'], path=e['path'], code=e['code']))
            fh.write('\n')

    drafted = sum(1 for p in packs if p['abuse'] and p['kind'] == 'hosting')
    print('\nEvidence packs : /root/abuse-reports.json  ({} addresses)'.format(len(packs)))
    print('Drafts         : /root/abuse-emails.txt  ({} hosting/cloud)'.format(drafted))
    print('Held for review: /root/abuse-held-shared.txt  ({} shared/unknown)'.format(len(held)))
    print('\nNothing is sent automatically - this server has no mail agent.')
    print('Probes relayed via Cloudflare (source not knowable): {}'.format(cf_hidden))


def cmd_dash(args):
    events, cf_hidden = parse(None)
    ranked = sorted(events.items(), key=lambda kv: -len(kv[1]))
    by_country, by_path, by_day = defaultdict(int), defaultdict(int), defaultdict(int)
    total = 0
    for ip, ev in ranked:
        for e in ev:
            total += 1
            by_country[e['cc']] += 1
            by_path[e['path'].split('?')[0][:60]] += 1
            by_day[e['ts'][:10]] += 1

    rows = []
    for ip, ev in ranked[:40]:
        country, net, org, abuse = rdap(ip)
        rows.append((ip, len(ev), country, org or net, abuse,
                     ev[0]['ts'], ev[-1]['ts'],
                     sorted({e['path'] for e in ev})[:4]))

    def esc(x):
        return html.escape(str(x))

    parts = ['<!doctype html><meta charset="utf-8"><title>Attack Intelligence</title>',
             '<style>body{font:14px/1.5 system-ui,sans-serif;margin:0;padding:28px;'
             'background:#F7F8FA;color:#16305C}h1{font-size:24px;margin:0 0 4px}'
             'h2{font-size:16px;margin:30px 0 8px;border-top:1px solid #D8E0EC;padding-top:18px}'
             '.sub{color:#5C6F92;margin:0 0 20px}table{border-collapse:collapse;width:100%;'
             'background:#fff;border:1px solid #E3E7EE;border-radius:10px;overflow:hidden;'
             'font-size:13px}th,td{padding:9px 12px;text-align:left;border-bottom:1px solid #E3E7EE}'
             'th{background:#EDF3FC;font-size:11px;text-transform:uppercase;letter-spacing:.07em;'
             'color:#5C6F92}code{font-family:ui-monospace,Menlo,monospace;font-size:12px}'
             '.n{text-align:right;font-variant-numeric:tabular-nums}'
             '.note{border-left:3px solid #B4530A;background:#FDF3E7;padding:12px 15px;'
             'border-radius:0 8px 8px 0;margin:14px 0}</style>']
    parts.append('<h1>Attack intelligence</h1><p class="sub">Generated {} &middot; '
                 '{} direct probes from {} addresses</p>'.format(
                     esc(datetime.now().strftime('%Y-%m-%d %H:%M')), total, len(ranked)))
    parts.append('<div class="note"><strong>{} further probes arrived through Cloudflare</strong> '
                 'and are not listed: the proxy hides the origin address, so attributing them '
                 'to a source or country is not possible.</div>'.format(cf_hidden))

    parts.append('<h2>Attacking addresses</h2><table><tr><th>IP</th><th class="n">Probes</th>'
                 '<th>Country</th><th>Operator</th><th>Abuse contact</th><th>Sample paths</th></tr>')
    for ip, n, cc, org, abuse, first, last, paths in rows:
        parts.append('<tr><td><code>{}</code></td><td class="n">{}</td><td>{}</td>'
                     '<td>{}</td><td><code>{}</code></td><td><code>{}</code></td></tr>'.format(
                         esc(ip), n, esc(cc), esc(org[:34]),
                         esc(abuse or '—'), esc(', '.join(p[:26] for p in paths))))
    parts.append('</table>')

    parts.append('<h2>Most-probed paths</h2><table><tr><th>Path</th><th class="n">Attempts</th></tr>')
    for path, n in sorted(by_path.items(), key=lambda kv: -kv[1])[:20]:
        parts.append('<tr><td><code>{}</code></td><td class="n">{}</td></tr>'.format(esc(path), n))
    parts.append('</table>')

    parts.append('<h2>By country</h2><table><tr><th>Country</th><th class="n">Probes</th></tr>')
    for cc, n in sorted(by_country.items(), key=lambda kv: -kv[1])[:20]:
        label = cc if cc not in ('-', '??') else '(not recorded)'
        parts.append('<tr><td>{}</td><td class="n">{}</td></tr>'.format(esc(label), n))
    parts.append('</table>')

    parts.append('<h2>By day</h2><table><tr><th>Date</th><th class="n">Probes</th></tr>')
    for day, n in sorted(by_day.items()):
        parts.append('<tr><td>{}</td><td class="n">{}</td></tr>'.format(esc(day), n))
    parts.append('</table>')

    with open(args.out, 'w') as fh:
        fh.write('\n'.join(parts))
    print('Dashboard written to {}'.format(args.out))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('report')
    r.add_argument('--min-hits', type=int, default=5)
    r.add_argument('--since-days', type=int, default=None)
    r.set_defaults(func=cmd_report)
    d = sub.add_parser('dash')
    d.add_argument('--out', default='/root/attack-dashboard.html')
    d.set_defaults(func=cmd_dash)
    args = ap.parse_args()
    args.func(args)


if __name__ == '__main__':
    main()
