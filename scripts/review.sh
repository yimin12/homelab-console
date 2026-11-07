#!/usr/bin/env bash
# Claude reviews the change between two commits and gives a verdict. Used by the pre-push hook
# with your local Claude login (it does not run on GitHub). Read-only tools.
# Exit 0 = approved, 1 = blocked or no verdict.  Usage: scripts/review.sh <base> [<head>]
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
head=${2:-HEAD}
base=${1:-}
if [ -z "$base" ] || [ "$base" = "0000000000000000000000000000000000000000" ] || ! git cat-file -e "$base^{commit}" 2>/dev/null; then
  base=$(git hash-object -t tree /dev/null)  # first push: review everything
fi
exclude=(':!web/pnpm-lock.yaml' ':!web/public/icons' ':!deploy/kustomization.yaml')
stat=$(git diff --stat "$base" "$head" -- . "${exclude[@]}")
if [ -z "$stat" ]; then echo "VERDICT: APPROVE (nothing to review)"; exit 0; fi
# head closes the pipe early on a big diff; that SIGPIPE must not abort the script (pipefail).
diff=$(git diff "$base" "$head" -- . "${exclude[@]}" | head -c 180000 || true)

prompt=$(cat <<'P'
You are the code reviewer for homelab-dashboard (React + Motion front end in web/, Python standard
library API in backend/, deployed behind Authentik). The diff to review is on stdin; read any file
in the repository for context. Review for:
- correctness bugs (wrong logic, crashes, broken data flow between backend topics and the UI)
- security: auth bypass (the API trusts X-Authentik-Username), secrets in code or logs, XSS,
  path traversal, SSRF, unsafe CSP changes
- things that break the build, the tests or deployment
- performance regressions in motion (animating layout properties, backdrop-filter on scrolling cards)
Style nits never block. Write a short review in Chinese: findings with file:line, most severe first.
The last line must be exactly one of:
VERDICT: APPROVE
VERDICT: BLOCK
Block only for real bugs, security problems or a broken build.
P
)
out=$(printf '%s\n\nFiles changed:\n%s\n\nDiff (may be truncated):\n%s\n' "$prompt" "$stat" "$diff" |
  claude -p "Review the change described on stdin." --allowedTools "Read,Grep,Glob" --output-format text)
printf '%s\n' "$out"
verdict=$(printf '%s\n' "$out" | grep -E '^VERDICT: (APPROVE|BLOCK)$' | tail -1 || true)
[ "$verdict" = "VERDICT: APPROVE" ]
