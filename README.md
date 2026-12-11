# homelab-dashboard

Self-built dashboard for the homelab, replacing Homarr. React 19 + Motion + Tailwind on the front, a
Python standard-library API (plus py_webauthn for passkeys) on the back, one image. Deployment, DNS and SSO live in the homelab
repo (`k3s/platform/84-dashboard.yaml`, develop.md section 23).

## Layout

| Path | What |
| --- | --- |
| `backend/app.py` | HTTP: static files, `/api/topic/<name>`, `/api/stream` (server-sent events), auth via Authentik headers, app health checks |
| `backend/sources.py` | Data loaders (weather, cluster, CI/CD, AI usage, …), carried over from the old ops panel |
| `backend/integrations.py` | Key information from inside each app (topic `appinfo`): Proxmox, TrueNAS, PBS, AdGuard, Jellyfin, Immich, Sonarr/Radarr, Paperless, FreshRSS, … Credentials come from env (Secret `dashboard/integrations`) |
| `backend/repos.py` | 代码 page topics `code`, `codesum`: the five deploying repositories, each recent commit through 提交 → 检查 → 镜像 → 扫描 → 部署 → 运行 (Forgejo commits, Actions tasks, PRs; Argo CD sync/history), who works on them (ailive sessions, agent tasks). Read only, cached 45 s |
| `backend/contrib.py` | Topic `contrib`: ambient contribution graph, commits per local day (DASH_TZ, default America/New_York) on the five deploying repositories over 53 weeks, plus commits by hour of the last 30 days. CI's `Deploy sha-…` commits are left out. Cached 10 min |
| `backend/infra.py` | Infra page topics `pve`, `nas`, `storage`, `health` (TrueNAS heatmaps, free space everywhere, PVCs, Scrutiny, Kuma) |
| `backend/stocks.py` | 股票 page (`/stocks`) and the home summary, topic `stocks` (admin mode): every 5 minutes, four read-only GETs to Financial Brain (`/api/v1/stock/portfolio`, `/live`, `/net-value`, `/sparklines`) put together: holdings and totals at Financial Brain's quoted prices, accounts as each broker stated them, today's net value (one point per 5 minutes) and each stock's session sparkline. Without quotes or charts the page says so and shows the statement; a broker sync silent for three of its intervals (5 minutes, IBKR Flex hourly) shows as late on the accounts tab |
| `backend/brokers.py` | 股票 page 券商登录 (admin mode): one button per broker to log in again on the broker's own page. Asks mch-brain's broker-sync login port (`BROKER_SYNC_URL`, default `http://broker-sync.quant.svc:8090`, reachable only from the dashboard) for the link, sends the browser there, and takes the broker's return at `/api/brokers/robinhood/callback` and `/api/brokers/snaptrade/return`. Fidelity and E*TRADE only while their SnapTrade connection is disabled; Robinhood always (paste box if Robinhood refuses the return address); IBKR links to Client Portal. No password, token or key passes through. |
| `backend/power.py` | 资源 page 电量 card (topic `power`): watts per physical machine, modelled as idle + span × CPU use (per-machine estimates in `PROFILES`) plus the GPU power nvidia-smi measures; kWh per local day over 30 days; rule-based saving tips (idle GPU, idle roaming machine, `performance` governor). `POWER_TARIFF` (JSON in `deploy/dashboard.yaml`: marginal price per kWh, per-bill fixed charge, the latest electricity bill) adds the cost: price backed out of the bill, monthly cost at the last 7 days' pace, the homelab's share of the bill |
| `backend/apps.json` | App catalogue: groups, links, health URLs, icons |
| `web/src/lib` | Event-stream store, spring presets, router, types |
| `web/src/components` | Shell (sidebar, tabs, status line, keys), Card (expandable), Num/Digits, Segmented, ⌘K palette |
| `web/src/pages` | 首页 (`Home`), 基础设施 (`Infra`), AI · Agents (`Ai`), 代码 (`Code`), … |
| `web/src/widgets` | Portal tiles with hover cards, weather/globe, media row, infra and AI cards |

## How data flows

The browser opens one `EventSource` on `/api/stream?topics=…` for the topics on screen. The backend
loads a topic only while someone subscribes, on the topic's interval (`TOPICS` in `app.py`), and
pushes it only when its JSON changed. Components read topics with `useTopic()`; numbers roll and
charts tween to new values instead of re-rendering from scratch.

