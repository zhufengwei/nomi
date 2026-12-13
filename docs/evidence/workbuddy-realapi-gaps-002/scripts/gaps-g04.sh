#!/usr/bin/env bash
# G-04 — cross-enterprise factory / media / product ID guessing. REAL HTTP only.
# outsider = enterprise B owner, guessing enterprise A's IDs.
set -u
BASE=http://127.0.0.1:18099/api/v1
TOKB=test-oidc/tokens/outsider.token
B=22222222-2222-4222-8222-222222222222
A_FACTORY=aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1
A_ASSET=cccccccc-cccc-4ccc-8ccc-ccccccccccc5
A_AVERSION=dddddddd-dddd-4ddd-8ddd-ddddddddddd5
A_PRODUCT=e404374d-eb67-4373-a18a-ab7ebc44f81c
RANDOM=00000000-0000-4000-8000-000000000042   # nonexistent control

hdr() { echo; echo "$1"; }
j() {  # j GET/POST with B token
  local label="$1" method="$2" path="$3" data="${4:-}"
  local out code body
  if [ -n "$data" ]; then
    out=$(curl -s -w "\n__HTTP__%{http_code}" -X "$method" -H "Authorization: Bearer $(cat "$TOKB")" -H 'Content-Type: application/json' -d "$data" "$BASE$path")
  else
    out=$(curl -s -w "\n__HTTP__%{http_code}" -X "$method" -H "Authorization: Bearer $(cat "$TOKB")" "$BASE$path")
  fi
  code="${out##*__HTTP__}"; body="${out%$'\n'__HTTP__*}"
  echo "--- $label | $method $path"
  echo "HTTP=$code BODY=$body"
}

hdr "=== G-04 factory: enterprise B guesses enterprise A factory ID ==="
j "G04-factory-read-guess"  GET  "/workbench/factories/$A_FACTORY?enterprise_id=$B"
j "G04-factory-read-control" GET "/workbench/factories/$RANDOM?enterprise_id=$B"
j "G04-factory-capacity-guess" GET "/workbench/factories/$A_FACTORY/capacity?enterprise_id=$B"
j "G04-factory-equipment-guess" GET "/workbench/factories/$A_FACTORY/equipment?enterprise_id=$B"

hdr "=== G-04 media/files: enterprise B guesses enterprise A asset ID ==="
j "G04-file-read-guess"     GET  "/workbench/files/$A_ASSET?enterprise_id=$B"
j "G04-file-read-control"   GET  "/workbench/files/$RANDOM?enterprise_id=$B"
j "G04-file-content-guess"  GET  "/workbench/files/$A_ASSET/content?enterprise_id=$B"
j "G04-file-relate-guess"   POST "/workbench/files/$A_ASSET/relations" \
   "{\"enterprise_id\":\"$B\",\"relation_type\":\"enterprise_document\"}"
j "G04-file-visibility-guess" PATCH "/workbench/files/$A_ASSET/visibility" \
   "{\"enterprise_id\":\"$B\",\"visibility\":\"shared\"}"

hdr "=== G-04 product + media binding: enterprise B guesses enterprise A product ID ==="
j "G04-product-read-guess" GET "/workbench/products/$A_PRODUCT?enterprise_id=$B"
j "G04-product-read-control" GET "/workbench/products/$RANDOM?enterprise_id=$B"
j "G04-product-bind-guess" POST "/workbench/products/$A_PRODUCT/images" \
   "{\"enterprise_id\":\"$B\",\"file_asset_id\":\"$A_ASSET\",\"file_asset_version_id\":\"$A_AVERSION\"}"

hdr "=== G-04 note: B token + A enterprise_id (membership check, read-only) ==="
j "G04-wrong-enterprise" GET "/workbench/products/$A_PRODUCT?enterprise_id=11111111-1111-4111-8111-111111111111"
