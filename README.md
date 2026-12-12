# Homelab Dashboard

Homelab Dashboard brings service health, infrastructure telemetry, AI agent activity, and deployment status into one self-hosted web console.

![Home dashboard showing a service directory, health indicators, weather, and a globe with demo waypoints](docs/images/home.png)

*The screenshots use synthetic data served by a local mock API. The interface retains the project's Chinese and English labels.*

## What it does

- **Service portal.** Browse grouped services and see health checks and integration metrics alongside their launch links.
- **Infrastructure and resources.** Inspect Proxmox guests, Kubernetes workloads, storage health, and machine utilization. The resource view combines modeled host power with measured GPU power.
- **AI operations.** See Claude and Codex session activity, agent tasks, subscription quota snapshots, and token usage with estimated cost by machine, model, and project.
- **Delivery tracking.** Follow commits through checks, image builds, scans, and deployment, then see which revision Argo CD has synced.
- **File access.** Search and preview files across configured local and remote storage, with access restrictions and audit logs for file operations.

| Resource overview | AI usage |
| --- | --- |
| ![Resource dashboard with host utilization and synthetic 30-day power history](docs/images/resources.png) | ![AI dashboard with synthetic daily token cost estimates, quota usage, and project breakdowns](docs/images/ai-usage.png) |

## Architecture

![Architecture showing the Authentik proxy, dashboard topic scheduler, upstream services, and FileHub storage](docs/images/architecture.svg)

```mermaid
flowchart LR
    Browser["React client"] <-->|"Static assets, JSON and SSE"| SSO["Authentik proxy"]
    SSO <-->|"Identity headers and API traffic"| API["Python dashboard API"]
    API --> Topics["Topic scheduler and snapshot cache"]
    Topics --> Sources["Prometheus, Proxmox, app APIs and CI/CD"]
    API --> FileHub["FileHub service"]
    FileHub --> Storage["Local mounts and rclone remotes"]
    FileHub --> SQLite["SQLite file index"]
```

The [dashboard API](backend/app.py) serves the Vite build and exposes JSON endpoints and a server-sent events (SSE) stream. The client subscribes to the topics needed by the active view. The [deployment manifests](deploy/) define separate dashboard and FileHub services, while [the container build](Dockerfile) packages the frontend, Python backend, and rclone.

## Engineering highlights

- **Demand-driven polling.** The topic scheduler polls subscribed topics on their own intervals and sends snapshots when their JSON changes. This keeps off-screen integrations from being polled by the stream. [Scheduler and SSE handler](backend/app.py)
- **Recovery at the card and connection levels.** Build-scoped browser snapshots let cards render while the stream reconnects. The client backs off after terminal connection failures, identifies cached data in the status line, and wraps widgets in error boundaries so a failed render stays local. [Stream store](web/src/lib/stream.ts) · [Error boundary](web/src/components/Boundary.tsx)
- **Derived deployment state.** The pipeline view joins commits and CI jobs with Argo CD sync history. It distinguishes a failed run later superseded by a successful deployment from a failure that still blocks delivery. [Pipeline mapping](backend/repos.py)
- **Cost estimates with explicit gaps.** AI usage uses API list-price equivalents and flags unpriced models. Host power combines a per-machine idle/load model with available GPU measurements. The figures help identify where to investigate usage, while actual subscription charges and whole-lab draw require billing records and a wall meter. [AI aggregation](backend/sources.py) · [Usage UI](web/src/widgets/ai/usage.tsx) · [Power model](backend/power.py)
- **Permission checks and concurrent file edits.** The dashboard applies server-side group and admin gates. FileHub records file operations and checks an expected file version on supported writes so an edit based on stale content can be refused. [Dashboard authorization](backend/app.py) · [File service](backend/filehub.py) · [Version-check tests](backend/test_filehub_ifmatch.py)
- **Image scan before deployment.** The CI workflow gates its manifest update on tests, an image build, and a Trivy scan configured to fail on fixable high and critical findings. [CI workflow](.forgejo/workflows/ci.yml)

## Tech stack

React 19, TypeScript, Vite, Tailwind CSS, and Motion in the browser. Python 3.13 in the container, using the standard-library HTTP server and py_webauthn for passkeys. FileHub uses SQLite and rclone. Deployment configuration uses Kubernetes, Kustomize, Authentik, and Argo CD.

## Getting started

The [Dockerfile](Dockerfile) uses Node.js 24 and Python 3.13. Install pnpm 10 as pinned in [web/package.json](web/package.json), then build from a checkout.

```sh
(cd web && pnpm install --frozen-lockfile && pnpm build)
```

For a browser preview without live integrations, serve the build from the repository root and open the printed loopback address. The frontend shell renders, while widgets that need API data show empty or disconnected states.

```sh
python3 -m http.server 5173 --bind 127.0.0.1 --directory web/dist
```

For a backend development session, install [the Python requirements](backend/requirements.txt) into a checkout-local virtual environment. [Vite's development proxy](web/vite.config.ts) forwards API requests to port 18931. The backend's `DEV_NO_AUTH=1` switch is for isolated development. Inspect and replace environment-specific integration targets before exercising the real backend. The checked-in [home browser harness](web/tests/home-qa.cjs) also supports local SSE fixtures when supplied with Playwright and synthetic `topic-me.json` and `topic-appinfo.json` snapshots.

The full dashboard expects an Authentik proxy and network isolation, plus reachable collectors and app APIs for the panels you enable. File operations additionally need a configured FileHub service, storage mounts or rclone remotes, and its state volume. The included manifests reference infrastructure and secrets provisioned separately.

## Tests

From the repository root, with Python dependencies installed in the active virtual environment:

```sh
python -m unittest discover -s backend -p 'test_*.py'
(cd web && pnpm test)
```

Local run results were **381 backend tests reported, including 53 skipped**, and **10 web unit tests passed**. The commands use Python unittest discovery and Node's test runner, respectively. The Vite production build also completed. [Shared CI script](scripts/ci.sh)

## Status and limitations

This is a dashboard for a specific homelab. The service catalog, machine inventory, and integration defaults need adapting for another environment. Full deployments also depend on cluster resources and secrets outside this checkout. The AI cost and power panels show estimates, and the current browser UI uses both Chinese and English.
