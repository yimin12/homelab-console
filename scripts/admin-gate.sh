#!/usr/bin/env bash
# Admin mode's password step for the financial pages (信用卡, Financial Brain), on or off.
#   scripts/admin-gate.sh status | on | off
# off: admins (Authentik group homelab-admins) see the financial pages without the password; other
# users still never do. Stored in ConfigMap dashboard/admin-gate (outside git, so Argo CD leaves it
# alone) and applied by restarting the dashboard. In code: ADMIN_GATE in backend/app.py.
set -euo pipefail
KC=(kubectl --context "${KUBE_CONTEXT:-example}" -n dashboard)
case "${1:-status}" in
  status)
    v=$("${KC[@]}" get configmap admin-gate -o jsonpath='{.data.ADMIN_GATE}' 2>/dev/null || true)
    echo "admin gate: ${v:-on (no ConfigMap)}" ;;
  on|off)
    "${KC[@]}" create configmap admin-gate --from-literal=ADMIN_GATE="$1" --dry-run=client -o yaml | "${KC[@]}" apply -f - >/dev/null
    "${KC[@]}" rollout restart deploy/dashboard >/dev/null
    "${KC[@]}" rollout status deploy/dashboard --timeout=180s
    echo "admin gate: $1" ;;
  *) echo "usage: $0 status|on|off" >&2; exit 2 ;;
esac
