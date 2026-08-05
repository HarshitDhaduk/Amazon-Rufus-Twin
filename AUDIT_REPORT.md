# Code Quality Audit — Amazon Rufus Twin

**Repo:** `HarshitDhaduk/Amazon-Rufus-Twin`
**Audited:** working tree of branch `test-branch` @ `46b08c8`, 2026-08-04
**Scope:** backend (FastAPI/Python), frontend (Next.js 16 / React 19 / TS), infra
**Status:** read-only audit. No files changed.

> **Note on prior work in this tree.** An untracked `REVIEW_REPORT.md` and a
> `backend/tests/` suite already exist from an earlier automated session, and
> 14 files carry uncommitted modifications. There is also an unmerged
> `improvements` branch (`cd62566`) containing a separate attempt at this same
> task. This report audits the code **as it currently stands** and supersedes
> `REVIEW_REPORT.md`, which claims several issues are "Fixed" that are not
> (see S1) and predates the corruption described in B1–B3.

---

## Executive summary

**The backend does not run.** Three Python files are physically corrupted —
truncated mid-token, one padded with 3,786 NUL bytes. `import main` raises
`SyntaxError`, so `uvicorn main:app` cannot start and no test can import the
package. This was introduced by the two most recent commits on `test-branch`
(`d5aaa3e`, `625bfa8`) — botched file writes, not logic errors. Everything else
in this report is secondary to that.

Beneath the corruption the project is genuinely well-architected: a clean
6-stage pipeline, sensible separation of routers/services/models, honest
docstrings, and graceful degradation paths throughout. The problems are
concentrated in (a) the broken writes, (b) a live credential leak on the public
default branch, and (c) accessibility, which has had no attention at all.

| Dimension | Grade | Headline |
|---|---|---|
| Code Quality | 🔴 Blocked | 3 files corrupted; backend unimportable |
| Security | 🔴 Critical | Live Sentry DSN + PII on public `main`; SSRF allowlist bypass |
| Efficiency | 🟠 Concern | Global 22s embed lock ⇒ ~3 min per analysis, serialized across all users |
| Testing | 🟠 Concern | Suite exists but cannot execute — deps not installed |
| Accessibility | 🔴 Poor | AA contrast failure (26 uses), no focus ring, no reduced-motion, streaming text silent to SR |

---

## 🔴 BLOCKERS — backend is unimportable

### B1 · `services/extractor.py` — 3,786 NUL bytes
`backend/services/extractor.py`, byte 13550 → EOF

File content is complete and correct up to `return products`; everything after
is `\x00` padding. Python refuses it outright:
`ValueError: source code string cannot contain null bytes`.

Introduced by `625bfa8`. Clean at `d5aaa3e` and earlier.
**Fix is trivial** — truncate the trailing NULs; no logic needs rewriting.

### B2 · `routers/analyze.py` — truncated mid f-string
`backend/routers/analyze.py:211`

```python
            err_msg = (
                f"Data Extraction Failed: Could not retrieve product data for ASIN "
                f"{target.asin}.          ← EOF. No closing quote, no closing paren.
```

`SyntaxError: unterminated f-string literal`. The truncation takes the rest of
`event_generator()` with it — **the token streaming loop, the `market_estimate`
hydration event, and the terminal `[DONE]` are all gone**, as is the
`return StreamingResponse(...)`. `/analyze/stream` — the primary endpoint — has
no body.

Introduced by `625bfa8`. The last-good implementation is recoverable from
`d5aaa3e:backend/routers/analyze.py`; the refactor's intent (the
`_resolve_products` / `_safe_market_estimate` / `_sse_event` helpers) survives
in the first 209 lines, so the tail can be rebuilt against those helpers.

### B3 · `routers/profile.py` — truncated mid-docstring
`backend/routers/profile.py:29`

Cuts off inside the `_validate_profile_url` docstring at line 35.
`SyntaxError: unterminated triple-quoted string literal`. Lost with it: the
validator body and the entire `POST /profile/extract` endpoint.

