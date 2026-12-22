#!/usr/bin/env bash
cd "$(dirname "$0")"
URL="http://localhost:8000/mtf_dashboard.html"
echo "Serving this folder at http://localhost:8000  (Ctrl+C to stop)"
( sleep 1.5; (xdg-open "$URL" || open "$URL") >/dev/null 2>&1 ) &
python3 -m http.server 8000
