#!/bin/sh
set -eu
image=${1:?Image tag required}
cid=$(docker run -d --network none -e REQUIRE_AUTH=1 -e PRIVATE_RUNS=1 "$image")
trap 'docker rm -f "$cid" >/dev/null' EXIT
for i in $(seq 1 40); do
 if docker exec "$cid" python -c 'import urllib.request as u,json; assert json.load(u.urlopen("http://127.0.0.1:10000/api/health"))["accounts_loaded"]' 2>/dev/null; then
   docker exec "$cid" python -c 'import os,urllib.request as u; assert os.getuid()!=0; assert b"<html" in u.urlopen("http://127.0.0.1:10000/").read(); assert b"receipt" in u.urlopen("http://127.0.0.1:10000/openapi.json").read()'
   exit 0
 fi
 sleep 2
done
docker logs --tail 30 "$cid"
exit 1