**Empty, failed, offline.** A card with nothing to draw says why (`components/Pending.tsx`): the
source's error in amber (`ok:false` or `error` on the topic, even when the card reads a nested field),
`暂无数据` when the topic arrived empty, `loading…` while waiting, and `连不上服务器，正在重试…` when
the stream is down. The stream reconnects by itself: the browser retries a dropped connection, and
when it gives up (an HTTP error such as a 502 from the outpost during a deploy) `lib/stream.ts` opens a
new one after 1 s, 2 s, 4 s… up to 30 s, with some jitter. An expired login stops the retries and goes to
the login page (`lib/session.ts`). Header badges such as "全部正常" or "共剩 X" only appear when there is data.
Every card renders inside an error boundary (`components/Boundary.tsx`), and so does every page, so
one malformed snapshot breaks one card, not the app; the card retries on the next event.

**Admin mode (financial pages).** 信用卡, 消费建议 and the home-page card summary (Financial Brain) are hidden
until an admin (Authentik group `homelab-admins`) unlocks admin mode with the admin password, from
the sidebar or the `/` palette. The server enforces it: `POST /api/admin/unlock` sets an HttpOnly,
`SameSite=Strict`, `Path=/api` cookie (HMAC over user and expiry, 12 h), and the `cards` topic and
`/api/cards/*` answer 404/403 without it; a stream carrying financial topics ends every 5 min so a
lock in another tab takes effect. Locking clears the financial topics from the browser cache. Secret
`admin-gate` holds `ADMIN_PASSWORD` and `ADMIN_SESSION_KEY` (homelab `scripts/save_dashboard_admin.py`);
without it the financial pages stay locked. `scripts/admin-gate.sh off|on|status` turns the password
step off or on (ConfigMap `admin-gate`, `ADMIN_GATE`); off means admins see them at once, as before.
Wrong passwords: 5 per user per 5 min per replica.
**Passkey** (`backend/passkeys.py`, py_webauthn from `backend/requirements.txt`): after typing the password
once, the dialog adds a passkey (Google Password Manager, iCloud Keychain, security key); from then on it asks
for the passkey as soon as it opens, and the password stays as the other way in. User verification (fingerprint,
face or screen lock) is required, a challenge works once, and adding a passkey always takes the password.
Public keys and challenges are in filehub's state database (`passkey_store.py`; only dashboard pods reach
filehub), so with filehub down only the password works. Changing the admin password or session key voids every
passkey (they stop working; they would work again only if both the old password and the old session key came
back): that is how to revoke a lost one. filehub only stores: keys and challenges carry a MAC
the dashboard checks, so writing that database adds no way in. The iPhone app (WKWebView) has no passkeys. `PASSKEY_RP_ID` / `PASSKEY_ORIGIN` default to `home.dev.example.com`.

**Cache first.** Every topic snapshot is also kept in `localStorage` (`topic:<build>:<name>`,
written at most every 2 s), so a reload paints the last known data at once and the stream replaces
it as it arrives. While any topic on screen still shows cached data, the status line says
`cache <age> old` (amber) instead of `sse … ago`. The cache is per build (a deploy starts cold, so
an old data shape is never rendered), entries older than 24 h are dropped, and it is cleared when
`/api/whoami` returns a different user than the one who filled it. If rendering still crashes, the
app clears the cache and reloads once. The data stays in the browser after logging out of Authentik
(until replaced or 24 h old); clear site data on a borrowed device. Static files: `/assets/*`
(hashed) are immutable, `index.html` is `no-cache`, other public files (icons, globe textures) are
cached for a day; all are `private` (behind SSO, so no shared cache) and carry an `ETag`, so
revalidation is a body-less 304.

## Motion rules

The bar is airbnb.com's feel, measured with a frame-timing probe (2026-11-07): short transitions
on transform only, a decelerating curve, native scroll.

- **Hover, press, entry and pop-ups are CSS**, so they run on the compositor and not in JS:
  - `.lift` (hover rises 2 px, press scales to 0.98), `.rise` (cards fade up 25 ms apart),
    `.page-in`, `.pop` and `.typed`.
  - The curves are `--ease-out` (`cubic-bezier(0.2, 0, 0, 1)`) and `--ease-spring` (a spring
    written as CSS `linear()`).
- **Motion (`web/src/lib/motion.ts`) only where CSS can't do it:** detail sheets with
  drag-to-close, the nav pill, number roll-ups and charts.
  - **No `layoutId` on cards:** live data re-renders them every few seconds, and Motion would
    measure their layout each time.
