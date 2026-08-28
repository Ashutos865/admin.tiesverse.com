# TIES Platform — Security Audit (scenario by scenario)

Audited 29 Aug 2026 against the LIVE system — settings, code, the server's
real ports and firewall, and live tests where a claim could be proven rather
than assumed. Same style as [MASTER-PLAN.md](MASTER-PLAN.md): plain language,
honest statuses, a task list. **This is an audit; the fixes below are
recommendations, applied only when approved** (some change behaviour or how
you log in).

Legend: ✅ verified good · ⚠️ gap, should fix · ❗ gap, fix soon

---

## 1. The attacker scenarios this audit walked through

1. A stranger on the internet scanning the server for open doors.
2. Someone brute-forcing the login page or SSH.
3. A fired / offboarded member trying to keep using their access.
4. Someone abusing the public forms (subscribe, register) to spam or poison data.
5. Someone forging the machine-to-machine calls (payment webhook, SES bounce webhook, click links).
6. Someone impersonating tiesverse.com in email (spoofing).
7. A leaked secret (password pasted in chat, a key in git).
8. Data loss (disk dies, database corrupted).
9. A malicious or compromised script inside a page (XSS).

---

## 2. What was VERIFIED GOOD — with the proof

### Doors and walls (scenario 1, 2)
- ✅ **Firewall default-deny; only 22, 80, 443 open** (plus an unused 8443
  rule). Every app port tested from the internet: 3000, 4600, 8010, 6379,
  5432, 8080 — **all unreachable**. Databases and Redis bind to localhost;
  even the docker containers publish only on 127.0.0.1 (docker normally
  bypasses ufw — here it can't).
- ✅ **fail2ban active** (1 IP currently banned) — brute-forcers get cut off.
- ✅ **Automatic security updates** (unattended-upgrades) running.
- ✅ Login throttled **10/min**, signup 8/min, OTP 12/min, password reset
  5/min — and **Cloudflare Turnstile is verified on the SERVER**
  (config/turnstile.py), not just shown in the browser.
- ✅ `DEBUG` off in production, and settings **refuse to boot live with the
  insecure default SECRET_KEY** (settings.py:53) — a genuinely good guard.
- ✅ `ALLOWED_HOSTS` and CORS are explicit allowlists; CORS applies to
  /api/* only. Security headers present (X-Frame-Options DENY, nosniff,
  Referrer-Policy, HSTS).

### The fired-member scenario (3) — tested live, not assumed
- ✅ **A deactivated user's still-valid JWT is rejected on the next
  request.** Proven: 200 while active → deactivated → **401 with the same
  token** → re-activated → 200.
- ✅ **Offboarding auto-revokes nightly** (Task 1, watched firing at
  00:50:01 IST) — closes the loop end to end.
- ✅ **Permission revocation lands instantly** (Task 8's signal-invalidated
  cache — proven live: grant visible immediately, revoke immediately).
- ✅ Password change requires an **OTP with an attempt counter** (Redis,
  10-minute expiry).

### Machine-to-machine calls (5)
- ✅ **Click/open tracking links are signed** (Django Signer): a forged
  token cannot redirect anywhere — tested, it lands on the homepage.
- ✅ Unsubscribe links signed the same way; List-Unsubscribe + one-click.
- ✅ Razorpay: webhook plus the 6-hourly reconciliation backstop.

### Email identity (6)
- ✅ SPF pass, DKIM pass, custom MAIL FROM (bounce.tiesverse.com),
  0.000% complaint rate. (DMARC is the gap — see S4.)

### Secrets and data (7, 8)
- ✅ `.env` is mode **600** and **not in git** (only `.env.example`s and a
  frontend file containing purely public values — the Turnstile *site* key
  is public by design).
- ✅ **Nightly database backups** since Task 7 (7 dated copies, both DBs).
- ✅ Every failure path now emails you: dead service, failing lane, hung
  lane, CPU steal. Silence = healthy.

---

## 3. The GAPS — ordered by how much they matter

### S1 ❗ SSH allows root login with a password (port 22)
- **Attack story:** every server on the internet gets thousands of
  root-password guesses a day. fail2ban slows this; it does not end it.
  One guessed/leaked password = total control of everything.
- **Fix:** key-only SSH (`PermitRootLogin prohibit-password`,
  `PasswordAuthentication no`). The deploy key already works, so nothing we
  do breaks — **but this changes how YOU log in** (Hostinger's browser
  console remains as your fallback), so it needs your explicit go-ahead.
- Effort: 2 minutes. Reversible from the Hostinger console.

### S2 ❗ The SES bounce webhook accepts anyone's word
- **Found:** `ses-notify/` is `AllowAny` with **no verification that the
  message really came from AWS**.
- **Attack story:** anyone who discovers the URL can POST fake "this address
  bounced/complained" events and quietly poison the master contact sheet —
  marking your 3,700 good contacts as dead, one by one.
- **Fix:** verify the SNS message signature (AWS signs every notification;
  ~30 lines with the certificate check) and drop anything unsigned.
- Effort: an hour with tests.

### S3 ⚠️ Public forms without rate limits
- **Found:** `subscribe/` (and to be verified: webinar registration) is
  `AllowAny` with **no throttle** — the `public_form 20/min` scope exists in
  settings but is not applied there.
- **Attack story:** a script subscribes 10,000 garbage addresses overnight →
  the master sheet fills with junk, welcome mails burn SES reputation.
- **Fix:** apply the existing `public_form` throttle scope + reject
  disposable-domain floods; optionally Turnstile on the public subscribe.
- Effort: minutes for the throttle.

### S4 ⚠️ DMARC is `p=none` — spoofing tiesverse.com emails is not punished
- **Attack story:** a phisher sends mail "from" tiesverse.com; receivers see
  your domain says "take no action against fakes."
- **Fix:** move to `p=quarantine` (fakes go to spam). Your SPF+DKIM already
  pass on all real mail, so legitimate sends are unaffected. One DNS record.

### S5 ⚠️ Everything runs as root
- Every service — Django, workers, node — runs as root, so any single code
  compromise owns the whole machine. Standard fix is a service user; it
  touches file ownership everywhere, so it's a planned evening, not a tweak.

### S6 ⚠️ Backups live on the same disk they protect
- Nightly backups (good) die with the disk (bad). **Cheap fix:** the
  codebase already has R2 storage (career_app) — one scheduler lane can copy
  the weekly backup off-box. Effort: small.

### S7 ⚠️ Passwords have been shared in chat and are stored in notes
- The Hostinger FTP password and (historically) VPS root passwords were
  pasted in chat. Treat them as exposed: **rotate the FTP password** in
  hPanel, and prefer the pattern "user types password at the moment of use."

### S8 (low, for completeness)
- Unused ufw rule for 8443 (nothing listens) — delete for tidiness.
- 3 `dangerouslySetInnerHTML` uses (TiesDocs, ArticleBody) — they render
  **admin-authored** content only, so the risk is a compromised admin
  account, not the public; keep them off any user-generated input.
- JWT access tokens live 24 h. Deactivation kills them instantly (proven),
  so the residual risk is only a *stolen* token from a still-active user;
  shortening to a few hours is a later nicety, not urgent.
- Port-scan note: an external probe of 8010 gave a false "open" (a
  middlebox answers SYN); curl proves nothing responds. Documented so the
  next audit doesn't re-panic.

---

## 4. Recommended order (awaiting your go-ahead)

| # | Fix | Effort | Needs from you |
|---|---|---|---|
| 1 | S2: verify SNS signatures on ses-notify | ~1 h | just "go" |
| 2 | S3: throttle subscribe (+ registration check) | minutes | just "go" |
| 3 | S4: DMARC `p=quarantine` | 1 DNS record | you edit DNS, or give me Cloudflare access |
| 4 | S1: key-only SSH | 2 min | your explicit OK (changes your login) |
| 5 | S6: weekly off-box backup to R2 | small | just "go" |
| 6 | S7: rotate FTP password | 2 min | you, in hPanel |
| 7 | S5: non-root service user | an evening | schedule it |

## 5. What this audit did NOT cover (honesty)
Vyom/X-Scraper application code (out of scope by instruction — only their
network exposure was checked, and it is clean); the Hostinger website's PHP
(`share.php` — small and previously reviewed, but not re-audited today);
deep dependency CVE scanning (worth a `pip audit` / `npm audit` pass as a
follow-up); and social engineering — no technology fixes someone being
talked into sharing a password.
