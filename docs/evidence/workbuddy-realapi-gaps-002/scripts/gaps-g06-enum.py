"""G-06/G-10: bind each scan-enum asset via REAL HTTP, record responses as JSONL.
Then the shipped frontend module classifies them (separate step). No mocks."""
import json, urllib.request, urllib.error

BASE = "http://127.0.0.1:18099/api/v1"
TOKEN = open("test-oidc/tokens/supplier_admin.token").read().strip()
PRODUCT = "e404374d-eb67-4373-a18a-ab7ebc44f81c"
ENT = "11111111-1111-4111-8111-111111111111"

CASES = [
    ("available_not_scanned", "cccccccc-cccc-4ccc-8ccc-ccccccccccd1", "dddddddd-dddd-4ddd-8ddd-dddddddddde1", "awaiting_scan"),
    ("available_error",        "cccccccc-cccc-4ccc-8ccc-ccccccccccd2", "dddddddd-dddd-4ddd-8ddd-dddddddddde2", "scan_unknown"),
    ("pending_validation",     "cccccccc-cccc-4ccc-8ccc-ccccccccccd3", "dddddddd-dddd-4ddd-8ddd-dddddddddde3", "clean_scan_generic"),
    ("deleted",                "cccccccc-cccc-4ccc-8ccc-ccccccccccd4", "dddddddd-dddd-4ddd-8ddd-dddddddddde4", "clean_scan_generic"),
    ("legacy_unverified",      "cccccccc-cccc-4ccc-8ccc-ccccccccccd5", "dddddddd-dddd-4ddd-8ddd-dddddddddde5", "clean_scan_generic"),
    ("available_infected",     "cccccccc-cccc-4ccc-8ccc-ccccccccccd6", "dddddddd-dddd-4ddd-8ddd-dddddddddde6", "quarantined"),
    ("dual_rejected_infected", "cccccccc-cccc-4ccc-8ccc-ccccccccccd7", "dddddddd-dddd-4ddd-8ddd-dddddddddde7", "quarantined"),
    ("dual_rejected_notscan",  "cccccccc-cccc-4ccc-8ccc-ccccccccccd8", "dddddddd-dddd-4ddd-8ddd-dddddddddde8", "rejected"),
]

rows = []
for case, fa, fv, expected in CASES:
    payload = json.dumps({"enterprise_id": ENT, "file_asset_id": fa, "file_asset_version_id": fv}).encode()
    req = urllib.request.Request(
        f"{BASE}/workbench/products/{PRODUCT}/images",
        data=payload, method="POST",
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req) as resp:
            status, body = resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        status, body = e.code, json.loads(e.read())
    row = {"case": case, "attachment_scan": case, "status": status, "body": body, "expected": expected}
    rows.append(row)
    print(f"{case} | HTTP {status} | detail={body.get('detail')!r} | expected_kind={expected}")

with open("evidence/27-g06-enum-responses.jsonl", "w", encoding="utf-8") as f:
    for row in rows:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
print(f"RECORDED={len(rows)} cases -> evidence/27-g06-enum-responses.jsonl")
