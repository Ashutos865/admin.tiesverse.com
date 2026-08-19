#!/usr/bin/env python3
"""
Verify which crawlers hitting this server are genuine and which are impostors.

A User-Agent string is a claim, not proof — anyone can send "GPTBot". There are
two ways to check the claim, and this script uses both:

  1. Published IP ranges. Google, OpenAI, Anthropic, Perplexity and others
     publish the exact IP blocks their crawlers use, as JSON, at a fixed URL.
     If the request came from outside the published block, the UA is a lie.

  2. Reverse-forward DNS (rDNS). The method Google documents for verifying
     Googlebot when no IP list exists: look up the PTR record for the IP, check
     the hostname ends in the operator's domain, then resolve that hostname
     back to an IP and confirm it matches. An attacker can forge a UA and can
     sometimes forge a PTR, but cannot make the forward lookup agree unless
     they control the operator's DNS.

A crawler that fails both is an impostor: something pretending to be an AI bot
to get past filters that whitelist crawler traffic.

Usage:
    python3 verify_crawlers.py [--days 15] [--min-hits 3]

Reads nginx logs directly; writes a table to stdout and JSON to
/tmp/crawler-verification.json.
"""
import argparse
import glob
import gzip
import ipaddress
import json
import re
import socket
import subprocess
import sys
import urllib.request
from collections import defaultdict

# ── Operators that publish their crawler IP ranges ──────────────────────────
# These are the official endpoints each company documents. Fetched live so the
# check stays correct as ranges change.
IP_RANGE_SOURCES = {
    'OpenAI': [
        'https://openai.com/gptbot.json',
        'https://openai.com/searchbot.json',
        'https://openai.com/chatgpt-user.json',
    ],
    'Google': ['https://developers.google.com/static/search/apis/ipranges/googlebot.json'],
    'Google-Special': ['https://developers.google.com/static/search/apis/ipranges/special-crawlers.json'],
    'Perplexity': ['https://www.perplexity.ai/perplexitybot.json'],
    'Bing': ['https://www.bing.com/toolbox/bingbot.json'],
    # Anthropic publishes no machine-readable IP list; ClaudeBot is verified
    # by reverse DNS instead — see RDNS_EXPECT below.
}

# ── Operators verifiable by reverse DNS: UA token -> expected PTR suffixes ──
RDNS_EXPECT = {
    'Googlebot': ('.googlebot.com', '.google.com'),
    'Google-Extended': ('.googlebot.com', '.google.com'),
    'Google-CloudVertexBot': ('.google.com', '.googlebot.com'),
    'Google-InspectionTool': ('.googlebot.com', '.google.com'),
    'bingbot': ('.search.msn.com',),
    'Applebot': ('.applebot.apple.com', '.apple.com'),
    'Amazonbot': ('.crawl.amazon.com', '.amazonbot.amazon.com'),
    'Amzn-SearchBot': ('.crawl.amazon.com', '.amazonbot.amazon.com'),
    'Baiduspider': ('.baidu.com', '.baidu.jp'),
    'YandexBot': ('.yandex.ru', '.yandex.net', '.yandex.com'),
    'facebookexternalhit': ('.fbsv.net', '.facebook.com'),
    'Bytespider': ('.bytedance.com', '.byteoversea.com'),
    'PerplexityBot': ('.perplexity.ai', '.perplexity.com'),
    'DuckDuckBot': ('.duckduckgo.com',),
    # Anthropic has no published IP list, so rDNS is the only check available.
    'ClaudeBot': ('.anthropic.com',),
    'Claude-SearchBot': ('.anthropic.com',),
    'Claude-User': ('.anthropic.com',),
    'anthropic-ai': ('.anthropic.com',),
}