- **Only `transform` and `opacity` animate.** Never `width` or `padding`; collapsing the sidebar
  is instant.
- **No `backdrop-filter` anywhere.** Blur is recomputed on every frame that anything behind it
  moves. Bars and overlays are opaque instead.
- **No endless animations** except the prompt cursor and loading pulses; the aurora is static.
- **App tiles open their pop-up card only after the pointer rests 120 ms**, or on keyboard focus,
  so sweeping across the grid mounts nothing.
- **Heavy work waits until after page entry:** the globe's WebGL setup (~150 ms) waits for the
  entry animation and an idle moment.
- **Reduced motion:** `prefers-reduced-motion` stops all CSS animation and transitions. Motion
  also honours the setting through `MotionConfig reducedMotion="user"`, and numbers jump instead
  of rolling.
- **Testing:** browser and frame-timing tests run headless on the Mac mini (`ssh macmini`), not on
  the laptop. Compare old and new builds on the same machine.

## 代码 page

Read only; every button links out to Forgejo or Argo CD. `backend/repos.py` reads, per repository in
`REPOS`, the default branch's commits (60 days), its Forgejo Actions tasks and open PRs with the token
of the restricted bot `dashboard-reader` (`FORGEJO_TOKEN`, Secret `forgejo-reader`; scopes
read:repository, read:issue, read:user; read collaborator on the five repos), and Argo CD's apps with
the existing read-only `ops-panel` token. Rules (tested in `test_repos.py`):

- A push of several commits runs once, for the newest; older commits in it ride with that run.
- Job names map to stages: `image*` 镜像, `scan*` 扫描, `deploy*` 部署, anything else 检查.
- 运行: the newest `Deploy sha-<commit>` at or below Argo CD's synced revision shows which commit runs;
  that commit and every older one are live. Time from Argo CD's history (`deployedAt`).
