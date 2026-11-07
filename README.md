# homelab-dashboard

Self-built dashboard for the homelab, replacing Homarr. React 19 + Motion + Tailwind on the front, a
Python standard-library API on the back, one image. Deployment, DNS and SSO live in the homelab
repo (`k3s/platform/84-dashboard.yaml`, develop.md section 23).

## Layout

| Path | What |
| --- | --- |
| `backend/app.py` | HTTP: static files, `/api/topic/<name>`, `/api/stream` (server-sent events), auth via Authentik headers, app health checks |
| `backend/sources.py` | Data loaders (weather, cluster, CI/CD, AI usage, …), carried over from the old ops panel |
| `backend/integrations.py` | Key information from inside each app (topic `appinfo`): Proxmox, TrueNAS, PBS, AdGuard, Jellyfin, Immich, Sonarr/Radarr, Paperless, FreshRSS, … Credentials come from env (Secret `dashboard/integrations`) |
| `backend/infra.py` | Infra page topics `pve`, `nas`, `storage`, `health` (TrueNAS heatmaps, free space everywhere, PVCs, Scrutiny, Kuma) |
| `backend/apps.json` | App catalogue: groups, links, health URLs, icons |
| `web/src/lib` | Event-stream store, spring presets, router, types |
| `web/src/components` | Shell (sidebar, tabs, aurora), Card (expandable), Num/Digits, Segmented, ⌘K palette |
| `web/src/pages` | 首页 (`Home`), 基础设施 (`Infra`), AI · 开发 (`Ai`) |
| `web/src/widgets` | Portal tiles with hover cards, weather/globe, media row, infra and AI cards |

## How data flows

The browser opens one `EventSource` on `/api/stream?topics=…` for the topics on screen. The backend
loads a topic only while someone subscribes, on the topic's interval (`TOPICS` in `app.py`), and
pushes it only when its JSON changed. Components read topics with `useTopic()`; numbers roll and
charts tween to new values instead of re-rendering from scratch.

## Motion rules

- One set of springs (`web/src/lib/motion.ts`); nothing uses linear tweens except chart drawing.
- Only `transform` and `opacity` animate. No `backdrop-filter` on scrolling cards (the background is
  already soft); blur only on fixed chrome (sidebar, tab bar, overlays).
- `MotionConfig reducedMotion="user"` honours the OS setting.

## Develop

```bash
cd backend && DEV_NO_AUTH=1 PORT=18931 python3 app.py     # API on :18931, no auth
cd web && pnpm install && pnpm dev                       # Vite on :5173, proxies /api
python3 -m unittest discover -s backend -p "test_*.py"   # backend tests
```

## CI/CD

Enable the local gate once per clone: `git config core.hooksPath .githooks`. Pushing to `main` then
runs `scripts/ci.sh` (tests, typecheck, build, Docker image) and `scripts/review.sh` (Claude reviews
the change with your local login) and stops the push if either fails.

The review runs only there, with your own Claude login; no Claude token is stored on GitHub.
GitHub Actions then runs: test →
image `ghcr.io/yimin12/homelab-dashboard:sha-<commit>` (private) → Trivy scan (fixable HIGH/CRITICAL
block) → deploy, which sets `newTag` in `deploy/kustomization.yaml` and commits. Argo CD (app
`dashboard`, homelab repo `82-argocd-apps-values.yaml`) syncs `deploy/` within a minute or so.
Only commits that pass every job reach the cluster. Roll back by reverting the `Deploy sha-…` commit.

## Add an app

Add an entry to `backend/apps.json` (`group` must be one of `groups[].id`; `ping` is any URL that
answers when the app is up, or `null`) and put its icon in `web/public/icons/`.