# Every AI / crawler UA token we care about, mapped to who runs it and why.
CRAWLERS = {
    'GPTBot':                ('OpenAI',      'trains models'),
    'OAI-SearchBot':         ('OpenAI',      'ChatGPT Search index'),
    'ChatGPT-User':          ('OpenAI',      'live user browsing'),
    'ClaudeBot':             ('Anthropic',   'trains models'),
    'Claude-SearchBot':      ('Anthropic',   'Claude search index'),
    'Claude-User':           ('Anthropic',   'live user browsing'),
    'anthropic-ai':          ('Anthropic',   'legacy crawler'),
    'PerplexityBot':         ('Perplexity',  'answer index'),
    'Perplexity-User':       ('Perplexity',  'live user browsing'),
    'Google-Extended':       ('Google',      'Gemini training'),
    'Google-CloudVertexBot': ('Google',      'Vertex AI'),
    'Googlebot':             ('Google',      'search index'),
    'bingbot':               ('Microsoft',   'search index'),
    'Applebot':              ('Apple',       'Siri / Spotlight'),
    'Amazonbot':             ('Amazon',      'Alexa / Rufus'),
    'Amzn-SearchBot':        ('Amazon',      'Amazon search'),
    'CCBot':                 ('CommonCrawl', 'open corpus, feeds many LLMs'),
    'Bytespider':            ('ByteDance',   'TikTok / Doubao training'),
    'cohere-ai':             ('Cohere',      'trains models'),
    'xAI-SearchBot':         ('xAI',         'Grok index'),
    'DeepSeekBot':           ('DeepSeek',    'trains models'),
    'Meta-ExternalAgent':    ('Meta',        'Llama training'),
    'YandexBot':             ('Yandex',      'search index'),
    'Baiduspider':           ('Baidu',       'search index'),
    'DuckDuckBot':           ('DuckDuckGo',  'search index'),
    'AhrefsBot':             ('Ahrefs',      'SEO backlink index'),
    'SemrushBot':            ('Semrush',     'SEO index'),
}

# Paths a real crawler never asks for. Requesting these is the clearest signal
# that a "crawler" is actually scanning for secrets.
SECRET_PROBE = re.compile(
    r'\.env|@fs|/\.git|secrets|credential|\.npmrc|serviceAccount|service_account'
    r'|key\.json|environ|\.aws|\.ssh|config\.json|\.sql|adminer|phpinfo|wp-')

# Cloudflare edge ranges. Any request relayed through Cloudflare arrives with
# the edge IP unless real_ip_header is set, and an IP or rDNS check against an
# edge address proves nothing about the crawler behind it. Such rows are
# reported as MASKED rather than being judged on a meaningless lookup.
CLOUDFLARE = [ipaddress.ip_network(c) for c in (
    '173.245.48.0/20', '103.21.244.0/22', '103.22.200.0/22', '103.31.4.0/22',
    '141.101.64.0/18', '108.162.192.0/18', '190.93.240.0/20', '188.114.96.0/20',
    '197.234.240.0/22', '198.41.128.0/17', '162.158.0.0/15', '104.16.0.0/13',
    '104.24.0.0/14', '172.64.0.0/13', '131.0.72.0/22')]


def via_cloudflare(ip):
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in net for net in CLOUDFLARE)

# Two formats coexist: lines written before the vhost field was added start
# with the client IP, lines after it start with the requested host. Anchoring
# on the "IP - - [" run identifies the client IP in both without an optional
# leading group, which previously let a digit fragment match as the IP.
LOG_LINE = re.compile(
    r'(?P<ip>\d{1,3}(?:\.\d{1,3}){3}|[0-9a-fA-F:]{3,})\s+-\s+\S+\s+'
    r'\[(?P<ts>[^\]]+)\]\s+"(?P<method>\S+)\s+(?P<path>\S*)[^"]*"\s+(?P<code>\d{3})')


def fetch_ip_ranges():
    """Download each operator's published crawler IP blocks."""
    nets = defaultdict(list)
    for operator, urls in IP_RANGE_SOURCES.items():
        for url in urls:
            try:
                req = urllib.request.Request(url, headers={'User-Agent': 'crawler-verify/1.0'})
                with urllib.request.urlopen(req, timeout=25) as res:
                    data = json.load(res)
            except Exception as exc:                     # noqa: BLE001
                print('  ! could not fetch {}: {}'.format(url, exc), file=sys.stderr)
                continue
            for entry in data.get('prefixes', []):
                cidr = entry.get('ipv4Prefix') or entry.get('ipv6Prefix')
                if cidr:
                    try:
                        nets[operator].append(ipaddress.ip_network(cidr))
                    except ValueError:
                        pass
    return nets