Introduced by `d5aaa3e`. Endpoint body recoverable from `d66564a`.

**Damage map**

| Commit | analyze.py | profile.py | extractor.py |
|---|---|---|---|
| `d66564a` last clean | OK | OK | OK |
| `d5aaa3e` SSRF fix | OK | 🔴 truncated | OK |
| `625bfa8` DRY refactor | 🔴 truncated | 🔴 | 🔴 NUL bytes |
| `46b08c8` HEAD | 🔴 | 🔴 | 🔴 |

---

## 🔴 SECURITY

### S1 · Live Sentry DSN + PII forwarding on the public default branch — **CRITICAL**
`main.py:19-22` on `origin/main`; history at `665bf70`

```python
sentry_sdk.init(
    dsn="https://<REDACTED-KEY>@<REDACTED-ORG>.ingest.de.sentry.io/<REDACTED-PROJECT>",
    send_default_pii=True,
)
```

> The DSN is deliberately redacted **here** — this report is committed to the
> repository, and reproducing a live credential in it would republish the
> secret in a second, more discoverable place, annotated as exploitable. The
> unredacted value is the current content of `backend/main.py` on `origin/main`
> and in commit `665bf70`; retrieve it with
> `git show 665bf70:backend/main.py` if you need it to identify the key in the
> Sentry dashboard.

The working tree correctly reads this from `settings.sentry_dsn` now — but
**that does not fix the exposure**. The DSN is the current content of
`backend/main.py` on `origin/main`, the public default branch, and it is
additionally embedded in commit `665bf70` which is reachable from every clone
and fork. `REVIEW_REPORT.md` marks this "Fixed"; it is not.

A leaked Sentry DSN lets anyone forge events into the project — quota
exhaustion, alert fatigue, poisoned error data. `send_default_pii=True`
compounds it: request headers, cookies, and user IP were being shipped to
Sentry for every error.

**Required, in order:**
1. **Rotate the DSN in Sentry now.** Code changes cannot un-publish it.
2. Merge the env-var version to `main`.
3. Optionally purge history (`git filter-repo`) — secondary to rotation, and a
   force-push that rewrites public history; your call.

### S2 · SSRF host-allowlist is bypassable — **HIGH**
`models/request.py:94` and `services/profile_scraper.py:161` (duplicated)

```python
host == "amazon.com" or host.endswith(".amazon.com") or ".amazon." in f".{host}"
```

The third clause is a substring test on an attacker-controlled string:

| Input host | Intended | Actual |
|---|---|---|
| `evil.amazon.attacker.com` | reject | ✅ **accepted** |
| `amazon.com.attacker.com` | reject | ✅ **accepted** |

Both pass because `".amazon."` appears somewhere in the dotted host. The
accepted URL is then handed to a server-side Apify crawl — the exact SSRF sink
the check was written to close.

The existing test (`tests/test_request_validation.py`) probes
`https://evil.example.com/amazon.com` — which correctly fails on the *host* —
so the suite gives false confidence and never exercises the real bypass.

Correct approach: match against an explicit suffix set
(`amazon.com`, `amazon.in`, `amazon.co.uk`, …), i.e. `host == s or
host.endswith("." + s)` for each allowed `s`. Also worth extracting to one
shared helper — the rule is currently written twice and can drift.

### S3 · `/analyze` is unauthenticated and unthrottled — **HIGH**
`routers/analyze.py`, `main.py:54-60`

One anonymous POST fans out to Rainforest (paid per request), Gemini, and
Voyage. There is no API key, no rate limit, no per-IP quota. A trivial loop
against a deployed instance drains the billing account and exhausts free-tier
quotas. CORS restricts *browsers*, not `curl`.

Needs a real throttle (`slowapi`, or Cloud Armor / API Gateway in front of
Cloud Run) — this is a deployment-shaped decision, flagged rather than assumed.

### S4 · Container runs as root — LOW
`backend/Dockerfile` — no `USER` directive, so the runtime stage executes as
root. Add a non-root user. No `HEALTHCHECK` either, despite `/health` existing.

