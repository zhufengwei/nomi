"""G-08: full production_relation_type matrix via REAL HTTP. 3 factory relations x 6 literals."""
import json, urllib.request, urllib.error

BASE = "http://127.0.0.1:18099/api/v1"
TOKEN = open("test-oidc/tokens/supplier_admin.token").read().strip()
ENT = "11111111-1111-4111-8111-111111111111"
FACTORIES = {
    "owner":   "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1",
    "partner": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2",
    "other":   "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa3",
}
RELATIONS = ["self_manufactured", "oem", "odm", "contract_manufactured", "authorized_production", "other"]

def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{BASE}{path}", data=data, method=method,
          headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())

rows = []
for ftype, fid in FACTORIES.items():
    for rel in RELATIONS:
        status, body = call("POST", "/workbench/products", {
            "enterprise_id": ENT,
            "product_name": f"WB G08 {ftype} {rel}",
            "factory_relations": [{"factory_id": fid, "production_relation_type": rel}],
        })
        row = {"factory_relation": ftype, "production_relation_type": rel,
               "create_status": status, "create_body": body}
        # For 201, read back persisted relation type via real HTTP.
        if status == 201:
            pid = body["product_id"]
            gstatus, gbody = call("GET", f"/workbench/products/{pid}?enterprise_id={ENT}")
            persisted = [f.get("production_relation_type") for f in gbody.get("factories", [])]
            row["readback_status"] = gstatus
            row["persisted_relation_types"] = persisted
        expected = 422 if (ftype in {"partner", "other"} and rel == "self_manufactured") else 201
        row["expected_status"] = expected
        row["pass"] = (status == expected)
        if status == 201:
            row["pass"] = row["pass"] and (row.get("persisted_relation_types") == [rel])
        rows.append(row)
        print(f"{ftype:8} + {rel:22} | create={status} expected={expected} "
              f"persisted={row.get('persisted_relation_types','-')} pass={row['pass']}")

with open("evidence/30-g08-matrix.jsonl", "w", encoding="utf-8") as f:
    for r in rows:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
passed = sum(1 for r in rows if r["pass"])
print(f"G08_MATRIX_ASSERTIONS={passed}/{len(rows)} PASS")
print(f"STATUS_201={sum(1 for r in rows if r['create_status']==201)} "
      f"STATUS_422={sum(1 for r in rows if r['create_status']==422)}")