def in_published_range(ip, operator, nets):
    """True if ip falls inside operator's published blocks."""
    keys = [operator] + (['Google-Special'] if operator == 'Google' else [])
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    for key in keys:
        if key not in nets:
            continue
        for net in nets[key]:
            if addr in net:
                return True
    return False if any(k in nets for k in keys) else None


# Owner strings that confirm an operator when neither a published IP list nor
# a PTR record is available. Anthropic runs ClaudeBot from AWS space that has
# no reverse DNS, so a PTR check alone wrongly calls it an impostor; the
# registry still names the owner.
RDAP_EXPECT = {
    'Anthropic': ('anthropic',),
    'OpenAI': ('openai',),
    'Google': ('google',),
    'Amazon': ('amazon', 'aws'),
    'Perplexity': ('perplexity',),
    'Cohere': ('cohere',),
    'Microsoft': ('microsoft',),
    'Apple': ('apple',),
    'ByteDance': ('bytedance',),
    'xAI': ('x.ai', 'xai'),
}

_rdap_cache = {}


def rdap_owner(ip):
    """Who is this IP registered to? Cached; empty string if unknown."""
    if ip in _rdap_cache:
        return _rdap_cache[ip]
    owner = ''
    try:
        req = urllib.request.Request('https://rdap.arin.net/registry/ip/' + ip,
                                     headers={'Accept': 'application/json',
                                              'User-Agent': 'crawler-verify/1.0'})
        with urllib.request.urlopen(req, timeout=12) as res:
            data = json.load(res)
        parts = [data.get('name', '')]
        for ent in data.get('entities', [])[:3]:
            vcard = ent.get('vcardArray')
            if vcard and len(vcard) > 1:
                for field in vcard[1]:
                    if field and field[0] == 'fn':
                        parts.append(str(field[3]))
        owner = ' '.join(p for p in parts if p)
    except Exception:                                    # noqa: BLE001
        owner = ''
    _rdap_cache[ip] = owner
    return owner


def rdns_verify(ip, token):
    """
    Google's documented reverse-forward check: PTR must end in an expected
    domain, and that hostname must resolve back to the same IP.
    """
    suffixes = RDNS_EXPECT.get(token)
    if not suffixes:
        return None, ''
    try:
        out = subprocess.run(['dig', '+short', '+time=3', '+tries=1', '-x', ip],
                             capture_output=True, text=True, timeout=10)
        host = out.stdout.strip().split('\n')[0].rstrip('.')
    except Exception:                                    # noqa: BLE001
        return None, '(rDNS timeout)'
    if not host:
        return False, '(no PTR record)'
    if not host.endswith(tuple(s.lstrip('.') for s in suffixes)) and \
       not any(host.endswith(s) for s in suffixes):
        return False, host
    try:
        forward = {r[4][0] for r in socket.getaddrinfo(host, None)}
    except Exception:                                    # noqa: BLE001
        return False, host + ' (no forward)'
    return (ip in forward), host


