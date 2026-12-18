import asyncio
from datetime import UTC, datetime

import pytest

from app.services.nomi_site_feed import (
    FeedError,
    PublicOnlyResolver,
    default_feed_url,
    normalize_site_url,
    validate_feed,
)


def valid_payload():
    now = datetime.now(UTC)
    return {
        "schemaVersion": "1.0",
        "kind": "nomi-site-listing",
        "generatedAt": now.isoformat(),
        "site": {
            "url": "https://example.com",
            "nameZh": "示例工厂",
            "summary": {"en": "Factory summary"},
            "address": {"zh": "浙江湖州"},
            "logoUrl": "https://example.com/logo.png",
            "contact": {"email": "private@example.com"},
        },
        "categories": [
            {"code": "GLASS", "name": {"zh": "玻璃制品"}}
        ],
        "products": [{"id": "1"}, {"id": "2"}],
        "consent": {"version": "NOMI-LISTING-v1", "acceptedAt": now.date().isoformat()},
    }


def test_default_feed_uses_well_known_path():
    assert default_feed_url("https://example.com") == (
        "https://example.com/.well-known/nomi-site.json"
    )


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://user:password@example.com",
        "http://localhost",
        "https://example.com#fragment",
    ],
)
def test_site_url_rejects_unsafe_values(url):
    with pytest.raises(FeedError):
        normalize_site_url(url)


def test_valid_feed_keeps_missing_language_missing_and_excludes_contact():
    feed = validate_feed(valid_payload(), "https://example.com")
    projection = feed.projection

    assert projection["summary_en"] == "Factory summary"
    assert projection["summary_zh"] is None
    assert projection["location_zh"] == "浙江湖州"
    assert projection["location_en"] is None
    assert projection["product_count"] == 2
    assert "contact" not in projection
    assert feed.payload_sha256 and len(feed.payload_sha256) == 64


def test_feed_site_origin_must_match_registered_site():
    payload = valid_payload()
    payload["site"]["url"] = "https://attacker.example/"

    with pytest.raises(FeedError) as error:
        validate_feed(payload, "https://example.com")

    assert error.value.code == "site_origin_mismatch"


def test_feed_requires_explicit_consent_and_supported_schema():
    payload = valid_payload()
    payload["consent"] = {"version": "NOMI-LISTING-v1"}

    with pytest.raises(FeedError) as error:
        validate_feed(payload, "https://example.com")
    assert error.value.code == "invalid_consent"

    payload = valid_payload()
    payload["schemaVersion"] = "2.0"
    with pytest.raises(FeedError) as error:
        validate_feed(payload, "https://example.com")
    assert error.value.code == "unsupported_schema"


def test_resolver_rejects_loopback_addresses():
    resolver = PublicOnlyResolver()
    with pytest.raises(OSError):
        asyncio.run(resolver.resolve("127.0.0.1", 80))


def test_resolver_rejects_private_dns_answer(monkeypatch):
    class FakeLoop:
        async def getaddrinfo(self, host, port, family, type):
            return [
                (2, 1, 6, "", ("10.20.30.40", port)),
                (2, 1, 6, "", ("93.184.216.34", port)),
            ]

    monkeypatch.setattr(asyncio, "get_running_loop", lambda: FakeLoop())
    with pytest.raises(OSError):
        asyncio.run(PublicOnlyResolver().resolve("mixed.example", 443))


def test_site_url_normalization_preserves_existing_query():
    assert normalize_site_url("HTTPS://Example.COM/?campaign=legacy") == (
        "https://example.com?campaign=legacy"
    )
    assert default_feed_url("https://example.com?campaign=legacy") == (
        "https://example.com/.well-known/nomi-site.json"
    )



def test_feed_rejects_unparseable_or_future_timestamps():
    payload = valid_payload()
    payload["generatedAt"] = "not-a-timestamp"
    with pytest.raises(FeedError) as error:
        validate_feed(payload, "https://example.com")
    assert error.value.code == "invalid_timestamp"

    payload = valid_payload()
    payload["consent"]["acceptedAt"] = "2999-01-01T00:00:00Z"
    with pytest.raises(FeedError) as error:
        validate_feed(payload, "https://example.com")
    assert error.value.code == "future_timestamp"


def test_feed_accepts_date_only_consent_timestamp():
    payload = valid_payload()
    accepted_at = datetime.now(UTC).date().isoformat()
    payload["consent"]["acceptedAt"] = accepted_at
    feed = validate_feed(payload, "https://example.com")
    assert feed.projection["consent_accepted_at"] == accepted_at



def test_feed_rejects_unbounded_or_malformed_collections():
    payload = valid_payload()
    payload["products"] = [{}] * 501
    with pytest.raises(FeedError) as error:
        validate_feed(payload, "https://example.com")
    assert error.value.code == "too_many_products"

    payload = valid_payload()
    payload["products"] = ["not-an-object"]
    with pytest.raises(FeedError) as error:
        validate_feed(payload, "https://example.com")
    assert error.value.code == "invalid_product"

    payload = valid_payload()
    payload["categories"] = "not-an-array"
    with pytest.raises(FeedError) as error:
        validate_feed(payload, "https://example.com")
    assert error.value.code == "invalid_categories"
