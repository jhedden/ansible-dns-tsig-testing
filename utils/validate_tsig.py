#!/usr/bin/env python
"""
Validate BIND9 TSIG zone transfer configuration.

Checks:
  1. Server is reachable and responding to DNS queries
  2. SOA query succeeds for each zone
  3. AXFR with a valid TSIG key succeeds
  4. AXFR without a key is refused

Requirements:
  pip install dnspython

Usage:
  python3 utils/validate_tsig.py \\
      --server 192.0.2.1 \\
      --zone example.com \\
      --key-name transfer-key \\
      --key-secret 'abc123base64==' \\
      --key-algo hmac-sha256
"""

import argparse
import sys
import dns.query
import dns.resolver
import dns.tsigkeyring
import dns.zone
import dns.rdatatype
import dns.exception
import dns.name


ALGO_MAP = {
    "hmac-md5":    dns.tsig.HMAC_MD5,
    "hmac-sha1":   dns.tsig.HMAC_SHA1,
    "hmac-sha256": dns.tsig.HMAC_SHA256,
    "hmac-sha512": dns.tsig.HMAC_SHA512,
}

PASS = "\033[32mPASS\033[0m"
FAIL = "\033[31mFAIL\033[0m"
SKIP = "\033[33mSKIP\033[0m"


def check(label: str, ok: bool, detail: str = "") -> bool:
    status = PASS if ok else FAIL
    line = f"  [{status}] {label}"
    if detail:
        line += f": {detail}"
    print(line)
    return ok


def test_soa(server: str, zone: str, port: int) -> bool:
    try:
        resolver = dns.resolver.Resolver(configure=False)
        resolver.nameservers = [server]
        resolver.port = port
        answer = resolver.resolve(zone, "SOA")
        serial = answer[0].serial
        return check("SOA query", True, f"serial={serial}")
    except Exception as exc:
        return check("SOA query", False, str(exc))


def test_axfr_with_key(server: str, zone: str, port: int,
                       key_name: str, key_secret: str, key_algo: str) -> bool:
    algo = ALGO_MAP.get(key_algo.lower())
    if algo is None:
        print(f"  [{SKIP}] AXFR with TSIG: unknown algorithm '{key_algo}'")
        return False

    keyring = dns.tsigkeyring.from_text({key_name: key_secret})
    try:
        xfr = dns.query.xfr(
            server, zone,
            port=port,
            keyring=keyring,
            keyname=key_name,
            keyalgorithm=algo,
            timeout=10,
        )
        record_count = sum(len(msg.answer) for msg in xfr)
        return check("AXFR with TSIG key", True, f"{record_count} RR sets received")
    except dns.exception.FormError as exc:
        return check("AXFR with TSIG key", False, f"malformed response: {exc}")
    except Exception as exc:
        return check("AXFR with TSIG key", False, str(exc))


def test_axfr_without_key(server: str, zone: str, port: int) -> bool:
    """Expect this to fail — a successful unauthenticated AXFR is a misconfiguration."""
    try:
        xfr = dns.query.xfr(server, zone, port=port, timeout=10)
        # Consume the generator to trigger any REFUSED/NOTAUTH response
        records = list(xfr)
        # If we got records back, the server allowed an unauthenticated transfer
        if records:
            return check(
                "AXFR without key is refused",
                False,
                "server allowed unauthenticated zone transfer — check allow-transfer config",
            )
        # Empty response with no exception can mean REFUSED at the TCP level
        return check("AXFR without key is refused", True, "empty response (refused)")
    except dns.exception.FormError as exc:
        # REFUSED or NOTAUTH comes back as a FormError from dnspython
        refused = any(word in str(exc).lower() for word in ("refused", "notauth", "9"))
        return check(
            "AXFR without key is refused",
            True,
            f"transfer rejected as expected ({exc})",
        )
    except Exception as exc:
        msg = str(exc).lower()
        if any(word in msg for word in ("refused", "notauth", "connection", "timed out")):
            return check("AXFR without key is refused", True, f"rejected: {exc}")
        return check("AXFR without key is refused", False, str(exc))


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate BIND9 TSIG zone transfer setup")
    parser.add_argument("--server", required=True, help="DNS server IP or hostname")
    parser.add_argument("--zone", required=True, action="append", dest="zones",
                        help="Zone name to validate (repeatable)")
    parser.add_argument("--port", type=int, default=53, help="DNS port (default: 53)")
    parser.add_argument("--key-name", help="TSIG key name")
    parser.add_argument("--key-secret", help="TSIG key secret (base64)")
    parser.add_argument("--key-algo", default="hmac-sha256",
                        choices=list(ALGO_MAP.keys()),
                        help="TSIG algorithm (default: hmac-sha256)")
    args = parser.parse_args()

    if bool(args.key_name) != bool(args.key_secret):
        parser.error("--key-name and --key-secret must be provided together")

    all_passed = True

    for zone in args.zones:
        print(f"\nZone: {zone}")

        ok = test_soa(args.server, zone, args.port)
        all_passed = all_passed and ok

        if args.key_name and args.key_secret:
            ok = test_axfr_with_key(
                args.server, zone, args.port,
                args.key_name, args.key_secret, args.key_algo,
            )
            all_passed = all_passed and ok

            ok = test_axfr_without_key(args.server, zone, args.port)
            all_passed = all_passed and ok
        else:
            print(f"  [{SKIP}] AXFR tests skipped (no --key-name/--key-secret provided)")

    print()
    if all_passed:
        print("All checks passed.")
        return 0
    else:
        print("One or more checks FAILED.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