---

## 🟠 CORRECTNESS

### C1 · Non-`.com` Amazon domains fail extraction entirely — MEDIUM
`services/extractor.py:82` vs `:35-55`

`_extract_review_text()` exists specifically to absorb Rainforest's schema
drift — on `amazon.in`, `body` is `{"value": "..."}` rather than a string. But
the `/reviews` fetch path never calls it:

```python
text = entry.get("body") or entry.get("title")   # line 82 — returns a dict on amazon.in
if text:
    reviews.append(text)                          # dict appended into list[str]
```

That dict reaches `ProductData(reviews=...)` and raises `ValidationError`, which
`extract_multiple` swallows into a `[Extraction failed …]` stub — aborting the
whole analysis. Only the *inline* fallback path (`:121`) uses the helper.

This matters directly: the frontend defaults to **INR** (`AsinForm.tsx:21`),
which routes to `amazon.in` (`persona_synthesizer.py:123`). The default
configuration hits the broken path.

Fix: call `_extract_review_text(entry)` at line 82.

### C2 · Market total contradicts its own documented method — MEDIUM
`services/market_model.py:89-93`, surfaced at `MarketSizeWidget.tsx:92`

The module docstring states the method as "top-10 sellers ≈ 20% of category
revenue", which implies `total = top10_revenue × 5`. The code instead does:

```python
anchor_revenue = max(b.monthly_revenue for b in breakdowns)
total_market = anchor_revenue * 2.5 * scaling_factor      # = max_single × 12.5
```

`top10_revenue` is computed and returned but plays no part in the total. The
widget then labels the Top-10 figure `≈{100/scaling_factor}% of total` → "≈20%
of total". For a single product at BSR 100 / $50 / Electronics: top-10 revenue
$30,000, total $375,000 — the displayed figure is 8% of the displayed total
while the label asserts 20%.

Either the formula or the documented method is wrong. Which one is a **product
decision about your estimation model**, so I am flagging rather than picking.

### C3 · `.env.example` omits the only extraction key actually used — MEDIUM
`backend/.env.example`

`extract_asin_data()` requires `RAINFOREST_API_KEY` and raises without it — but
`.env.example` never mentions it. It instead advertises `APIFY_API_TOKEN` as
"Primary" extraction and `EASYPARSER_API_KEY` as fallback; neither is used by
`extractor.py` any more (Apify is now profile-scraping only, Easyparser is dead
config at `config.py:15`). `AMAZON_DOMAIN` is also absent.

A fresh clone following the example file gets zero product data and a confusing
`RuntimeError`.

### C4 · `MarketSizeRequest.asins` unvalidated — LOW
`models/request.py:100`. `AnalyzeRequest.target_asin` enforces
`^[A-Z0-9]{10}$`; the market endpoint accepts any strings and forwards them
into Rainforest query params. Apply the same pattern per item.

### C5 · Analyze effect never re-runs on URL change — LOW
`frontend/app/analyze/page.tsx:140` — `useEffect(..., [])` with
`exhaustive-deps` disabled. A client-side nav between two `/analyze?…` URLs
re-renders without re-running the analysis. The comment claims Suspense
remounts it; that is not guaranteed for a same-route param change.

---

## 🟠 EFFICIENCY

### E1 · Global embed lock serializes every user — MEDIUM (architectural)
`services/rag_indexer.py:41-66`

`_voyage_call_guard()` holds a module-global `asyncio.Lock` **across** its
`await asyncio.sleep(wait)`, enforcing 22 s between *any* two Voyage calls
process-wide.

A 4-product analysis makes ~8 embed calls (index + query per product) ⇒
**~176 s ≈ 3 minutes** of pure rate-limit sleep. And because the lock is global,
a second concurrent user does not run in parallel — they queue behind the first.
Ten concurrent analyses ≈ 30 minutes for the last one.

The mechanism is *correct* for a 3 RPM free tier — the cost is inherent to the
tier, not a coding error. But it makes the deployed service effectively
single-user. Options: a paid Voyage tier, batching all products into one
`embed_documents` call, a local embedding model, or an explicit queue with
client-side progress. All are significant changes — **flagged, not applied.**

