"""Cloudtype recovery health check: no credentials or response bodies in logs."""
import argparse
import json
import socket
import ssl
import sys
import time
from datetime import datetime, timezone
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def probe(url, opener=None):
    opener = opener or build_opener(NoRedirect())
    try:
        with opener.open(Request(url, headers={"Accept": "application/json"}), timeout=15) as response:
            code = response.status
            if code != 200:
                return code, "unexpected_http"
            try:
                raw = response.read(4097)
                if len(raw) > 4096:
                    return code, "response_too_large"
                body = json.loads(raw)
            except (ValueError, UnicodeError, RecursionError):
                return code, "invalid_json"
            if not isinstance(body, dict) or body.get("status") != "ok" or body.get("service") != "AION2 Legion API":
                return code, "unexpected_response"
            return code, "healthy"
    except HTTPError as exc:
        code = exc.code
        exc.close()
        reason = "not_found" if code == 404 else "server_error" if code >= 500 else "unexpected_http"
        return code, reason
    except ValueError:
        return 0, "invalid_http_response"
    except HTTPException:
        return 0, "http_protocol_error"
    except (URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return 0, "timeout"
        if isinstance(reason, socket.gaierror):
            return 0, "dns_error"
        if isinstance(reason, ssl.SSLError):
            return 0, "tls_error"
        if isinstance(reason, ConnectionRefusedError):
            return 0, "connection_refused"
        return 0, "connection_error"


def check(url, phase, attempts, delay, probe_fn=probe, sleep_fn=time.sleep):
    reasons = []
    for attempt in range(1, attempts + 1):
        code, reason = probe_fn(url)
        reasons.append(reason)
        print(json.dumps({"utc": datetime.now(timezone.utc).isoformat(), "phase": phase,
                          "attempt": attempt, "http": code, "reason": reason}, ensure_ascii=True), flush=True)
        if reason == "healthy":
            return "healthy"
        if attempt < attempts:
            sleep_fn(delay)
    if all(reason == "not_found" for reason in reasons):
        return "not_found"
    return reasons[-1] if len(set(reasons)) == 1 else "mixed_failure"


def main():
    import os
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--phase", required=True, choices=("scheduled", "after_deploy"))
    parser.add_argument("--attempts", type=int, required=True)
    parser.add_argument("--delay", type=int, required=True)
    args = parser.parse_args()
    if args.attempts < 1 or args.delay < 0:
        parser.error("invalid retry settings")
    result = check(args.url, args.phase, args.attempts, args.delay)
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as f:
            f.write("result=" + result + "\n")
    print(f"Cloudtype {args.phase}: {result}", flush=True)
    if result == "healthy":
        return 0
    if args.phase == "scheduled" and result == "not_found":
        print("::warning::Repeated HTTP 404; service unavailable. Confirm provider status if recovery fails.")
        return 0
    print(f"::error::Cloudtype {args.phase} failed: {result}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
