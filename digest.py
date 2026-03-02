#!/usr/bin/env python3
"""Gmail digest generator - fetches unread emails, categorizes, and sends HTML digest."""

import argparse
import base64
import json
import sys
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader

from auth import get_gmail_service

SCRIPT_DIR = Path(__file__).parent
CONFIG_PATH = SCRIPT_DIR / "config.yaml"
TEMPLATES_DIR = SCRIPT_DIR / "templates"
LOGS_DIR = SCRIPT_DIR / "logs"


def load_config():
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


def get_after_timestamp(hours):
    """Return Gmail-compatible 'after:' epoch timestamp."""
    dt = datetime.now(timezone.utc) - timedelta(hours=hours)
    return int(dt.timestamp())


def fetch_messages_for_query(service, query, after_ts, max_results=10):
    """Fetch messages matching a query, newer than after_ts."""
    full_query = f"{query} after:{after_ts}"
    messages = []

    response = service.users().messages().list(
        userId="me", q=full_query, maxResults=max_results
    ).execute()
    raw_messages = response.get("messages", [])

    for msg_ref in raw_messages[:max_results]:
        msg = service.users().messages().get(
            userId="me", id=msg_ref["id"], format="metadata",
            metadataHeaders=["Subject", "From", "Date"]
        ).execute()
        headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
        snippet = msg.get("snippet", "")
        messages.append({
            "id": msg["id"],
            "subject": headers.get("Subject", "(no subject)"),
            "from": headers.get("From", "unknown"),
            "date": headers.get("Date", ""),
            "snippet": snippet,
        })

    return messages


def fetch_all_categories(service, config):
    """Fetch emails for each category defined in config."""
    digest_config = config.get("digest", {})
    lookback_hours = digest_config.get("lookback_hours", 24)
    max_per_category = digest_config.get("max_per_category", 10)
    categories = digest_config.get("categories", [])

    after_ts = get_after_timestamp(lookback_hours)
    seen_ids = set()
    results = []

    for cat in categories:
        messages = fetch_messages_for_query(
            service, cat["query"], after_ts, max_per_category * 2
        )
        # Deduplicate across categories
        unique = []
        for m in messages:
            if m["id"] not in seen_ids:
                seen_ids.add(m["id"])
                unique.append(m)
            if len(unique) >= max_per_category:
                break

        results.append({
            "name": cat["name"],
            "icon": cat.get("icon", "*"),
            "emails": unique,
            "count": len(unique),
        })

    return results


def get_latest_cleanup_report():
    """Load the most recent cleanup report, if any."""
    LOGS_DIR.mkdir(exist_ok=True)
    reports = sorted(LOGS_DIR.glob("cleanup_*.json"), reverse=True)
    if not reports:
        return None

    # Only include if it's from today
    latest = reports[0]
    with open(latest) as f:
        report = json.load(f)

    report_time = datetime.fromisoformat(report["timestamp"])
    if (datetime.now(timezone.utc) - report_time).total_seconds() < 86400:
        return report
    return None


def render_digest(categories, cleanup_report, config):
    """Render the digest HTML using Jinja2."""
    env = Environment(loader=FileSystemLoader(TEMPLATES_DIR), autoescape=True)
    template = env.get_template("digest.html")

    total_emails = sum(c["count"] for c in categories)

    return template.render(
        categories=categories,
        cleanup_report=cleanup_report,
        total_emails=total_emails,
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
        lookback_hours=config.get("digest", {}).get("lookback_hours", 24),
    )


def send_digest(service, html_content, recipient, config):
    """Send the digest as an HTML email."""
    subject_prefix = config.get("digest", {}).get("subject_prefix", "Daily Digest")
    date_str = datetime.now().strftime("%b %d, %Y")
    subject = f"{subject_prefix} - {date_str}"

    message = MIMEMultipart("alternative")
    message["To"] = recipient
    message["Subject"] = subject

    # Plain text fallback
    plain = "Your daily email digest is available. View this email in HTML mode."
    message.attach(MIMEText(plain, "plain"))
    message.attach(MIMEText(html_content, "html"))

    raw = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")
    service.users().messages().send(
        userId="me", body={"raw": raw}
    ).execute()

    print(f"Digest sent to {recipient}")


def run_digest(no_send=False, output_path=None):
    """Generate and optionally send the daily digest."""
    config = load_config()
    service = get_gmail_service()
    recipient = config.get("email", "")

    if not recipient and not no_send:
        print("Error: 'email' not set in config.yaml", file=sys.stderr)
        sys.exit(1)

    print("Fetching emails for digest...")
    categories = fetch_all_categories(service, config)

    total = sum(c["count"] for c in categories)
    print(f"Found {total} emails across {len(categories)} categories")
    for cat in categories:
        print(f"  {cat['name']}: {cat['count']}")

    cleanup_report = get_latest_cleanup_report()
    if cleanup_report:
        print(f"Including cleanup report ({cleanup_report['total_processed']} emails processed)")

    html = render_digest(categories, cleanup_report, config)

    if output_path:
        Path(output_path).write_text(html)
        print(f"Digest saved to {output_path}")

    if not no_send:
        send_digest(service, html, recipient, config)

    return html


def main():
    parser = argparse.ArgumentParser(description="Gmail Digest Generator")
    parser.add_argument("--no-send", action="store_true", help="Don't send the email")
    parser.add_argument("--output", type=str, help="Save HTML to file")
    args = parser.parse_args()

    if args.no_send and not args.output:
        args.output = "/tmp/gmail-digest-preview.html"

    try:
        run_digest(no_send=args.no_send, output_path=args.output)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