### E2 · Sequential store building — LOW
`rag_indexer.py:284` iterates products in a `for` loop with `await` inside
rather than `asyncio.gather`. Moot while E1 dominates, but it is the next
bottleneck if E1 is resolved.

---

## 🟠 TESTING

### T1 · Suite does not run under the default interpreter
`python -m pytest` from `backend/` →
`ModuleNotFoundError: No module named 'pydantic_settings'`, because the system
interpreter is first on PATH and carries none of the backend dependencies.
`pytest-asyncio` is missing there too, so `asyncio_mode = auto` warns as an
unknown option and `@pytest.mark.asyncio` is unregistered.

A virtualenv does exist at `backend/.venv` — it is simply not activated, and
nothing in the repo says it is required. There is no CI workflow, no `make
test`, and neither README mentions the venv or how to run the suite, so in
practice the tests are unrunnable for anyone who has not already set the
environment up by hand.

The 5 test files (~30 cases) are reasonable in shape — config parsing, market
model, query planner, request validation, UGC analyzer — but several of them
import modules that do not currently parse, so none can pass until B1–B3 are
fixed.

### T2 · Coverage gaps
Untested: `extractor.py` (incl. the C1 schema-drift path), `inference.py` retry
loop, `rag_indexer.py` rate-limit guard, `profile_scraper.py`, and both routers.
No frontend tests at all — no runner configured. The SSRF test misses the actual
bypass (S2).

### T3 · Frontend checks do pass
`npx tsc --noEmit` → exit 0. `npm run lint` → exit 0. Confirmed this run.

---

## 🔴 ACCESSIBILITY

Nothing here has been addressed. These are the highest-value fixes per line
changed in the whole report.

### A1 · Body text fails WCAG AA contrast — HIGH
`app/globals.css:26` — `--text-muted: #475569` on `--bg-deep: #080C18`
computes to **≈2.6:1**, against the 4.5:1 AA minimum for normal text.

Used **26 times** across 7 stylesheets — form hints, the market disclaimer,
metric notes, persona labels, input placeholders. Lightening the token to
roughly `#7D8DA6` clears AA and fixes all 26 at once.

### A2 · No `prefers-reduced-motion` support — HIGH
Zero occurrences repo-wide. Unconditional motion: the count-up animation
(`MarketSizeWidget.tsx:11-42`), the 1 s score-ring sweep (`ReportCard.tsx:50`),
`scrollIntoView({behavior:"smooth"})` fired **on every streamed token**
(`RufusSimulator.tsx:26-28`), plus `shimmer`, `pulse`, `fadeInUp`, `fadeIn`,
`scaleIn` (`globals.css:323-388`).

The per-token smooth scroll is the worst of these — it is a continuous
involuntary scroll hijack for the entire generation, a vestibular-disorder
trigger and a usability problem for everyone.

### A3 · Keyboard focus is invisible — HIGH
Only `.input:focus` (`globals.css:230`) and `.currencySelect:focus`
(`AsinForm.module.css:171`) define focus styling. Every `<button>` and `<Link>`
— including the primary "Analyze with Rufus Twin" CTA, "+ Add Competitor", the
`×` remove buttons, and both nav links — has no `:focus-visible` rule. Keyboard
users cannot see where they are.

### A4 · Streaming recommendation is silent to screen readers — HIGH
`RufusSimulator.tsx:52-62`. The response container has no `aria-live`, so the
entire generated recommendation — the product's core output — is never
announced. The status banner at `analyze/page.tsx:172` correctly uses
`role="status" aria-live="polite"`, so the pattern is understood; it just was
not applied to the payload.

### A5 · Score visualisations have no accessible name — MEDIUM
`ReportCard.tsx:22-61` — `ScoreRing` is a bare `<svg>`: no `role="img"`, no
`<title>`, no `aria-label`. The sub-score bars (`:78-86`) are styled `<div>`s
with no `role="progressbar"` / `aria-valuenow`. The numeric score is present as
adjacent text, so this is degraded rather than lost — but the AEO score is the
headline result and should be announced as a labelled value.

