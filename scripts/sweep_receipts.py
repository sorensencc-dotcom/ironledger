#!/usr/bin/env python3
"""
scripts/sweep_receipts.py
Sweeps raw .eml receipts from Gmail via IMAP into ironledger's inbox/receipts/.
"""

import argparse
import email
from email.utils import parsedate_to_datetime
import getpass
import imaplib
import os
from pathlib import Path
import re
import sys
import time

try:
    import keyring
except ImportError:  # pragma: no cover - optional in minimal container envs
    keyring = None


KEYRING_SERVICE = "ironledger"
KEYRING_USERNAME = "gmail_app_password"
DEFAULT_TIMEOUT_SECONDS = 30
DEFAULT_RETRIES = 3
DEFAULT_MAX_RUNTIME_SECONDS = 1800


DEFAULT_QUERY = (
    'label:"Grocery Receipts" OR label:"Receipt Summary" OR '
    'from:(auto-confirm@amazon.com OR venmo@venmo.com OR no_reply@email.apple.com OR '
    'uber.us@uber.com OR receipts@*.com OR no-reply@exact.publix.com) OR '
    'subject:("order confirmation" OR "receipt" OR "your order" OR "invoice")'
)


def sanitize(text: str, max_len: int = 40) -> str:
    cleaned = re.sub(r'[\\/*?:"<>|]', "", text)
    cleaned = re.sub(r"\s+", "_", cleaned).strip(" ._-")
    return cleaned[:max_len] if cleaned else "unknown"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Sweep receipt emails from Gmail via IMAP for IronLedger ingestion."
    )
    parser.add_argument(
        "--user",
        "-u",
        default=os.getenv("GMAIL_USER", "sorensencc@gmail.com"),
        help="Gmail address (default: env GMAIL_USER or sorensencc@gmail.com)",
    )
    parser.add_argument(
        "--password",
        "-p",
        default=os.getenv("GMAIL_APP_PASSWORD"),
        help="16-character Google App Password (default: env GMAIL_APP_PASSWORD)",
    )
    parser.add_argument(
        "--query",
        "-q",
        default=DEFAULT_QUERY,
        help="Gmail search query string (uses X-GM-RAW syntax)",
    )
    parser.add_argument(
        "--out-dir",
        "-o",
        type=Path,
        default=Path("inbox/receipts"),
        help="Directory to save .eml files (default: inbox/receipts)",
    )
    parser.add_argument(
        "--limit",
        "-l",
        type=int,
        default=None,
        help="Maximum number of messages to fetch (default: all)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Search and list matches without downloading files",
    )
    parser.add_argument(
        "--add-label",
        default="IronLedger/Processed",
        help="Gmail label to add after downloading and exclude on subsequent sweeps (default: 'IronLedger/Processed')",
    )
    parser.add_argument(
        "--remove-label",
        default=None,
        help="Optional Gmail label to remove after downloading (e.g. 'Z-Receipts')",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"IMAP socket timeout in seconds (default: {DEFAULT_TIMEOUT_SECONDS})",
    )
    parser.add_argument(
        "--max-runtime-seconds",
        type=float,
        default=DEFAULT_MAX_RUNTIME_SECONDS,
        help=f"Overall sweep budget in seconds before stopping cleanly (0 disables; default: {DEFAULT_MAX_RUNTIME_SECONDS})",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=DEFAULT_RETRIES,
        help=f"Max connection attempts on transient network errors (default: {DEFAULT_RETRIES})",
    )
    return parser.parse_args()


def resolve_app_password(cli_password: str | None, user: str) -> str | None:
    """Resolve Gmail App Password from CLI/env, keyring, or interactive prompt."""
    if cli_password:
        return cli_password.replace(" ", "")

    if keyring is not None:
        try:
            stored = keyring.get_password(KEYRING_SERVICE, KEYRING_USERNAME)
            if stored:
                return stored.replace(" ", "")
        except Exception:
            pass

    if sys.stdin is not None and sys.stdin.isatty():
        prompted = getpass.getpass(f"Google App Password for {user}: ")
        return prompted.replace(" ", "") if prompted else None

    return None


def _is_auth_failure(exc: BaseException) -> bool:
    msg = str(exc).upper()
    return "AUTHENTICATIONFAILED" in msg or "INVALID CREDENTIALS" in msg


