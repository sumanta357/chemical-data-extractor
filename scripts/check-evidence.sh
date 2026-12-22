#!/bin/sh
# Only use an isolated volume and a loopback port. No production data or keys.
set -eu
image=${1:?pass image}
container=chem-release-test-$$
volume=$(docker volume create)
base=http://127.0.0.1:11078
cleanup(){
  docker rm -f "$container" >/dev/null 2>&1 || true
  docker volume rm "$volume" >/dev/null
}
trap cleanup EXIT
start(){
 docker run --name "$container" --cpus 1 --memory 1200m -d -p 127.0.0.1:11078:10000 \
   -e EXPORTS_DIR=/test/exports -e SEARCH_DB=/test/search.db -e BILLING_DB=/test/billing.db \
   -v "$volume:/test" "$image"
 for i in $(seq 1 60); do
   if curl -fsS "$base/api/health" >/dev/null 2>&1; then return; fi
   sleep 1
 done
 docker logs "$container"
 exit 1
}
start
python3 scripts/check-public.py "$base"
curl -fsS "$base/" | grep -qi 'Tubulin'
curl -fsS "$base/pricing/" | grep -qi 'Plans and pricing'
curl -fsS "$base/api/billing/plans" | python3 -c 'import sys,json; plans=json.load(sys.stdin)["plans"]; assert {p["id"] for p in plans}=={"free","single","starter","academic","pro","team"}; assert next(p["price_inr"] for p in plans if p["id"]=="single")==49'
echo "PASS default pricing, pilot disabled"
python3 - "$base" <<'CHECK'
import sys
from urllib.request import urlopen

base = sys.argv[1]
page = urlopen(base + "/resources/", timeout=10).read().decode()
for guide in ("User-Tutorial", "Quick-Reference", "Export-Formats-Reference"):
    path = "/downloads/Chemical-Data-Extractor-" + guide + ".pdf"
    assert path in page, path
    pdf = urlopen(base + path, timeout=10).read()
    assert pdf.startswith(b"%PDF-") and pdf.rstrip().endswith(b"%%EOF"), path
for path in ("/walkthrough/research.mp4",
             "/walkthrough/research.webm", "/walkthrough/research.vtt",
             "/walkthrough/transcript.txt", "/walkthrough/poster.jpg"):
    assert path in page, path
print("PASS Resources links and three PDF downloads")
CHECK
curl -fsS "$base/walkthrough/research.vtt" | grep -q '^WEBVTT'
curl -fsS "$base/walkthrough/research.mp4" | python3 -c 'import sys; assert sys.stdin.buffer.read()[4:8] == b"ftyp"'
test "$(curl -s -o /dev/null -w '%{http_code}' "$base/api/example/tubulin/excel")" = 404
code=$(curl -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -d '{"query":"aspirin","query_type":"auto","hops":1}' "$base/api/search")
test "$code" = 401
docker exec -i "$container" python - <<'PY'
import sqlite3,pathlib,shutil,urllib.request
d=pathlib.Path('/test/exports/abcde123')
d.mkdir()
from openpyxl import Workbook
Workbook().save(d/'enriched_data.xlsx')
with sqlite3.connect('/test/search.db') as db:
 db.execute("INSERT INTO searches(search_id,query,status,created_at,export_dir) VALUES('abcde123','tubulin','completed',datetime('now'),?)",(str(d),))
with sqlite3.connect('/test/search.db') as db,sqlite3.connect('/test/backup.db') as copy:
 db.backup(copy)
shutil.copytree(d,'/test/saved')
PY
docker stop "$container"
docker rm "$container"
docker run --rm -v "$volume:/test" "$image" python -c "import shutil;shutil.copyfile('/test/backup.db','/test/search.db');shutil.copytree('/test/saved','/test/exports/abcde123',dirs_exist_ok=True)"
start
curl -fsS "$base/api/search/abcde123" | python3 -c 'import json,sys; r=json.load(sys.stdin); assert r["status"]=="completed" and r["query"]=="tubulin" and r["export_files"]'
curl -fsS "$base/api/exports/enriched_data.xlsx?search_id=abcde123" | python3 -c 'import sys,zipfile,io; assert zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())).testzip() is None'
docker stats --no-stream "$container"
echo "PASS health, resources, guest denial, copied SQLite run and workbook after replacement"