- A run that failed or was cancelled but whose code later went out with a newer commit counts as
  "recovered" (not red in the funnel; still counted in the repository's failed runs).
- Commits shipped by the old GitHub pipeline (a Deploy commit older than the first Forgejo run) have
  "unknown" middle stages and are left out of every average.
- A stage waiting or running past `STUCK` (10–20 min) is 卡住.
- 谁在改: live Claude/Codex sessions by folder (`WORK[...].projects`) or title keywords, and agent
  tasks whose issue/PR link points at the repo. Sessions in Orca workspaces all run under `mch-brain`,
  so for that folder only title keywords count.
- The summary sentence and the home card (`codesum`) are rules, not a model.

## Pages and URLs

Each tab links to a URL that can be bookmarked or opened in a new browser tab. A page URL with
no tab or an unknown tab resolves to its first tab in the current history entry.

| Page | Tabs in order |
|---|---|
| 资源 `/resources` | 总览 `overview` · 主机明细 `hosts` |
| 信用卡 `/cards` | 总览 `overview` · 卡片权益 `benefits` · 消费提醒 `alerts` |
| 消费建议 `/spend` | 建议 `advice` · 预算 `budget` · 按月 `monthly` |
| 股票 `/stocks` | 总览 `overview` · 持仓 `holdings` · 账户 `accounts` |
| 基础设施 `/infra` | Proxmox `proxmox` · Kubernetes `kubernetes` · 存储 `storage` · 健康 `health` · 巡检 `doctor`（管理员；homelab doctor 的事件与审批，`GET /api/doctor`，批准/拒绝需管理员模式） |
| AI · Agents `/ai` | 指挥 `command` · 进行中 `running` · 用量 `usage` · 开发 `dev` · 上下文 `context` (admins group) |
| 代码 `/code` | 贡献 `contributions` · 流水线 `pipeline` |

文件 (`/files`) and AI 漫剧 (`/manju`) retain their own app layouts. AI 漫剧 is available to the
admins group by direct link and search. The financial pages still require admin mode.

Legacy `/agents` opens `/ai/command`, and old anchors such as `/ai#usage` become `/ai/usage`.
A broker return such as `/stocks?login=robinhood&finish=…` goes to `/stocks/accounts`
with its query intact so the accounts tab can finish the login and show the result.

首页 (`/`) has no tabs and keeps its single-page layout.

## Keyboard

The number keys open visible navigation pages, `[` and `]` step through them, and `/` or `⌘K` opens search.
Use Tab to reach the current page tab and Left or Right to select an adjacent tab. Tab also reaches every
app tile (its pop-up card opens on focus) and the label chip of every expandable card (Enter opens
the detail sheet, Esc closes it). The status line along the bottom (desktop) shows the windows, the stream state, the
time since the last event, the clock and the user.

## Develop

```bash
cd backend && DEV_NO_AUTH=1 PORT=18931 python3 app.py     # API on :18931, no auth
cd web && pnpm install && pnpm dev                       # Vite on :5173, proxies /api
uv run --no-project --python 3.13 --with-requirements backend/requirements.txt python -m unittest discover -s backend -p "test_*.py"   # backend tests
cd web && pnpm test                                      # web unit tests (node --test, e.g. the 上下文 list layout)
```

Home page browser checks (`web/tests/home-qa.cjs`, on the Mac mini): build `web/` first. They start
`web/tests/home-fixture.py` (the real SSE handler with fixed topic data, `DEV_NO_AUTH=1`) behind a local
proxy that can answer 502. Playwright is not a dependency of `web/`; point `PLAYWRIGHT_PATH` at an
installed copy and `HOME_QA_FIXTURES` at a folder of `topic-me.json` and `topic-appinfo.json` snapshots:

```bash
HOME_QA_BROWSER=chrome PLAYWRIGHT_PATH=…/node_modules/playwright HOME_QA_FIXTURES=… \
  node web/tests/home-qa.cjs H1,M1,M2,M3,M4,M5   # stream recovery, hover cards, media errors, globe touch, clock a11y, tile names
```

`layout` (with `HOME_QA_SHOTS=<dir> HOME_QA_TAG=<name>`) saves 1440×900 and 390×844 screenshots and
prints every card's position, for comparing two builds.

The 信用卡 and 股票 pages with made-up data: run `python3 scripts/mock-quant.py` (Financial Brain stand-in on
:18940; `SPEND_ALERTS=empty` or `off` for the empty and not-enabled 消费提醒 states) and start the
backend with `QUANT_API=http://127.0.0.1:18940`. It also serves a made-up 消费建议 report
(`SPEND_ADVICE=none` for the page before the first report). For 股票, `STOCK_QUOTES=closed`, `unavailable` or `down` shows the page
after hours, without quotes, and with Financial Brain's quotes unreachable; `STOCK_SYNC=late` shows a broker sync
that has stopped. The same mock stands in for broker-sync's login port: also start the backend with
`BROKER_SYNC_URL=http://127.0.0.1:18940`; `BROKER_LOGIN=broken` shows a disabled Fidelity connection and
`paste` the Robinhood paste box. Its login links point at `login.mock.invalid`, which a browser test answers.

**消费建议** (`/spend`, admin mode): the monthly spending advice that homelab-agents has Claude write from
up to three years of card spending (mch-brain `docs/spend-advice.md`): the headline numbers, every cut with
its monthly saving (tap for the reason and the step), target budgets per category, observations and
questions, spending per month and how far each card's data reaches back. `GET /api/cards/spend-advice`
passes Financial Brain's `GET /api/v1/card-benefits/spend-advice` through (404 there = not deployed).

## CI/CD

Enable the local gate once per clone: `git config core.hooksPath .githooks`. Pushing to `main` then
runs `scripts/ci.sh` (tests, typecheck, build, Docker image) and `scripts/review.sh` (Claude reviews
the change with your local login) and stops the push if either fails.

The review runs only there, with your own Claude login; no Claude token is stored anywhere else.
The primary repository is `https://git.dev.example.com/yimin12/homelab-dashboard` (Forgejo in the
homelab); GitHub is a push mirror of all branches with Actions off. Never push or merge on GitHub:
branches that exist only there are deleted on the next mirror sync.
Forgejo Actions (`.forgejo/workflows/ci.yml`) then runs: test →
image `git.dev.example.com/yimin12/homelab-dashboard:sha-<commit>` → Trivy scan (fixable HIGH/CRITICAL
block) → deploy, which sets `newName`/`newTag` in `deploy/kustomization.yaml` and commits. Forgejo's
push webhook makes Argo CD (app `dashboard`, homelab repo `82-argocd-apps-values.yaml`) sync `deploy/`
right away. Only commits that pass every job reach the cluster. Roll back by reverting the
`Deploy sha-…` commit (it only touches `deploy/`, so no pipeline runs; Argo CD syncs in seconds).

## Add an app

Add an entry to `backend/apps.json` (`group` must be one of `groups[].id`; `ping` is any URL that
answers when the app is up, or `null`) and put its icon in `web/public/icons/`.
