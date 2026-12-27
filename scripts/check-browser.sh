#!/bin/sh
# Run the browser fixtures against a disposable image with no egress.
set -eu
image=${1:?pass an app image}
core=${2:?pass the absolute path to playwright-core 1.52.0}
out=${3:?pass an absolute directory for fixture outputs}
browser=${BROWSER_IMAGE:-mcr.microsoft.com/playwright:v1.52.0-noble}
mkdir -p "$out"
for suite in evidence pricing session workflow; do
  (
    if [ "$suite" != pricing ]; then
      set -- -e PYTHONPATH=/app/python-api:/app/api -v "$PWD/scripts/fixture-evidence.py:/qa.py:ro" "$image" python /qa.py
    else
      set -- -e PILOT_STOREFRONT=1 -e LAB_PILOT_SEARCHES=7 "$image"
    fi
    id=$(docker run --rm -d --cpus 1 --memory 1200m --network none -e BILLING_DRIVER=sqlite \
        -e BILLING_DB=/tmp/browser-billing.db -e SEARCH_DB=/tmp/browser-runs.db "$@")
    trap 'docker stop "$id" >/dev/null 2>&1 || true' EXIT
    ready=no
    for i in $(seq 1 45); do
      docker inspect "$id" >/dev/null
      if docker exec "$id" python -c 'import urllib.request;urllib.request.urlopen("http://127.0.0.1:10000/api/health")' 2>/dev/null; then ready=yes; break; fi
      sleep 1
    done
    test "$ready" = yes
    set --
    if [ -n "${BROWSER_DIR:-}" ]; then
      set -- -v "$BROWSER_DIR:/qa/browser:ro" -e BROWSER_PATH=/qa/browser/chrome-linux/headless_shell
    fi
    docker run --rm --network "container:$id" --entrypoint node -v "$core:/qa/core:ro" \
      -v "$PWD/scripts/$suite-browser.cjs:/qa/check.cjs:ro" -v "$out:/out" "$@" "$browser" /qa/check.cjs
  )
done
