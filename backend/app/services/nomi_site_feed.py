"""Safe pull and validation for public NOMI site listing feeds."""
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import socket
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urljoin, urlsplit

import aiohttp

MAX_FEED_BYTES = 1024 * 1024
MAX_REDIRECTS = 2
FETCH_TIMEOUT_SECONDS = 10


class FeedError(ValueError):
    def __init__(self, code: str, message: str, *, withdrawn: bool = False):
        super().__init__(message)
        self.code = code
        self.withdrawn = withdrawn


@dataclass(frozen=True)
class ValidatedFeed:
    payload: dict[str, Any]
    payload_sha256: str
    projection: dict[str, Any]


def _origin(url: str) -> tuple[str, str, int]:
    parsed = urlsplit(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower().rstrip(".")
    port = parsed.port or (443 if scheme == "https" else 80)
    return scheme, host, port


def normalize_site_url(value: str) -> str:
    if len(value) > 2048:
        raise FeedError("invalid_url", "站点网址过长")
    try:
        parsed = urlsplit(value.strip())
    except ValueError as exc:
        raise FeedError("invalid_url", "站点网址格式无效") from exc
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.hostname:
        raise FeedError("invalid_url", "站点网址必须是有效的 HTTP 或 HTTPS 地址")
    if parsed.username or parsed.password:
        raise FeedError("invalid_url", "站点网址不能包含用户名或密码")
    if parsed.fragment or parsed.path not in {"", "/"}:
        raise FeedError("invalid_url", "请填写官网根网址，不要附加路径或 fragment")
    try:
        port = parsed.port
        host = parsed.hostname.encode("idna").decode("ascii").lower().rstrip(".")
    except (ValueError, UnicodeError) as exc:
        raise FeedError("invalid_url", "站点主机名或端口无效") from exc
    if host in {"localhost", "localhost.localdomain"}:
        raise FeedError("unsafe_url", "不允许使用本机地址")
    if ":" in host:
        host = f"[{host}]"
    default_port = 443 if scheme == "https" else 80
    netloc = host if port is None or port == default_port else f"{host}:{port}"
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{scheme}://{netloc}{query}"


def default_feed_url(site_url: str) -> str:
    parsed = urlsplit(site_url)
    return f"{parsed.scheme}://{parsed.netloc}/.well-known/nomi-site.json"


def _is_public_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    return address.is_global and not (
        address.is_private or address.is_loopback or address.is_link_local
        or address.is_multicast or address.is_reserved or address.is_unspecified
    )


class PublicOnlyResolver(aiohttp.abc.AbstractResolver):
    """Resolve every connection afresh and reject mixed/private DNS answers."""

    async def resolve(self, host: str, port: int = 0, family: int = socket.AF_INET):
        try:
            literal = ipaddress.ip_address(host)
        except ValueError:
            loop = asyncio.get_running_loop()
            try:
                records = await loop.getaddrinfo(
                    host, port, family=socket.AF_UNSPEC, type=socket.SOCK_STREAM
                )
            except OSError as exc:
                raise OSError("DNS resolution failed") from exc
            addresses = sorted({record[4][0] for record in records})
        else:
            addresses = [str(literal)]

        if not addresses or any(not _is_public_ip(address) for address in addresses):
            raise OSError("Host resolves to a non-public address")

        resolved = []
        for address in addresses:
            ip = ipaddress.ip_address(address)
            resolved.append({
                "hostname": host,
                "host": address,
                "port": port,
                "family": socket.AF_INET6 if ip.version == 6 else socket.AF_INET,
                "proto": 0,
                "flags": 0,
            })
        return resolved

    async def close(self) -> None:
        return None


def _localized(value: Any, *, limit: int = 2000) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    output: dict[str, str] = {}
    for language in ("zh", "en"):
        text = value.get(language)
        if isinstance(text, str) and text.strip():
            output[language] = text.strip()[:limit]
    return output


def _safe_public_url(value: Any, expected_origin: tuple[str, str, int]) -> str | None:
    if not isinstance(value, str) or len(value) > 2048:
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return None
        if parsed.username or parsed.password:
            return None
        if _origin(value) != expected_origin:
            return None
        return value
    except ValueError:
        return None


def _validate_feed_timestamp(value: Any, field: str, *, date_only: bool = False) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 80:
        raise FeedError("invalid_timestamp", f"Feed {field} 时间格式无效")
    raw = value.strip()
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise FeedError("invalid_timestamp", f"Feed {field} 时间格式无效") from exc
    if not date_only and ("T" not in raw and " " not in raw):
        raise FeedError("invalid_timestamp", f"Feed {field} 必须包含日期和时间")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    if parsed > datetime.now(UTC) + timedelta(minutes=5):
        raise FeedError("future_timestamp", f"Feed {field} 时间不能明显晚于当前时间")
    return raw


def validate_feed(payload: Any, site_url: str) -> ValidatedFeed:
    if not isinstance(payload, dict):
        raise FeedError("invalid_json", "Feed 根节点必须是 JSON 对象")
    if payload.get("schemaVersion") != "1.0" or payload.get("kind") != "nomi-site-listing":
        raise FeedError("unsupported_schema", "Feed schemaVersion 或 kind 不受支持")

    site = payload.get("site")
    consent = payload.get("consent")
    if not isinstance(site, dict) or not isinstance(consent, dict):
        raise FeedError("invalid_payload", "Feed 缺少 site 或 consent")
    if not isinstance(consent.get("version"), str) or not consent["version"].strip():
        raise FeedError("invalid_consent", "Feed 缺少授权版本")
    accepted_at = consent.get("acceptedAt")
    if not isinstance(accepted_at, str) or not accepted_at.strip():
        raise FeedError("invalid_consent", "Feed 缺少授权接受时间")
    _validate_feed_timestamp(accepted_at, "consent.acceptedAt", date_only=True)
    _validate_feed_timestamp(payload.get("generatedAt"), "generatedAt")
    if _safe_public_url(site.get("url"), _origin(site_url)) is None:
        raise FeedError("site_origin_mismatch", "Feed site.url 与运营登记网址的 origin 不一致")

    names = {
        "name_zh": site.get("nameZh") if isinstance(site.get("nameZh"), str) else None,
        "name_en": site.get("nameEn") if isinstance(site.get("nameEn"), str) else None,
    }
    if not any(isinstance(value, str) and value.strip() for value in names.values()):
        raise FeedError("invalid_site_name", "Feed 至少需要提供中文或英文企业名称")
    summary = _localized(site.get("summary"), limit=4000)
    address = _localized(site.get("address"), limit=500)
    categories = []
    raw_categories = payload.get("categories")
    if not isinstance(raw_categories, list):
        raise FeedError("invalid_categories", "Feed categories 必须是数组")
    if len(raw_categories) > 200:
        raise FeedError("too_many_categories", "Feed categories 超过 200 项限制")
    for item in raw_categories:
        if not isinstance(item, dict):
            raise FeedError("invalid_category", "Feed category 必须是 JSON 对象")
        name = _localized(item.get("name"), limit=200)
        code = item.get("code")
        if not name or not isinstance(code, str) or not code.strip():
            raise FeedError("invalid_category", "Feed category 缺少有效名称或编码")
        categories.append({"code": code.strip()[:80], "name": name})

    products = payload.get("products")
    if not isinstance(products, list):
        raise FeedError("invalid_products", "Feed products 必须是数组")
    if len(products) > 500:
        raise FeedError("too_many_products", "Feed products 超过 500 项限制")
    if any(not isinstance(product, dict) for product in products):
        raise FeedError("invalid_product", "Feed product 必须是 JSON 对象")
    product_count = len(products)
    logo_url = _safe_public_url(site.get("logoUrl"), _origin(site_url))

    projection = {
        **{key: (value.strip()[:300] if isinstance(value, str) and value.strip() else None)
           for key, value in names.items()},
        "summary_zh": summary.get("zh"),
        "summary_en": summary.get("en"),
        "location_zh": address.get("zh"),
        "location_en": address.get("en"),
        "categories": categories,
        "product_count": product_count,
        "logo_url": logo_url,
        "schema_version": "1.0",
        "consent_version": consent["version"].strip()[:120],
        "consent_accepted_at": consent["acceptedAt"].strip()[:80],
    }
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return ValidatedFeed(
        payload=payload,
        payload_sha256=hashlib.sha256(serialized.encode("utf-8")).hexdigest(),
        projection=projection,
    )


async def fetch_public_feed(feed_url: str, site_url: str) -> ValidatedFeed:
    """Fetch a bounded JSON feed with DNS/IP SSRF protection on every hop."""
    normalize_site_url(site_url)
    current = feed_url
    timeout = aiohttp.ClientTimeout(
        total=FETCH_TIMEOUT_SECONDS, connect=5, sock_read=5
    )
    connector = aiohttp.TCPConnector(
        resolver=PublicOnlyResolver(), use_dns_cache=False, ssl=True, limit=2
    )
    try:
        async with aiohttp.ClientSession(
            connector=connector, timeout=timeout, trust_env=False,
            auto_decompress=False, headers={"Accept": "application/json", "Accept-Encoding": "identity"},
        ) as client:
            for hop in range(MAX_REDIRECTS + 1):
                try:
                    parsed = urlsplit(current)
                except ValueError as exc:
                    raise FeedError("unsafe_redirect", "Feed 重定向地址格式无效") from exc
                if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                    raise FeedError("unsafe_redirect", "Feed URL 或重定向地址不安全")
                if parsed.username or parsed.password:
                    raise FeedError("unsafe_redirect", "Feed URL 不允许包含用户凭据")
                try:
                    async with client.get(current, allow_redirects=False) as response:
                        if response.status in {301, 302, 303, 307, 308}:
                            if hop >= MAX_REDIRECTS:
                                raise FeedError("too_many_redirects", "Feed 重定向次数超限")
                            location = response.headers.get("Location")
                            if not location:
                                raise FeedError("invalid_redirect", "Feed 重定向缺少 Location")
                            current = urljoin(current, location)
                            continue
                        if response.status in {404, 410}:
                            raise FeedError("not_listed", "独立站已关闭收录或撤回授权", withdrawn=True)
                        if response.status != 200:
                            raise FeedError("upstream_error", f"独立站返回 HTTP {response.status}")
                        content_type = response.headers.get("Content-Type", "").lower()
                        if "json" not in content_type:
                            raise FeedError("invalid_content_type", "Feed 响应不是 JSON")
                        body = bytearray()
                        async for chunk in response.content.iter_chunked(65536):
                            body.extend(chunk)
                            if len(body) > MAX_FEED_BYTES:
                                raise FeedError("feed_too_large", "Feed 超过 1 MiB 限制")
                        try:
                            payload = json.loads(body)
                        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
                            raise FeedError("invalid_json", "Feed JSON 无法解析") from exc
                        return validate_feed(payload, site_url)
                except TimeoutError as exc:
                    raise FeedError("timeout", "读取独立站 Feed 超时") from exc
                except aiohttp.ClientError as exc:
                    raise FeedError("network_error", "读取独立站 Feed 失败") from exc
    finally:
        await connector.close()
    raise FeedError("fetch_failed", "读取独立站 Feed 失败")
