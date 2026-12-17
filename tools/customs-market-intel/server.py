#!/usr/bin/env python3
"""Local web app + same-origin proxy for the UN Comtrade public preview API."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parent
API_BASE = "https://comtradeapi.un.org/public/v1/preview/C/A/HS"
ALLOWED_FLOWS = {"M", "X"}


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body, content_type="application/json; charset=utf-8"):
        if isinstance(body, bytes):
            payload = body
        elif content_type.startswith("application/json"):
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        else:
            payload = str(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in {"/", "/index.html", "/buyers.html"}:
            page = "buyers.html" if parsed.path == "/buyers.html" else "index.html"
            self._send(200, (ROOT / page).read_bytes(), "text/html; charset=utf-8")
            return
        if parsed.path != "/api/trade":
            self._send(404, {"error": "Not found"})
            return

        q = parse_qs(parsed.query)
        reporter = q.get("reporterCode", [""])[0]
        period = q.get("period", [""])[0]
        partner = q.get("partnerCode", ["156"])[0]
        flow = q.get("flowCode", ["M"])[0]
        cmd = q.get("cmdCode", ["TOTAL"])[0].upper()

        if not reporter.isdigit() or not partner.isdigit():
            self._send(400, {"error": "国家/贸易伙伴代码必须是数字。"})
            return
        if not (len(period) == 4 and period.isdigit()):
            self._send(400, {"error": "年份格式应为 YYYY。"})
            return
        if flow not in ALLOWED_FLOWS:
            self._send(400, {"error": "贸易方向仅支持进口 M 或出口 X。"})
            return
        if cmd != "TOTAL" and not (cmd.isdigit() and 2 <= len(cmd) <= 6):
            self._send(400, {"error": "HS 编码请输入 TOTAL 或 2–6 位数字。"})
            return

        params = {
            "reporterCode": reporter,
            "period": period,
            "partnerCode": partner,
            "flowCode": flow,
            "cmdCode": cmd,
            "mot": "0",
            "aggregateBy": "6",
            "breakdownMode": "classic",
            "includeDesc": "true",
        }
        request = Request(
            API_BASE + "?" + urlencode(params),
            headers={"User-Agent": "NOMI-Customs-Research/0.1", "Accept": "application/json"},
        )
        try:
            with urlopen(request, timeout=30) as response:
                raw = response.read()
            data = json.loads(raw.decode("utf-8"))
            self._send(200, data)
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:1200]
            self._send(502, {"error": f"UN Comtrade 返回 HTTP {exc.code}", "detail": detail})
        except (URLError, TimeoutError) as exc:
            self._send(502, {"error": "无法连接 UN Comtrade，请检查网络后重试。", "detail": str(exc)})
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            self._send(502, {"error": "UN Comtrade 返回的数据无法解析。", "detail": str(exc)})

    def log_message(self, fmt, *args):
        print("[NOMI]", fmt % args)


if __name__ == "__main__":
    host, port = "127.0.0.1", 8765
    print(f"NOMI Customs Query: http://{host}:{port}")
    print("Press Ctrl+C to stop.")
    ThreadingHTTPServer((host, port), Handler).serve_forever()
