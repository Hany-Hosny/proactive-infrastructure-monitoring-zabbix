#!/usr/bin/env python3
"""Read-only network and API preflight for the existing Zabbix lab."""
import argparse
import json
import socket
import sys
import urllib.error
import urllib.request


def port_check(host: str, port: int, timeout: float) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def api_version(url: str, timeout: float) -> str:
    payload = json.dumps({"jsonrpc": "2.0", "method": "apiinfo.version", "params": {}, "id": 1}).encode()
    request = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json-rpc"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = json.load(response)
    if "error" in data or "result" not in data:
        raise RuntimeError(f"Zabbix API error: {data.get('error', 'missing result')}")
    return str(data["result"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", default="192.168.56.17")
    parser.add_argument("--api-url", default="http://192.168.56.17/zabbix/api_jsonrpc.php")
    parser.add_argument("--timeout", type=float, default=3.0)
    args = parser.parse_args()
    failures = 0
    for port, label in ((10051, "active-check endpoint"), (80, "frontend HTTP")):
        ok = port_check(args.server, port, args.timeout)
        print(f"{'PASS' if ok else 'FAIL'} {label}: {args.server}:{port}")
        failures += not ok
    try:
        print(f"PASS Zabbix API version: {api_version(args.api_url, args.timeout)}")
    except (OSError, urllib.error.URLError, ValueError, RuntimeError) as exc:
        print(f"FAIL Zabbix API: {exc}", file=sys.stderr)
        failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
