#!/usr/bin/env bash
# G-02 / G-05 — directory disclosure + MOQ isolation. REAL HTTP only.
set -u
BASE=http://127.0.0.1:18099/api/v1
TOK=test-oidc/tokens
PUB=e404374d-eb67-4373-a18a-ab7ebc44f81c   # enterprise A, disclosed (public control)
HB=9b000000-0000-4000-8000-000000000001     # enterprise B, private+name only
HC=9b000000-0000-4000-8000-000000000002     # enterprise C, platform but no products
HD=9b000000-0000-4000-8000-000000000003     # enterprise D, no directory profile

hdr() { echo; echo "$1"; }
req() {
  local label="$1" actor="$2" path="$3"
  local out code
  out=$(curl -s -w "\n__HTTP__%{http_code}" -H "Authorization: Bearer $(cat "$TOK/$actor.token")" "$BASE$path")
  code="${out##*__HTTP__}"
  body="${out%$'\n'__HTTP__*}"
  echo "--- $label | actor=$actor | GET $path"
  echo "HTTP=$code BODY=$body"
  CURL_EXIT=$?
  echo "CURL_EXIT=$CURL_EXIT"
}

hdr "=== G-02: buyer (enterprise B viewer) guesses hidden product ids ==="
for pid in "$HB" "$HC" "$HD"; do req "G02-buyer-hidden" buyer "/directory/products/$pid"; done
hdr "=== G-02: outsider (enterprise B owner) guesses hidden product ids ==="
for pid in "$HB" "$HC" "$HD"; do req "G02-outsider-hidden" outsider "/directory/products/$pid"; done
hdr "=== G-02: supplier_admin (enterprise A owner) guesses hidden product ids ==="
for pid in "$HB" "$HC" "$HD"; do req "G02-supadmin-hidden" supplier_admin "/directory/products/$pid"; done
hdr "=== G-02/G-05 control: disclosed enterprise A product (same data shape, has MOQ) ==="
req "G05-public-control" buyer "/directory/products/$PUB"
hdr "=== G-05: list boundary — hidden products must not appear, total counts only disclosed ==="
req "G05-list-WB" buyer "/directory/products?q=WB"
req "G05-list-Hidden" buyer "/directory/products?q=Hidden"
hdr "=== G-02: unauthenticated directory detail ==="
code=$(curl -s -o /tmp/g02-unauth.json -w "%{http_code}" "$BASE/directory/products/$HB")
echo "G02-unauth GET /directory/products/$HB HTTP=$code BODY=$(cat /tmp/g02-unauth.json)"