def read_logs(days):
    """Yield parsed log records, newest files last."""
    files = sorted(glob.glob('/var/log/nginx/access.log*'))
    for path in files:
        opener = gzip.open if path.endswith('.gz') else open
        try:
            with opener(path, 'rt', errors='replace') as fh:
                for line in fh:
                    m = LOG_LINE.match(line)
                    if not m:
                        continue
                    ua = line.rsplit('"', 2)[-2] if line.count('"') >= 4 else ''
                    yield m.group('ip'), m.group('path'), m.group('code'), ua
        except OSError:
            continue


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--min-hits', type=int, default=3,
                    help='ignore IPs with fewer hits than this')
    args = ap.parse_args()

    print('Fetching published crawler IP ranges...', file=sys.stderr)
    nets = fetch_ip_ranges()
    for op, lst in sorted(nets.items()):
        print('  {:16} {} blocks'.format(op, len(lst)), file=sys.stderr)

    # token -> ip -> counters
    seen = defaultdict(lambda: defaultdict(lambda: {'hits': 0, 'probe': 0, 'paths': set()}))
    for ip, path, code, ua in read_logs(None):
        for token in CRAWLERS:
            if token in ua:
                rec = seen[token][ip]
                rec['hits'] += 1
                if SECRET_PROBE.search(path or ''):
                    rec['probe'] += 1
                elif len(rec['paths']) < 3:
                    rec['paths'].add(path)
                break

    rows, summary = [], defaultdict(lambda: {'real': 0, 'fake': 0, 'masked': 0, 'unknown': 0})
    for token, ips in sorted(seen.items()):
        operator, purpose = CRAWLERS[token]
        for ip, rec in sorted(ips.items(), key=lambda kv: -kv[1]['hits']):
            if rec['hits'] < args.min_hits:
                continue
            masked = via_cloudflare(ip)
            # Behaviour first: a request for a secrets file is proof of intent
            # regardless of which address it arrived from, so it stands even
            # when the origin IP is hidden behind a proxy.
            if rec['probe'] > 0:
                verdict, why = 'IMPOSTOR', '{} secret-file probes'.format(rec['probe'])
            elif masked:
                verdict, why = 'MASKED', 'Cloudflare edge IP — origin unknown'
            else:
                ranged = in_published_range(ip, operator, nets)
                rdns_ok, host = rdns_verify(ip, token)
                if ranged is True or rdns_ok is True:
                    verdict = 'GENUINE'
                    why = 'IP in published range' if ranged else 'rDNS ' + host
                else:
                    # Neither list nor PTR confirmed it. Before calling this a
                    # forgery, ask the registry who owns the address: Anthropic
                    # runs ClaudeBot from AWS space with no reverse DNS, which
                    # a PTR-only check wrongly reports as an impostor.
                    owner = rdap_owner(ip).lower()
                    wanted = RDAP_EXPECT.get(operator, ())
                    if owner and any(w in owner for w in wanted):
                        verdict, why = 'GENUINE', 'registered to ' + rdap_owner(ip)[:30]
                    elif owner and wanted:
                        verdict, why = 'IMPOSTOR', 'owned by ' + rdap_owner(ip)[:30]
                    elif ranged is False or rdns_ok is False:
                        verdict, why = 'IMPOSTOR', (host or 'IP outside published range')
                    else:
                        verdict, why = 'UNVERIFIED', 'no ranges/PTR/registry match'

            summary[token]['real' if verdict == 'GENUINE'
                           else 'fake' if verdict == 'IMPOSTOR'
                           else 'masked' if verdict == 'MASKED' else 'unknown'] += rec['hits']
            rows.append({'crawler': token, 'operator': operator, 'purpose': purpose,
                         'ip': ip, 'hits': rec['hits'], 'probes': rec['probe'],
                         'verdict': verdict, 'evidence': why,
                         'sample_paths': sorted(rec['paths'])[:3]})

    print('\n{:<22} {:<11} {:<17} {:>6} {:>7}  {:<11} {}'.format(
        'CRAWLER', 'OPERATOR', 'IP', 'HITS', 'PROBES', 'VERDICT', 'EVIDENCE'))
    print('-' * 118)
    for r in sorted(rows, key=lambda r: (-r['hits'])):
        print('{:<22} {:<11} {:<17} {:>6} {:>7}  {:<11} {}'.format(
            r['crawler'][:22], r['operator'][:11], r['ip'][:17],
            r['hits'], r['probes'], r['verdict'], r['evidence'][:44]))

    print('\n{:<22} {:>9} {:>9} {:>8} {:>11}'.format(
        'CRAWLER', 'GENUINE', 'IMPOSTOR', 'MASKED', 'UNVERIFIED'))
    print('-' * 64)
    for token, agg in sorted(summary.items(),
                             key=lambda kv: -(kv[1]['real'] + kv[1]['fake'] + kv[1]['masked'])):
        print('{:<22} {:>9} {:>9} {:>8} {:>11}'.format(
            token[:22], agg['real'], agg['fake'], agg['masked'], agg['unknown']))
    print('\nMASKED = arrived via Cloudflare, so the logged IP is the edge, not the')
    print('crawler. Not judgeable by IP or rDNS until real_ip_header takes effect.')

    with open('/tmp/crawler-verification.json', 'w') as fh:
        json.dump(rows, fh, indent=2)
    print('\nDetail written to /tmp/crawler-verification.json', file=sys.stderr)


if __name__ == '__main__':
    main()
