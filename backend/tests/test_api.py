import csv
import io

from app.models import AuditEvent, Issue, ReportRun, UploadBatch
from tests.factory import (AGING, CUR_BAGS, CUR_VALUE, PAYMENTS, PREV_BAGS, PREV_VALUE, SALES, build, load_scenario, upload)

Q = {"date_from": "2026-08-02", "date_to": "2026-08-31"}


def get(client, h, path, **params):
    r = client.get(path, headers=h, params={**Q, **params})
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------ auth & authorisation
def test_auth_required_and_login_flow(client, admin):
    assert client.get("/api/sales/summary").status_code == 401
    assert client.get("/api/sales/summary", headers={"Authorization": "Bearer junk"}).status_code == 401
    r = client.post("/api/auth/login", json={"email": "admin@example.com", "password": "wrong"})
    assert r.status_code == 401 and "password_hash" not in r.text
    assert client.get("/api/auth/me", headers=admin).json()["role"] == "Administrator"


def test_login_rate_limited(client):
    for _ in range(5):
        assert client.post("/api/auth/login", json={"email": "admin@example.com", "password": "nope"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "admin@example.com", "password": "AdminPass12345"}).status_code == 429


def test_role_permissions_enforced_server_side(client, admin, make_user):
    ro = make_user("ro@example.com", "Read-only Analyst")
    sm = make_user("sm@example.com", "Sales Manager")
    fin = make_user("fin@example.com", "Finance")
    content = build("sales", SALES)
    assert upload(client, ro, "sales", content).status_code == 403                 # analysts cannot upload
    assert upload(client, sm, "sales", content).status_code == 403
    assert client.get("/api/users", headers=fin).status_code == 403                # only admins manage users/settings/audit
    assert client.get("/api/audit", headers=fin).status_code == 403
    assert client.get("/api/settings", headers=sm).status_code == 403
    assert client.get("/api/export/sales.csv", headers=ro, params=Q).status_code == 403   # exports need ANALYSTS roles
    assert client.get("/api/sales/summary", headers=ro, params=Q).status_code == 200      # but read-only may view dashboards
    assert upload(client, fin, "sales", content).status_code == 202


def test_user_admin_validation(client, admin):
    bad = client.post("/api/users", headers=admin, json={"email": "x@example.com", "password": "short", "role": "Finance"})
    assert bad.status_code == 422
    bad = client.post("/api/users", headers=admin, json={"email": "x@example.com", "password": "LongEnough123", "role": "Wizard"})
    assert bad.status_code == 422
    ok = client.post("/api/users", headers=admin, json={"email": "x@example.com", "password": "LongEnough123", "role": "Finance"})
    assert ok.status_code == 201 and "password" not in ok.text


def test_salesperson_scoping_restricts_data(client, admin, make_user):
    load_scenario(client, admin)
    scoped = make_user("ben@example.com", "Sales Manager", scope="Benjamin")
    s = get(client, scoped, "/api/sales/summary", salesperson="Boxer")             # asking for someone else's data is overridden
    assert s["value"] == 26000 + 39000                                              # Benjamin only: Aug 5 + Aug 31
    custs = get(client, scoped, "/api/sales/breakdown", dimension="customer")["items"]
    assert [c["name"] for c in custs] == ["Alpha Hardware Kisii"]
    assert client.get("/api/issues", headers=scoped).status_code == 403            # data-quality workbench is not for scoped users
    assert client.get("/api/uploads", headers=scoped).status_code == 403
    bravo = next(c for c in get(client, admin, "/api/customers")["items"] if c["customer"].startswith("Bravo"))
    assert client.get(f"/api/customers/{bravo['customer_id']}", headers=scoped, params=Q).status_code == 404   # not in their portfolio


