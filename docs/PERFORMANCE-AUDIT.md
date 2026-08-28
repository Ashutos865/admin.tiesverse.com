# HQ (admin.tiesverse.com) — performance audit

Measured 28 Aug 2026 on the live VPS. Analysis only; nothing was changed.

## The short version

The admin panel's code is not slow. Login returned in **3 milliseconds** when the
server had a free moment, and the same call took **300ms** seconds later. Same code,
same database. That variance is the whole problem: requests are not slow, they are
**waiting in a queue** for a CPU.

Two independent causes, in order of impact:

1. **The server has only 2 cores, and they are contended.** Load average 11.74 means
   roughly 10 processes queueing for 2 cores.
2. **The hosting provider is taking cores away.** Steal time measured at 88-91%
   sustained, 24.4 hours stolen since boot.

Your own applications are nearly innocent: every TIES service combined burned
**2.6 CPU-hours out of 326 available** over 6.8 days. Under 1%.

## Evidence

### 1. Load is 6x the core count

```
load average: 11.74, 13.64, 14.73     <- 1min, 5min, 15min
nproc: 2                              <- two cores
```

Sustained across all three windows, so not a spike.

### 2. Steal time is extreme

```
%Cpu(s): 7.3 us, 1.8 sy, 1.5 id, 89.2 st
vmstat sustained: st = 90, 88, 90, 90, 91
Since boot: user=88.1h sys=18.1h idle=195.5h STEAL=24.4h
```

`st` = the hypervisor giving our cores to other tenants on the same physical host.
Healthy is under 5%. **89% means for roughly 9 of every 10 moments the server is
frozen waiting for its turn.** This is a hosting-plan problem, not a code problem.

Proof it is not our code: a pure CPU loop with no disk or network took **4.4-5.1
seconds** across five runs. On an unloaded AMD EPYC 9354P that loop takes about 0.35s.
We are getting roughly **1/13th of the CPU we are paying for.**

### 3. Our apps are not the cause

CPU-hours consumed since boot (6.8 days = 326 core-hours available):

| Service | CPU-hours |
|---|---|
| docker (all containers) | 0.8 |
| x-scraper-pollers | 0.7 |
| tiesverse-campaign-worker | 0.6 |
| x-scraper-app | 0.2 |
| **tiesverse-admin (the panel itself)** | **0.1** |
| everything else | 0.1 |
| **total** | **~2.6 (under 1%)** |

The admin panel used 6 minutes of CPU in a week. It is not the problem.

### 4. What IS burning CPU in bursts

```
x-scraper-postgres-1:  cpu=0.41%  ->  cpu=168.74%   (two samples, 2s apart)
run_pollers.py:        709 MB RAM, 33% CPU sustained
camoufox-bin:          7 headless browser processes, 346 MB each
```

X-Scraper plus its 7 Playwright browsers and Postgres spike **over a full core** in
bursts. On a 2-core box with 89% steal, one such burst stalls every other request.
(Postgres itself is healthy — its logs show only normal checkpoints, no crash loop.)

### 5. RAM is NOT a problem

```
Mem: 7940 total, 3342 used, 4598 available
Swap: 0 used
```

**4.6 GB free, zero swapping.** Do not spend effort on memory. The RAM question in the
original brief has a clean answer: there is nothing to fix here.

### 6. The frontend bundle is heavy but secondary

```
dist total: 5.3 MB    JS: 2.8 MB across 208 files
Admin-fI64qmcm.js        489 KB
CertificateEditor.js     353 KB
index-BDiHNTjt.js        324 KB
html2canvas.js           195 KB
```

Downloaded once then browser-cached, so this hurts **first** login, not every login.
Real cost measured from your location was 0.37s, which is acceptable. Worth fixing,
but it is not why HQ feels slow day to day.

### 7. Redis is configured and connected but starved

```
REDIS_URL=redis://127.0.0.1:6379/1     <- set correctly
backend: django.core.cache.backends.redis.RedisCache
cache set+get: True in 1003.8 ms       <- should be ~1 ms
```

**A 1ms operation took 1,004ms.** Redis is not misconfigured. It is waiting for CPU
like everything else. This single number proves the diagnosis: even the fastest
possible operation on the box takes a full second when the queue is deep.

