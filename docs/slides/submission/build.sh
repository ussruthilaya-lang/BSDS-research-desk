#!/usr/bin/env bash
# Builds Research-Desk-Presentation.pdf from slides.html with headless Chrome (or Edge).
#   bash docs/slides/submission/build.sh
set -euo pipefail
cd "$(dirname "$0")"
for b in "/c/Program Files/Google/Chrome/Application/chrome.exe" \
         "/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe" \
         "$(command -v google-chrome || true)" "$(command -v chromium || true)"; do
  [ -n "$b" ] && [ -x "$b" ] && BROWSER="$b" && break
done
: "${BROWSER:?no Chrome, Edge or Chromium found}"
HERE="$(pwd -W 2>/dev/null || pwd)"
"$BROWSER" --headless --disable-gpu --no-pdf-header-footer \
  --print-to-pdf="$HERE/Research-Desk-Presentation.pdf" "file:///$HERE/slides.html"
echo "wrote $HERE/Research-Desk-Presentation.pdf"
