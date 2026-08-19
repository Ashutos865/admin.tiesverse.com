#!/usr/bin/env python3
"""
Where are the attacks coming from?

Groups every attack probe by source IP, then resolves each IP to a country and
network operator via RDAP (the registry data — no GeoIP database to install or
keep updated). Cloudflare edge addresses are reported separately: those hide
the true origin, so counting them as a location would be wrong.

Writes /tmp/attack-geo.json for the report and prints a summary.
"""
import glob
import gzip
import ipaddress
import json
import re
import sys
import urllib.request
from collections import defaultdict

ATTACK = re.compile(
    r'wp-|\.php$|/\.git|\.env|\.aws|phpinfo|shell|alfa|xmlrpc|\.sql|adminer'
    r'|eval-stdin|cgi-bin|autodiscover|vendor/|\.ssh|credentials|\.svn|\.DS_Store'
    r'|@fs|secrets|serviceAccount|\.npmrc')

LINE = re.compile(
    r'(?P<ip>\d{1,3}(?:\.\d{1,3}){3}|[0-9a-fA-F:]{3,})\s+-\s+\S+\s+'
    r'\[(?P<ts>[^\]]+)\]\s+"(?P<m>\S+)\s+(?P<path>\S*)[^"]*"\s+(?P<code>\d{3})')

CLOUDFLARE = [ipaddress.ip_network(c) for c in (
    '173.245.48.0/20', '103.21.244.0/22', '103.22.200.0/22', '103.31.4.0/22',
    '141.101.64.0/18', '108.162.192.0/18', '190.93.240.0/20', '188.114.96.0/20',
    '197.234.240.0/22', '198.41.128.0/17', '162.158.0.0/15', '104.16.0.0/13',
    '104.24.0.0/14', '172.64.0.0/13', '131.0.72.0/22')]

# Which RDAP server to ask, by address block. ARIN redirects for other regions,
# but asking the right one directly is faster and avoids rate limits.
RDAP = ['https://rdap.arin.net/registry/ip/',
        'https://rdap.db.ripe.net/ip/',
        'https://rdap.apnic.net/ip/']


def via_cloudflare(ip):
    try:
        return any(ipaddress.ip_address(ip) in n for n in CLOUDFLARE)
    except ValueError:
        return False


_cache = {}


def lookup(ip):
    """Return (country, network name, operator) for an IP, via RDAP."""
    if ip in _cache:
        return _cache[ip]
    result = ('??', '', '')
    for base in RDAP:
        try:
            req = urllib.request.Request(
                base + ip, headers={'Accept': 'application/json',
                                    'User-Agent': 'attack-geo/1.0'})
            with urllib.request.urlopen(req, timeout=12) as res:
                d = json.load(res)
        except Exception:                                # noqa: BLE001
            continue
        country = d.get('country') or ''
        name = d.get('name') or ''
        org = ''
        for ent in d.get('entities', [])[:4]:
            vcard = ent.get('vcardArray')
            if vcard and len(vcard) > 1:
                for f in vcard[1]:
                    if f and f[0] == 'fn':
                        org = str(f[3])
                        break
            if org:
                break
        # Some registries put the country only on the parent object.
        if not country:
            for ev in d.get('remarks', []) or []:
                for lineitem in ev.get('description', []) or []:
                    m = re.search(r'\b([A-Z]{2})\b', str(lineitem))
                    if m:
                        country = m.group(1)
                        break
        result = (country or '??', name, org)
        break
    _cache[ip] = result
    return result


def main():
    by_ip = defaultdict(lambda: {'hits': 0, 'paths': set()})
    cf_hits = 0
    for path in sorted(glob.glob('/var/log/nginx/access.log*')):
        opener = gzip.open if path.endswith('.gz') else open
        try:
            with opener(path, 'rt', errors='replace') as fh:
                for line in fh:
                    m = LINE.search(line)
                    if not m:
                        continue
                    req = m.group('path') or ''
                    if not ATTACK.search(req):
                        continue
                    ip = m.group('ip')
                    if via_cloudflare(ip):
                        cf_hits += 1
                        continue
                    rec = by_ip[ip]
                    rec['hits'] += 1
                    if len(rec['paths']) < 4:
                        rec['paths'].add(req[:48])
        except OSError:
            continue

    ranked = sorted(by_ip.items(), key=lambda kv: -kv[1]['hits'])
    print('Resolving {} attacking IPs via RDAP...'.format(len(ranked)), file=sys.stderr)

    rows, by_country = [], defaultdict(lambda: {'hits': 0, 'ips': 0})
    for ip, rec in ranked:
        country, net, org = lookup(ip)
        by_country[country]['hits'] += rec['hits']
        by_country[country]['ips'] += 1
        rows.append({'ip': ip, 'hits': rec['hits'], 'country': country,
                     'network': net, 'operator': org,
                     'sample_paths': sorted(rec['paths'])})

    print('\n{:<17} {:>7}  {:<4} {:<22} {}'.format(
        'ATTACKER IP', 'HITS', 'CC', 'NETWORK', 'OPERATOR'))
    print('-' * 96)
    for r in rows[:30]:
        print('{:<17} {:>7}  {:<4} {:<22} {}'.format(
            r['ip'][:17], r['hits'], r['country'][:4],
            r['network'][:22], r['operator'][:34]))

    print('\n{:<8} {:>9} {:>8}'.format('COUNTRY', 'PROBES', 'IPs'))
    print('-' * 28)
    for cc, agg in sorted(by_country.items(), key=lambda kv: -kv[1]['hits'])[:20]:
        print('{:<8} {:>9} {:>8}'.format(cc, agg['hits'], agg['ips']))

    print('\nProbes relayed through Cloudflare (origin hidden): {}'.format(cf_hits))
    with open('/tmp/attack-geo.json', 'w') as fh:
        json.dump({'rows': rows, 'by_country': by_country,
                   'cloudflare_hidden': cf_hits}, fh, indent=2)
    print('Detail written to /tmp/attack-geo.json', file=sys.stderr)


if __name__ == '__main__':
    main()