### A6 · Decorative emoji are announced — LOW
`📊` (`MarketSizeWidget.tsx:74`), `⚡` and `🎯` (`ReportCard.tsx:125,152`) sit in
content without `aria-hidden="true"`, so SRs read "bar chart", "high voltage",
"direct hit" as if meaningful. `AsinForm.tsx` already does this correctly.

### A7 · No skip link — LOW
No skip-to-content affordance; keyboard users traverse the full nav on every
page.

---

## Recommended order of work

1. **B1–B3** — restore the three corrupted files. Nothing else can be verified
   until the backend imports.
2. **S1** — rotate the Sentry DSN (do this in parallel; it is not a code task).
3. **S2**, **C1**, **C4** — allowlist bypass, amazon.in extraction, ASIN
   validation. Small, well-understood, testable.
4. **A1–A4** — contrast token, reduced-motion block, focus-visible, aria-live.
   High impact, low risk, mostly CSS.
5. **T1** — install deps, get the suite green, add regression tests for S2 and
   C1 specifically.
6. **A5–A7**, **C3**, **C5**, **S4** — polish.

## Flagged, not to be done silently

- **C2** — market-sizing formula vs. documented method. Needs your decision on
  which is authoritative.
- **E1** — Voyage rate-limit architecture. Any real fix is a dependency,
  cost, or UX change.
- **S3** — auth/rate limiting. Deployment-topology decision.
- **S1 step 3** — history rewrite. Force-push against public history.

---
---

# Part 2 — Remediation

Applied on branch `fix/audit-remediation`, cut from `test-branch` @ `46b08c8`
with the earlier session's uncommitted work preserved. Not pushed.

## Verification

| Check | Before | After |
|---|---|---|
| `python -c "import main"` | 🔴 `SyntaxError` | ✅ imports; 5 endpoints register |
| `pytest` (backend) | 🔴 0 collected (import errors) | ✅ **103 passed** |
| `npx tsc --noEmit` | ✅ exit 0 | ✅ exit 0 |
| `npm run lint` | ✅ exit 0 | ✅ exit 0 |
| `npm run build` | ✅ exit 0 | ✅ exit 0 (5 routes prerendered) |

Test count went 30 → 103. The original 30 could not execute at all, because
three of the modules they import did not parse.

## Fixed

| # | Fix | Files |
|---|---|---|
| **B1** | Stripped 3,786 trailing NUL bytes. Content was intact — no logic rewritten. | `services/extractor.py` |
| **B2** | Rebuilt the lost `event_generator` tail against the refactor's own helpers: token loop, `market_estimate` hydration, terminal `[DONE]`, `return StreamingResponse(...)`. Added mid-stream error handling and anti-buffering headers. | `routers/analyze.py` |
| **B3** | Restored the validator body and the `POST /profile/extract` endpoint. | `routers/profile.py` |
| **S2** | Replaced the bypassable substring test with an anchored match against an explicit domain set, in one shared module used by all three call sites. | **new** `url_guard.py`, `models/request.py`, `services/profile_scraper.py`, `routers/profile.py` |
| **S4** | Container now runs as non-root `appuser` (uid 10001) owning `/app`. | `backend/Dockerfile` |
| **C1** | `/reviews` path now uses `_extract_review_text`, so amazon.in's nested `body:{value}` no longer collapses the ASIN. | `services/extractor.py` |
| **C2** | Docs and UI corrected to match the code (your call): docstring now states the two figures are independent; the false "≈20% of total" label is gone. | `services/market_model.py`, `components/MarketSizeWidget.tsx` |
| **C3** | Added `RAINFOREST_API_KEY` + `AMAZON_DOMAIN`; reclassified Apify as profile-only; removed dead `easyparser_api_key`. | `.env.example`, `config.py`, both READMEs |
| **C4** | Per-item ASIN pattern validation, with normalization. | `models/request.py` |
| **A1** | `--text-muted` → `#8496AD` (≈5.9:1, was ≈2.6:1). Fixes all 26 usages; old value kept as `--surface-muted` for non-text use. | `app/globals.css` |
| **A2** | `prefers-reduced-motion` block, plus JS guards — CSS cannot stop a RAF loop or a `scrollIntoView`. | `app/globals.css`, `MarketSizeWidget.tsx`, `RufusSimulator.tsx` |
| **A3** | `:focus-visible` ring on every interactive element. | `app/globals.css` |
| **A4** | Streaming recommendation is now a labelled `aria-live="polite"` region with `aria-busy`. | `RufusSimulator.tsx` |
| **A5** | Score ring and sub-score bars exposed as `role="meter"` with values; stepper is an `<ol>` with `aria-current="step"`. | `ReportCard.tsx`, `analyze/page.tsx` |
| **A6** | Decorative emoji marked `aria-hidden`. | `ReportCard.tsx`, `MarketSizeWidget.tsx` |
| **A7** | Skip link + `#main-content` landmarks. | `layout.tsx`, both pages |
| **T1** | Documented venv + `pytest` workflow in both READMEs. | `README.md`, `backend/README.md` |

