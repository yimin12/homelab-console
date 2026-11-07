# homelab-dashboard

Self-built dashboard for the homelab, replacing Homarr. React 19 + Motion + Tailwind on the front, a
Python standard-library API on the back, one image. Deployment, DNS and SSO live in the homelab
repo (`k3s/platform/80-dashboard.yaml`, develop.md section 21).

## Layout

| Path | What |
| --- | --- |
| `backend/app.py` | HTTP: static files, `/api/topic/<name>`, `/api/stream` (server-sent events), auth via Authentik headers, app health checks |
| `backend/sources.py` | Data loaders (weather, cluster, CI/CD, AI usage, …), carried over from the old ops panel |
| `backend/apps.json` | App catalogue: groups, links, health URLs, icons |
| `web/src/lib` | Event-stream store, spring presets, router, types |
| `web/src/components` | Shell (sidebar, tabs, aurora), Card (expandable), Num/Digits, Segmented, ⌘K palette |
| `web/src/widgets`, `web/src/pages` | Cards and pages |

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

Pushes to `main` run the tests, then build `ghcr.io/yimin12/homelab-dashboard:sha-<commit>` (private).

## Add an app

Add an entry to `backend/apps.json` (`group` must be one of `groups[].id`; `ping` is any URL that
answers when the app is up, or `null`) and put its icon in `web/public/icons/`.
