#!/bin/sh
# Cold backup. Stop ingress and drain jobs first. SQLite /data layout only.
set -eu
umask 077
project=${1:?Compose project required}
target=${2:?New backup directory required}
mkdir -m 700 "$target"
cid=$(docker compose -p "$project" ps -aq chem)
test -n "$cid"
test "$(docker inspect -f '{{.State.Running}}' "$cid")" = false
docker cp "$cid:/data/." "$target/"
python3 - "$target" <<'PY'
import pathlib, sqlite3, sys
from contextlib import closing
root=pathlib.Path(sys.argv[1])
for name in ('searches.db','billing.db'):
    with closing(sqlite3.connect((root/name).resolve().as_uri()+'?mode=ro',uri=True)) as db:
        if db.execute('pragma integrity_check').fetchone()!=('ok',):
            raise SystemExit(name+' failed integrity check')
print("Both SQLite databases passed integrity checks")
PY