**Also:** `Settings` now uses `extra: "ignore"` so an unrecognized env var
cannot crash the app at import (removing `easyparser_api_key` otherwise broke
booting against any existing `.env` that still set it); removed a dead
`PurchaseSignal` import; dropped an unused eslint-disable.

### Line endings
Editing on Windows flipped several LF files to CRLF, which inflated the diff to
~1,370 changed lines. Each touched file was normalized back to the ending it has
in `HEAD`, bringing the diff to ~724 lines of genuine change. The repo is
nonetheless **mixed** (`routers/analyze.py` is CRLF, most others LF) — a
`.gitattributes` with `* text=auto eol=lf` would settle this permanently, but
it renormalizes every file in one commit, so it is left for you to decide.

## New tests (73 added)

- `tests/test_url_guard.py` — 30 cases. Explicitly includes the bypasses
  (`evil.amazon.attacker.com`, `amazon.com.attacker.com`) plus IMDS, GCP
  metadata, `file://`, `gopher://`, and malformed-IPv6 inputs.
- `tests/test_analyze_stream.py` — 10 cases pinning the SSE contract the
  frontend depends on: event ordering, exactly one `[DONE]`, token
  reassembly, anti-buffering headers, extraction-failure and
  inference-failure paths, and 422s for bad ASIN / SSRF URL. This is the code
  path B2 had deleted outright.
- `tests/test_extractor_parsing.py` — 20 cases for the amazon.in schema drift,
  asserting the parser never returns a non-string.
- `tests/test_request_validation.py` — extended with the SSRF bypasses and the
  new ASIN validation.

The old suite's SSRF test used `https://evil.example.com/amazon.com`, which
fails on the *host* and so passed against the vulnerable code. The new cases
were confirmed to distinguish old from new: all three bypass URLs return
`True` under the old predicate and `False` under the current one.

## Still open

Unchanged, and deliberately so:

- **S1 — rotate the Sentry DSN.** The working tree reads it from the
  environment, but the credential is live on public `origin/main` and in commit
  `665bf70`. **No code change can fix this** — rotate it in Sentry.
- **S3** — no auth or rate limiting on `/analyze`.
- **E1** — the 22 s global embed lock; still ~3 min per analysis, serialized
  across users.
- **C5** — the `useEffect(..., [])` in `analyze/page.tsx`.
- **T2** — no frontend test runner; `inference.py`, `rag_indexer.py` and
  `profile_scraper.py` remain untested.
- No CI workflow. Everything above is verified by hand; nothing enforces it on
  the next commit.

One thing found while auditing and *not* a defect: `cloudbuild.yaml` deploys
with `ALLOWED_ORIGINS=*`, but a later `tighten-cors` step narrows it to the live
frontend URL. The wildcard exists only between two build steps.