def connect_imap(user: str, app_password: str, timeout: float, retries: int) -> imaplib.IMAP4_SSL:
    """Connect and authenticate to Gmail IMAP with bounded retries on transient errors."""
    attempts = max(1, retries)
    for attempt in range(1, attempts + 1):
        try:
            mail = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=timeout)
            mail.login(user, app_password)
            return mail
        except imaplib.IMAP4.error as exc:
            if _is_auth_failure(exc):
                raise PermissionError(
                    f"IMAP authentication failed for {user}: {exc}. "
                    "Rotate GMAIL_APP_PASSWORD in .env (or keyring service='ironledger', "
                    "username='gmail_app_password') and re-run."
                ) from exc
            if attempt >= attempts:
                raise
            delay = min(2 ** (attempt - 1), 8)
            print(
                f"IMAP error on attempt {attempt}/{attempts}: {exc}; retrying in {delay}s...",
                file=sys.stderr,
            )
            time.sleep(delay)
        except (OSError, TimeoutError) as exc:
            if attempt >= attempts:
                raise
            delay = min(2 ** (attempt - 1), 8)
            print(
                f"Transient IMAP connection error on attempt {attempt}/{attempts}: {exc}; retrying in {delay}s...",
                file=sys.stderr,
            )
            time.sleep(delay)
    raise RuntimeError("Unreachable")  # pragma: no cover


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(line_buffering=True)
    args = parse_args()

    app_password = resolve_app_password(args.password, args.user)
    if not app_password:
        print(
            "Error: GMAIL_APP_PASSWORD is not set (checked env, keyring, and non-interactive stdin). "
            "Set GMAIL_APP_PASSWORD in C:\\dev\\IronLedger\\.env or Windows keyring.",
            file=sys.stderr,
        )
        return 1

    print(f"Connecting to imap.gmail.com:993 as {args.user}...")
    try:
        mail = connect_imap(args.user, app_password, timeout=args.timeout, retries=args.retries)
    except PermissionError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"IMAP connection failed: {exc}", file=sys.stderr)
        return 1

    try:
        needs_write = bool(args.add_label or args.remove_label)
        mail.select('"[Gmail]/All Mail"', readonly=not needs_write)

        # Automatically exclude already-processed emails if label exclusion is not in query
        query = args.query
        if args.add_label and f"-label:{args.add_label}" not in query and f'-label:"{args.add_label}"' not in query:
            query = f'({query}) -label:"{args.add_label}"'

        print(f"Executing search: {query}")
        escaped_query = query.replace("\\", "\\\\").replace('"', '\\"')
        status, data = mail.uid("SEARCH", "X-GM-RAW", f'"{escaped_query}"')
        if status != "OK" or not data or not data[0]:
            print("No matching messages found.")
            return 0

        uids = data[0].split()
        total_found = len(uids)
        print(f"Found {total_found} matching messages.")

        if args.limit:
            uids = uids[-args.limit:]
            print(f"Bounded to latest {len(uids)} messages.")

        if args.dry_run:
            print("[DRY RUN] Skipping file download.")
            return 0

        args.out_dir.mkdir(parents=True, exist_ok=True)

        downloaded = 0
        skipped = 0
        sweep_started = time.monotonic()

        for idx, uid_bytes in enumerate(uids, start=1):
            if args.max_runtime_seconds > 0 and (time.monotonic() - sweep_started) >= args.max_runtime_seconds:
                print(
                    f"[TIMEOUT] Reached max runtime ({args.max_runtime_seconds}s) at {idx - 1}/{len(uids)} messages; stopping cleanly.",
                    file=sys.stderr,
                )
                break
            uid = uid_bytes.decode("ascii")

            # Check if this UID was already exported
            existing = list(args.out_dir.glob(f"*_{uid}.eml"))
            if existing:
                skipped += 1
                continue

            status, fetch_data = mail.uid("fetch", uid_bytes, "(RFC822)")
            if status != "OK" or not fetch_data:
                print(f"[{idx}/{len(uids)}] Failed to fetch UID {uid}", file=sys.stderr)
                continue

            raw_eml = None
            for part in fetch_data:
                if isinstance(part, tuple) and len(part) == 2:
                    raw_eml = part[1]
                    break

            if not raw_eml:
                continue

            msg = email.message_from_bytes(raw_eml)
            subject = sanitize(msg.get("Subject", "no_subject"))
            sender = sanitize(msg.get("From", "unknown_sender"))

            date_str = "00000000"
            date_header = msg.get("Date")
            if date_header:
                try:
                    dt = parsedate_to_datetime(date_header)
                    date_str = dt.strftime("%Y%m%d")
                except Exception:
                    pass

            filename = f"{date_str}_{sender}_{subject}_{uid}.eml"
            dest_path = args.out_dir / filename
            tmp_path = args.out_dir / f".{filename}.tmp"

            tmp_path.write_bytes(raw_eml)
            tmp_path.replace(dest_path)
            downloaded += 1

            if args.add_label:
                lbl_status, _ = mail.uid("STORE", uid_bytes, "+X-GM-LABELS", f'("{args.add_label}")')
                if lbl_status != "OK":
                    print(f"[{idx}/{len(uids)}] Warning: failed to add label '{args.add_label}' to UID {uid}", file=sys.stderr)
            if args.remove_label:
                lbl_status, _ = mail.uid("STORE", uid_bytes, "-X-GM-LABELS", f'("{args.remove_label}")')
                if lbl_status != "OK":
                    print(f"[{idx}/{len(uids)}] Warning: failed to remove label '{args.remove_label}' from UID {uid}", file=sys.stderr)

            print(f"[{idx}/{len(uids)}] Saved: {filename}")

        print("\nSweep Complete:")
        print(f"  Total matched:     {total_found}")
        print(f"  Newly downloaded:  {downloaded}")
        print(f"  Already existed:   {skipped}")
        print(f"  Output directory:  {args.out_dir.resolve()}")
        if args.add_label:
            print(f"  Added label:       {args.add_label}")
        if args.remove_label:
            print(f"  Removed label:     {args.remove_label}")
        return 0

    finally:
        try:
            mail.logout()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
