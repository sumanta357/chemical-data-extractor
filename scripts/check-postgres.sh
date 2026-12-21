#!/bin/sh
# Only runs against a disposable Postgres instance with no external network.
set -eu
image=${1:?pass the locally built chemistry image}
db=$(docker run --rm -d --network none -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16-alpine)
trap 'docker stop "$db" >/dev/null' EXIT
until docker exec "$db" pg_isready -h 127.0.0.1 >/dev/null;do sleep 1;done
docker run --rm -i --network container:$db -e PYTHONDONTWRITEBYTECODE=1 -w /app/python-api "$image" python - <<'PGCHECK'
import os
os.environ.update(BILLING_DRIVER='auto', DATABASE_URL='postgresql://postgres@127.0.0.1/postgres')
import billing_store as b, db
assert db.USE_POSTGRES
b.init_db()
assert b.ensure_schema()
u=b.create_supabase_user('fixture','owner@example.test',email_verified=True)['id']
b.set_search_owner('abcde123',u)
assert b.get_search_owner('abcde123')==u
from concurrent.futures import ThreadPoolExecutor
with ThreadPoolExecutor(max_workers=3) as pool:
 list(pool.map(lambda _:b.finalize_search('abcde123',True),range(3)))
assert b.get_user_by_id(u)["searches_used"]==1
b.set_search_owner("abcde124",u)
b.finalize_search("abcde124",False)
assert b.count_inflight_searches(u)==0
assert len(b.recent_usage(u))==1
b.create_order('fixture',u,'single',4900,'test')
assert b.get_order('fixture')['amount_paise']==4900
import billing
payment=dict(order_id='fixture',id='pay_first',amount=4900,status='captured',currency='INR')
with ThreadPoolExecutor(max_workers=3) as pool:
 assert all(r['plan']=='free' for r in pool.map(billing.activate_for_payment,[payment]*3))
def quota():
 return billing.entitlement_for(b.get_user_by_id(u))
assert quota()['paid_searches_remaining']==1 and quota()['free_searches_remaining']==2
b.increment_counters(u,searches=2)
def reserve(sid):
 try:
  b.set_search_owner(sid,u)
  return sid
 except b.SearchQuotaReached:
  return None
with ThreadPoolExecutor(max_workers=3) as pool:
 winners=list(filter(None,pool.map(reserve,('cc000001','cc000002','cc000003'))))
assert len(winners)==1 and quota()['searches_remaining']==0
b.finalize_search(winners[0],False)
b.db.execute("UPDATE users SET period_end=? WHERE id=?",("2000-01-01T00:00:00+00:00",u))
assert quota()['searches_remaining']==4 and quota()['paid_searches_remaining']==1
b.create_order('second',u,'starter',399900,'fixture2')
billing.activate_for_payment(dict(payment,id='pay_second',order_id='second',amount=399900))
b.increment_counters(u,searches=1,analyst=3)
ent=billing.entitlement_for(b.get_user_by_id(u))
assert ent['plan']=='starter' and ent['analyst_remaining']==252
refund=dict(id='rf_1',payment_id='pay_second',amount=9900,currency='INR')
b.record_refund(refund)
b.record_refund(refund)
assert b.get_payment('pay_second')['status']=='captured'
b.record_refund(dict(refund,id='rf_2',amount=390000))
assert b.get_payment('pay_second')['status']=='refunded'
assert b.get_user_by_id(u)['plan']=='free' and quota()['paid_searches_remaining']==1
print('PASS PostgreSQL concurrent completion, release, partial + full refunds, auto, signup, owner, usage, replay, paid credit, renewal, concurrency and credit carry')
PGCHECK
docker exec "$db" createdb -U postgres copied
docker exec "$db" pg_dump -U postgres -Fc postgres | docker exec -i "$db" pg_restore -U postgres -d copied --exit-on-error
test "$(docker exec "$db" psql -U postgres -d copied -Atc 'select count(*),sum(amount_paise) from payments')" = '2|404800'
test "$(docker exec "$db" psql -U postgres -d copied -Atc 'select count(*) from refund_events')" = 2
echo "PASS disposable PostgreSQL dump and restore"
