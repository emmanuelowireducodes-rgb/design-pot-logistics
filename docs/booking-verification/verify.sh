#!/usr/bin/env bash
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(realpath "${1:-$here/../recruiter-project-audit/design-pot-logistics}")"
python="${PYTHON_BIN:-$repo/.venv/bin/python}"
[[ -x "$python" && -f "$repo/manage.py" ]] || {
  echo 'Pass a Design Pot Logistics checkout with .venv, or set PYTHON_BIN.' >&2
  exit 1
}
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT

# Strip inherited configuration to avoid workstation/production credentials.
# The settings override the default DB with a disposable SQLite-only target.
sandbox=(env -i "PATH=$PATH" "PYTHONPATH=$here:$repo" "DPOT_ENV=development"
  "DPOT_POSTGRES=0" "DPOT_DEMO=0" "PYTHON_DOTENV_DISABLED=1" "PYTHONDONTWRITEBYTECODE=1" "DPOT_PORTFOLIO_TMP=$tmp"
  "DJANGO_SETTINGS_MODULE=portfolio_local_settings")
cd "$repo"
"${sandbox[@]}" "$python" manage.py collectstatic --noinput --verbosity 0
"${sandbox[@]}" "$python" manage.py test test_supplier_handoff --verbosity 2 --noinput
"${sandbox[@]}" "$python" manage.py test \
  operations.test_phase2.Phase2Tests.test_complete_workflow_through_http_database_state \
  operations.test_phase2.Phase2Tests.test_duplicate_booking_creates_one_delivery \
  operations.test_phase2.Phase2Tests.test_exception_requires_note_and_resumes_without_completion \
  --verbosity 2 --noinput
