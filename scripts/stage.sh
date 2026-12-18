#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
test -f .env
for k in SUPABASE_URL SUPABASE_ANON_KEY EXPORT_SIGNING_SECRET; do
  grep -Eq "^$k=.+$" .env || { echo "Missing $k"; exit 1; }
done
docker compose -p chemstage config --quiet
docker compose -p chemstage build chem
docker compose -p chemstage up --no-build --wait --wait-timeout 120
docker compose -p chemstage exec -T chem python -c 'import urllib.request,json; assert json.load(urllib.request.urlopen("http://127.0.0.1:10000/api/health"))["accounts_loaded"]; assert b"<html" in urllib.request.urlopen("http://127.0.0.1:10000/").read()'