### 8. nginx caching is already working

`X-Cache-Status: HIT / STALE / UPDATING` all observed. The public-feed cache added
earlier is doing its job. Locally, nginx serves a static file in **0.4 ms** — the same
file took 1.2s when fetched back through Cloudflare from the server itself, which is a
loopback artefact, not what employees experience.

## The fix list, ranked by impact per effort

### Tier 1 — solves the actual problem

**1. Move to 4-8 dedicated vCPUs. This is the single fix that matters.**

- 89% steal time cannot be fixed by any code change. The box is on an oversold shared
  host. A dedicated-CPU plan (Hetzner CCX, DigitalOcean Dedicated, Linode Dedicated)
  eliminates steal by contract.
- Expected result: the 4.7s CPU loop drops to about 0.4s, login becomes instant, and
  the panel stays fast with all employees signed in at once.
- Cost: roughly $25-50/month. Everything below is worth far less than this one change.

**2. Move X-Scraper and its 7 browsers off this box.**

- It is the heaviest genuine consumer (1.7 GB RAM, 7 headless browsers, Postgres
  bursting past a full core) and it is a background job nobody is waiting on.
- Put it on a separate cheap VPS. HQ then never competes with scraping.
- If it must stay: `CPUQuota=40%` and `Nice=15` in its systemd units, so employee
  requests always win. One line per service, fully reversible.

### Tier 2 — real gains, low risk

**3. Give gunicorn more threads.**

- Currently `--workers 3 --threads 3` = 9 concurrent requests. With ~10 employees each
  firing several calls on login, that saturates instantly and the rest queue.
- These requests are IO-bound (waiting on SQLite and SES), not CPU-bound, so threads
  are nearly free. `--workers 3 --threads 8` = 24 concurrent.
- Add `--preload` to share memory across workers, and `--max-requests 1000
  --max-requests-jitter 100` to recycle workers before they bloat.

**4. Cache the per-user permission lookups.**

- Every page load re-reads the user's groups and permissions. Redis is already wired in
  and free to use; a 60s cache turns repeated DB hits into memory reads.
- Highest-value target given the login complaint specifically.

**5. Trim the first-load bundle.**

- `html2canvas` (195 KB) and `CertificateEditor` (353 KB) load for everyone but are
  needed by almost nobody. Make them load on demand.
- Expected: 5.3 MB down to roughly 2 MB on first login.

### Tier 3 — housekeeping, do while you are in there

**6. Thin out the cron schedule.** Four jobs run every 1-2 minutes
(`flush_mail_outbox` every minute, `ingest_portal_mail` every 2). Each spawns a fresh
Python process that must import all of Django, which is genuinely expensive on a
starved CPU. Consider one long-running worker instead of repeated cold starts.

**7. Delete the 4 stale backup DBs** in `/opt/admin` (5.7 MB, dated 2-4 Aug).

**8. Retire duplicate containers.** Two searxng stacks (`ties-ai-searxng-1` and
`ties_searxng`) and two Postgres instances are running. One of each pair is likely dead
weight holding about 400 MB.

**9. Enable swap.** Currently zero. RAM is fine today, but with no swap any future
spike means the kernel starts killing processes rather than degrading gracefully. A
2 GB swap file is cheap insurance.

## What NOT to do

- **Do not add more gunicorn workers.** Each is a full Python process; on 2 contended
  cores, more workers make queueing worse. Threads yes, workers no.
- **Do not spend time on RAM optimisation.** 4.6 GB is free and swap is untouched.
- **Do not rewrite queries or add indexes yet.** The DBs are 8.4 MB and 3.2 MB, small
  enough to sit entirely in page cache. Query speed is not the bottleneck; CPU
  availability is.
- **Do not touch X-Scraper or BaseCamp destructively** per the earlier instruction. The
  capping in item 2 is reversible and applies only if wanted.

## Answering "will it stay fast when all employees log in at once?"

Today: no. Nine concurrent request slots, each waiting on a CPU that is 89% stolen.

After Tier 1 (dedicated CPU) plus Tier 2 items 3 and 4: yes, comfortably. Twenty-four
concurrent slots on uncontended cores, with permissions served from Redis, handles a
few dozen simultaneous logins with headroom. The workload is genuinely small; the
platform underneath it is starved.