def test_errors_are_consistent_and_leak_nothing(client, admin):
    r = client.get("/api/sales/trend", headers=admin, params={"grain": "year"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error" and "request_id" in r.json()["error"]
    r = client.get("/api/uploads/999", headers=admin)
    assert r.status_code == 404 and "Traceback" not in r.text and r.headers["x-request-id"]


# ------------------------------------------------------------ upload -> dashboard, known totals
def test_end_to_end_upload_to_dashboards(client, admin, db):
    batch = load_scenario(client, admin)
    ex = get(client, admin, "/api/dashboard/executive")
    k = {x["key"]: x for x in ex["kpis"]}
    assert k["sales_value"]["value"] == CUR_VALUE and k["bags"]["value"] == CUR_BAGS
    assert k["sales_value"]["comparison"]["value"] == PREV_VALUE and k["sales_value"]["comparison"]["change_pct"] == 49.3
    assert k["bags"]["comparison"]["value"] == PREV_BAGS
    assert k["collected"]["value"] == 114500                                         # 30,000 + 74,500 + 10,000 in period
    assert k["outstanding"]["value"] == 207000 and k["overdue"]["value"] == 107000   # LATEST snapshot only, not 155,000 + 207,000
    assert k["expenses"]["value"] == 25000 and k["purchases"]["value"] == 70000      # white cement is a purchase, not an expense
    assert all(x["definition"] and x["period"] for x in ex["kpis"])                  # every KPI documents itself
    assert ex["last_refresh"]
    mix = {m["product"]: m for m in ex["mix"]}
    assert mix["Economy"]["bags"] == 250 and mix["Economy"]["avg_price"] == 660.0       # 165,000 / 250
    assert mix["Premium"]["bags"] == 40 and mix["Premium"]["avg_price"] == 912.5       # 36,500 / 40


def test_sales_dashboard_breakdowns_and_filters(client, admin):
    load_scenario(client, admin)
    by_sp = {i["name"]: i for i in get(client, admin, "/api/sales/breakdown", dimension="salesperson")["items"]}
    assert by_sp["Boxer"]["value"] == 74500 and by_sp["Benjamin"]["value"] == 65000 and by_sp["Greg"]["value"] == 27000 and by_sp["Office"]["value"] == 35000
    assert sum(i["value"] for i in by_sp.values()) == CUR_VALUE
    # filters apply consistently
    s = get(client, admin, "/api/sales/summary", region="Kisumu", product="Economy")
    assert s["value"] == 65000 and s["bags"] == 100
    assert get(client, admin, "/api/sales/summary", salesperson="Greg")["value"] == 27000
    trend = get(client, admin, "/api/sales/trend", grain="month")
    assert trend["series"][0]["value"] == CUR_VALUE
    lines = get(client, admin, "/api/sales/lines")
    assert lines["total"] == 6 and lines["items"][0]["date"] == "2026-08-31"          # drill-down to transactions
    cust = get(client, admin, "/api/sales/breakdown", dimension="customer")
    assert cust["top5_share_pct"] == 100.0


def test_collections_allocation_and_unallocated(client, admin):
    load_scenario(client, admin)
    c = get(client, admin, "/api/credit/collections")
    assert c["total"] == 114500 and c["allocated_to_invoice"] == 74500 and c["customer_level_only"] == 40000
    assert {u["customer"] for u in c["unallocated"]} == {"Alpha Hardware Kisii", "Charlie Supplies Nakuru"}
    assert c["prev_total"] == 20000


def test_receivables_snapshot_logic(client, admin):
    load_scenario(client, admin)
    r = get(client, admin, "/api/credit/receivables")
    assert r["snapshot_date"] == "2026-08-31" and r["total"] == 207000 and r["overdue"] == 107000
    assert r["movement"]["previous_total"] == 155000 and r["movement"]["total_change"] == 52000
    dist = {d["bucket"]: d["amount"] for d in r["distribution"]}
    assert dist["Not due"] == 100000 and dist["Over 90 days"] == 12000 and abs(sum(d["pct"] for d in r["distribution"]) - 100) < 0.2
    assert r["worklist"][0]["customer"] == "Alpha Hardware Kisii" and r["worklist"][0]["limit_utilisation_pct"] == 90.0
    earlier = get(client, admin, "/api/credit/receivables", as_of="2026-08-20")
    assert earlier["snapshot_date"] == "2026-08-17" and earlier["total"] == 155000    # point-in-time lookup


def test_credit_risk_rules_are_explainable(client, admin):
    load_scenario(client, admin)
    items = {i["customer"]: i for i in get(client, admin, "/api/credit/risk")["items"]}
    alpha = items["Alpha Hardware Kisii"]
    rules = {r["rule"] for r in alpha["reasons"]}
    assert alpha["tier"] == "Elevated" and {"large_overdue", "overdue_share", "overdue_growing", "buying_while_overdue", } <= rules
    assert items["Charlie Supplies Nakuru"]["tier"] == "High" and items["Charlie Supplies Nakuru"]["reasons"][0]["rule"] == "over_90"
    assert "Bravo Traders Kisumu" not in items                                        # nothing overdue, no flag


def test_expenses_are_partial_and_classified(client, admin):
    load_scenario(client, admin)
    e = get(client, admin, "/api/expenses/summary")
    assert e["expenses"] == 25000 and e["purchases"] == 70000 and e["unclassified"] == 0
    assert e["expense_to_sales_pct"] == 12.4 and e["expense_per_bag"] == 86.21 and e["label"] == "Partial cost view"
    assert "profit" in e["note"]
    assert {s["category"] for s in e["spikes"]} == {"Labour"}                         # 3,000 -> 13,000 vs previous period
    assert e["missing_reference"] == 1


def test_customer_intelligence_and_regions(client, admin):
    load_scenario(client, admin)
    c = get(client, admin, "/api/customers")
    by = {i["customer"]: i for i in c["items"]}
    assert by["Alpha Hardware Kisii"]["orders"] == 3 and by["Alpha Hardware Kisii"]["repeat"] and by["Delta Depot Nairobi"]["new_in_period"]
    assert by["Alpha Hardware Kisii"]["risk_tier"] == "Elevated" and by["Alpha Hardware Kisii"]["segment"] == "A"
    prof = get(client, admin, f"/api/customers/{by['Alpha Hardware Kisii']['customer_id']}")
    assert prof["terms"]["limit"] == 100000 and len(prof["aging_history"]) == 2 and len(prof["sales"]) == 3
    reg = get(client, admin, "/api/regions")
    items = {r["region"]: r for r in reg["items"]}
    assert items["Kisii"]["sales"] == 65000 and items["Kisii"]["overdue"] == 90000 and reg["data_confidence"] == 1.0
    assert "sales volume alone" in reg["note"]
    assert items["Nakuru"]["scorecard"]["score"] is not None and "cost" in items["Kisumu"]["scorecard"]["missing_inputs"]


# ------------------------------------------------------------ decision intelligence, reports, governance
def test_recommendations_are_explainable_and_trackable(client, admin):
    load_scenario(client, admin)
    recs = client.get("/api/recommendations", headers=admin).json()["items"]
    rules = {r["rule_key"] for r in recs}
    assert {"overdue_still_buying", "balance_over_90", "expense_category_spike"} <= rules
    r = next(x for x in recs if x["rule_key"] == "overdue_still_buying")
    for field in ("what_happened", "evidence", "why_it_matters", "action", "priority", "metric", "threshold", "confidence_note"):
        assert r[field] not in (None, "", {})
    assert r["entity_name"] == "Alpha Hardware Kisii" and r["impact_kes"] == 90000
    p = client.patch(f"/api/recommendations/{r['id']}", headers=admin, json={"status": "in_progress", "assignee_id": 1, "note": "call on Monday"})
    assert p.status_code == 200 and p.json()["status"] == "in_progress"
    client.patch(f"/api/recommendations/{r['id']}", headers=admin, json={"outcome": "Paid KES 40,000"})
    hist = client.get(f"/api/recommendations/{r['id']}", headers=admin).json()["history"]
    assert [h["action"] for h in hist][-1] == "outcome" and len(hist) == 3
    again = client.post("/api/recommendations/generate", headers=admin, params=Q).json()
    assert again["new"] == 0                                                           # idempotent; status preserved
    assert client.get(f"/api/recommendations/{r['id']}", headers=admin).json()["status"] == "in_progress"


def test_complete_batch_auto_generates_official_report(client, admin, db):
    load_scenario(client, admin)
    rep = client.get("/api/reports", headers=admin).json()
    assert len(rep) == 1 and rep[0]["status"] == "official"
    payload = client.get(f"/api/reports/{rep[0]['id']}", headers=admin).json()["payload"]
    assert payload["sales"]["summary"]["value"] == CUR_VALUE and payload["limitations"]
    for fmt, magic in (("pdf", b"%PDF"), ("xlsx", b"PK")):
        d = client.get(f"/api/reports/{rep[0]['id']}/download", headers=admin, params={"format": fmt})
        assert d.status_code == 200 and d.content[:4].startswith(magic)


def test_incomplete_batch_is_provisional_or_blocked(client, admin):
    r = upload(client, admin, "sales", build("sales", SALES))
    client.post(f"/api/uploads/{r.json()['id']}/commit", json={}, headers=admin)      # only 1 of 4 datasets
    batches = client.get("/api/batches", headers=admin).json()
    assert batches[0]["complete"] is False and set(batches[0]["missing"]) == {"payments", "expenses", "credit"}
    gen = client.post("/api/reports/generate", headers=admin, params=Q)
    assert gen.status_code == 200 and gen.json()["status"] == "provisional" and "incomplete" in gen.json()["reasons"][0]
    client.put("/api/settings/report_policy", headers=admin, json={"value": "block"})
    blocked = client.post("/api/reports/generate", headers=admin, params=Q)
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "report_blocked"


def test_exception_workbench_and_audit(client, admin, db):
    bad = build("sales", [dict(SALES[0], Line_Total_KES=1)])
    r = upload(client, admin, "sales", bad)
    iid = client.get("/api/issues", headers=admin, params={"category": "line_total_mismatch"}).json()["items"][0]["id"]
    assert client.patch(f"/api/issues/{iid}", headers=admin, json={"status": "accepted"}).status_code == 422     # reason mandatory
    ok = client.patch(f"/api/issues/{iid}", headers=admin, json={"status": "accepted", "note": "customer confirmed discount"})
    assert ok.status_code == 200
    hist = client.get(f"/api/issues/{iid}", headers=admin).json()
    assert hist["status"] == "accepted" and hist["resolution_note"] and len(hist["history"]) == 1
    assert client.post(f"/api/uploads/{r.json()['id']}/commit", json={"include_warnings": True}, headers=admin).status_code == 422   # note needed
    assert db.query(AuditEvent).filter_by(action="issue_status").count() == 1


def test_customer_merge_requires_human_and_moves_history(client, admin):
    rows = [dict(r_) for r_ in SALES[:1]] + [dict(SALES[0], Customer_Name="Alpha  Hardware  Kisi", Sale_Date=SALES[0]["Sale_Date"].replace(day=11))]
    upload_r = upload(client, admin, "sales", build("sales", rows))
    client.post(f"/api/uploads/{upload_r.json()['id']}/commit", json={}, headers=admin)
    review = client.get("/api/customers/review", headers=admin).json()
    assert len(review) == 2
    a, b = review[0]["id"], review[0]["candidates"][0]["id"]
    assert client.post("/api/customers/merge", headers=admin, json={"keep_id": a, "drop_id": b, "note": ""}).status_code == 422
    assert client.post("/api/customers/merge", headers=admin, json={"keep_id": a, "drop_id": b, "note": "same shop, typo"}).status_code == 200
    items = get(client, admin, "/api/customers", date_from="2026-01-01")["items"]
    assert len(items) == 1 and items[0]["orders"] == 2


def test_export_csv_is_audited(client, admin, db):
    load_scenario(client, admin)
    r = client.get("/api/export/sales.csv", headers=admin, params=Q)
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0][0] == "date" and len(rows) == 7 and r.headers["content-disposition"].startswith("attachment")
    assert db.query(AuditEvent).filter_by(action="export").count() == 1


def test_monitoring_and_health(client, admin):
    load_scenario(client, admin)
    m = client.get("/api/monitoring", headers=admin).json()
    assert m["batches"][0]["complete"] is True and m["failed_jobs"] == 0 and len(m["files"]) == 4
    assert client.get("/api/health").json() == {"status": "ok", "database": "ok"}


def test_settings_validation(client, admin):
    assert client.put("/api/settings/overdue_alert_kes", headers=admin, json={"value": "lots"}).status_code == 422
    assert client.put("/api/settings/nope", headers=admin, json={"value": 1}).status_code == 404
    assert client.put("/api/settings/overdue_alert_kes", headers=admin, json={"value": 20000}).status_code == 200


def test_templates_downloadable(client):
    r = client.get("/api/templates/sales")
    assert r.status_code == 200 and r.content[:2] == b"PK"
    assert client.get("/api/templates/nope").status_code == 404
