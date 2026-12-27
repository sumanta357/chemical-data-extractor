"""Disposable offline browser fixture. Run only inside an isolated, network-none container."""
from pathlib import Path
import os
import time

if __name__ == "__main__":
    if (os.getenv("BILLING_DRIVER")!="sqlite" or os.getenv("BILLING_DB")!="/tmp/browser-billing.db"
            or os.getenv("SEARCH_DB")!="/tmp/browser-runs.db" or os.getenv("DATABASE_URL")
            or any(x.name!="lo" for x in Path("/sys/class/net").iterdir())):
        raise SystemExit("Use a fresh network-none test container")
    import app, billing_store, uvicorn
    billing_store.init_db()
    user=billing_store.create_supabase_user("fixture","fixture@example.invalid",email_verified=True)
    billing_store.create_order("order_fixture",user["id"],"single",4900,"fixture")
    app._billing.activate_for_payment(dict(id="pay_fixture",order_id="order_fixture",amount=4900,
                                          status="captured",currency="INR"))
    other=billing_store.create_supabase_user("other","other@example.invalid",email_verified=True)
    def test_session(request):
        session=request.cookies.get("fixture-session","owner")
        if session=="guest":
            return None
        return billing_store.get_user_by_id((other if session=="other" else user)["id"])
    require=app._billing.auth.current_user_required
    app._billing.auth.current_user_optional=test_session
    app._billing.auth.current_user_required=lambda request:test_session(request) or require(request)
    # Optional read-only replay of a public engine run in this disposable container.
    if Path("/public-run/enriched_data.xlsx").is_file():
        import shutil
        sid="abcdef04"
        folder=app.EXPORTS_DIR/sid
        shutil.copytree("/public-run",folder)
        app.searches[sid]=dict(search_id=sid,query="CHEMBL2095182",query_type="protein",
            created_at="2026-01-01T00:00:00Z",progress=100,status="completed",hops=4,elapsed_seconds=None,
            owner_user_id=user["id"],export_dir=str(folder),log=[],
            export_files=app._list_export_files(str(folder),sid))
    for sid,kind in [("abcdef01","ligand"),("abcdef02","protein")]:
        folder=app.EXPORTS_DIR/sid
        folder.mkdir()
        (folder/"nodes.csv").write_text("uid:ID,name,:LABEL,smiles,organism\nTARGET:T,Fixture,Target,,Human\n"+
            "COMPOUND:A,Alpha,Compound,CCO,\nCOMPOUND:B,Beta,Compound,CC.[Na+],\n")
        (folder/"edges.csv").write_text(":START_ID,:END_ID,:TYPE,assay_id,assay_type,assay_organism,assay_format,activity_type,activity_value,units,standard_relation,document,activity_id\n"+
            "".join(f"COMPOUND:{'A' if i<=65 else 'B'},TARGET:T,BINDS,A,B,Human,single protein,Ki,{i},nM,=,D{i},{i}\n"
                    for i in range(1,74)))
        app.searches[sid]=dict(search_id=sid,query="Fixture "+kind,query_type=kind,created_at="2026-01-01T00:00:00Z",
            progress=100,status="completed",hops=2,owner_user_id=user["id"],export_dir=str(folder),log=[],elapsed_seconds=1,
            export_files=app._list_export_files(str(folder),sid))
    # Synthetic graph for switching report references, independent of the measurement fixtures.
    sid="abcdef03"
    folder=app.EXPORTS_DIR/sid
    folder.mkdir()
    (folder/"nodes.csv").write_text(
        "uid:ID,name,:LABEL,smiles,organism\n"
        "COMPOUND:A,Example A,Compound,CCO,\nCOMPOUND:B,Example B,Compound,CCN,\n"
        "COMPOUND:C,Example C,Compound,CC,\nTARGET:1,DDX17,Target,,Human\n"
        "TARGET:2,Other target,Target,,\nGENE:3,DDX17,Gene,,Mouse\n")
    (folder/"edges.csv").write_text(
        ":START_ID,:END_ID,:TYPE\nCOMPOUND:A,TARGET:1,ASSOCIATED_WITH\n"
        "GENE:3,COMPOUND:A,RELATED_TO\nCOMPOUND:B,TARGET:2,MEASURED_ACTIVITY\n")
    app.searches[sid]=dict(search_id=sid,query="DDX17",query_type="protein",created_at="2026-01-02T00:00:00Z",
        progress=100,status="completed",hops=3,owner_user_id=user["id"],export_dir=str(folder),log=[],elapsed_seconds=1,
        export_files=app._list_export_files(str(folder),sid))
    # These are historical completed runs. Registering them as new work
    # would reserve this period's free searches and any unused paid credit.
    for sid,state in app.searches.items():
        billing_store.db.execute(
            "INSERT INTO search_owners (search_id,user_id,created_at,counted) VALUES (?,?,?,1)",
            (sid,user["id"],state["created_at"]))
    uvicorn.run(app.app,host="127.0.0.1",port=10000,log_level="error",access_log=False)
