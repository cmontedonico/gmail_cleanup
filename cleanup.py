#!/usr/bin/env python3
"""Gmail cleanup engine - processes rules from config.yaml."""

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

from auth import get_gmail_service

SCRIPT_DIR = Path(__file__).parent
CONFIG_PATH = SCRIPT_DIR / "config.yaml"
LOGS_DIR = SCRIPT_DIR / "logs"


def load_config():
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


def search_messages(service, query, max_results=500):
    """Search Gmail with a query string. Returns list of message metadata."""
    messages = []
    response = service.users().messages().list(
        userId="me", q=query, maxResults=min(max_results, 500)
    ).execute()
    messages.extend(response.get("messages", []))

    while "nextPageToken" in response and len(messages) < max_results:
        response = service.users().messages().list(
            userId="me",
            q=query,
            pageToken=response["nextPageToken"],
            maxResults=min(max_results - len(messages), 500),
        ).execute()
        messages.extend(response.get("messages", []))

    return messages


def get_message_headers(service, msg_id):
    """Fetch subject and from headers for a message."""
    msg = service.users().messages().get(
        userId="me", id=msg_id, format="metadata",
        metadataHeaders=["Subject", "From", "Date"]
    ).execute()
    headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
    return headers


def archive_messages(service, msg_ids, dry_run=False):
    """Remove INBOX label (archive) from messages."""
    if dry_run or not msg_ids:
        return
    # Batch modify for efficiency (max 1000 per call)
    for i in range(0, len(msg_ids), 1000):
        batch = msg_ids[i:i + 1000]
        service.users().messages().batchModify(
            userId="me",
            body={"ids": batch, "removeLabelIds": ["INBOX"]}
        ).execute()


def trash_messages(service, msg_ids, dry_run=False):
    """Move messages to trash."""
    if dry_run or not msg_ids:
        return
    for msg_id in msg_ids:
        service.users().messages().trash(userId="me", id=msg_id).execute()


def label_messages(service, msg_ids, label_name, dry_run=False):
    """Add a label to messages. Creates the label if it doesn't exist."""
    if dry_run or not msg_ids:
        return
    label_id = get_or_create_label(service, label_name)
    for i in range(0, len(msg_ids), 1000):
        batch = msg_ids[i:i + 1000]
        service.users().messages().batchModify(
            userId="me",
            body={"ids": batch, "addLabelIds": [label_id]}
        ).execute()


def get_or_create_label(service, label_name):
    """Get label ID by name, creating it if it doesn't exist."""
    labels = service.users().labels().list(userId="me").execute().get("labels", [])
    for label in labels:
        if label["name"].lower() == label_name.lower():
            return label["id"]
    # Create it
    result = service.users().labels().create(
        userId="me",
        body={"name": label_name, "labelListVisibility": "labelShow", "messageListVisibility": "show"}
    ).execute()
    return result["id"]


def mark_read_messages(service, msg_ids, dry_run=False):
    """Mark messages as read by removing UNREAD label."""
    if dry_run or not msg_ids:
        return
    for i in range(0, len(msg_ids), 1000):
        batch = msg_ids[i:i + 1000]
        service.users().messages().batchModify(
            userId="me",
            body={"ids": batch, "removeLabelIds": ["UNREAD"]}
        ).execute()


def apply_action(service, action, msg_ids, label_name=None, dry_run=False):
    """Apply an action to a list of message IDs."""
    if action == "archive":
        archive_messages(service, msg_ids, dry_run)
    elif action == "trash":
        trash_messages(service, msg_ids, dry_run)
    elif action == "mark_read":
        mark_read_messages(service, msg_ids, dry_run)
    elif action == "label" and label_name:
        label_messages(service, msg_ids, label_name, dry_run)


def process_newsletters(service, config, dry_run=False):
    """Process newsletter rules."""
    results = []
    newsletters = config.get("cleanup", {}).get("newsletters", [])

    for rule in newsletters:
        sender = rule["sender"]
        action = rule.get("action", "archive")
        query = f"from:{sender} is:unread"
        messages = search_messages(service, query)

        if messages:
            msg_ids = [m["id"] for m in messages]
            apply_action(service, action, msg_ids, dry_run=dry_run)
            results.append({
                "rule": f"newsletter:{sender}",
                "action": action,
                "count": len(msg_ids),
            })
            if dry_run:
                # Show sample subjects
                for m in messages[:3]:
                    headers = get_message_headers(service, m["id"])
                    print(f"  [DRY-RUN] Would {action}: {headers.get('Subject', '(no subject)')}")
                if len(messages) > 3:
                    print(f"  ... and {len(messages) - 3} more")

    return results


def process_promotions(service, config, dry_run=False):
    """Archive old promotions."""
    results = []
    promo_config = config.get("cleanup", {}).get("promotions", {})

    if not promo_config.get("enabled", False):
        return results

    days = promo_config.get("older_than_days", 3)
    query = f"category:promotions is:unread older_than:{days}d"
    messages = search_messages(service, query)

    if messages:
        msg_ids = [m["id"] for m in messages]
        archive_messages(service, msg_ids, dry_run)
        results.append({
            "rule": f"promotions older than {days}d",
            "action": "archive",
            "count": len(msg_ids),
        })
        if dry_run:
            for m in messages[:3]:
                headers = get_message_headers(service, m["id"])
                print(f"  [DRY-RUN] Would archive: {headers.get('Subject', '(no subject)')}")
            if len(messages) > 3:
                print(f"  ... and {len(messages) - 3} more")

    return results


def process_custom_rules(service, config, dry_run=False):
    """Process custom rules with optional subject regex matching."""
    results = []
    rules = config.get("cleanup", {}).get("custom_rules", [])

    for rule in rules:
        name = rule.get("name", "unnamed")
        sender = rule.get("sender", "")
        subject_regex = rule.get("subject_regex")
        older_than = rule.get("older_than_days")
        action = rule.get("action", "archive")
        label_name = rule.get("label")

        # Build Gmail query
        query_parts = []
        if sender:
            query_parts.append(f"from:{sender}")
        query_parts.append("is:unread")
        if older_than:
            query_parts.append(f"older_than:{older_than}d")

        query = " ".join(query_parts)
        messages = search_messages(service, query)

        # Apply client-side subject regex filter if specified
        if subject_regex and messages:
            pattern = re.compile(subject_regex, re.IGNORECASE)
            filtered = []
            for m in messages:
                headers = get_message_headers(service, m["id"])
                subject = headers.get("Subject", "")
                if pattern.search(subject):
                    filtered.append(m)
            messages = filtered

        if messages:
            msg_ids = [m["id"] for m in messages]
            apply_action(service, action, msg_ids, label_name, dry_run)
            results.append({
                "rule": name,
                "action": action,
                "count": len(msg_ids),
            })
            if dry_run:
                for m in messages[:3]:
                    headers = get_message_headers(service, m["id"])
                    print(f"  [DRY-RUN] Would {action}: {headers.get('Subject', '(no subject)')}")
                if len(messages) > 3:
                    print(f"  ... and {len(messages) - 3} more")

    return results


def run_cleanup(dry_run=False):
    """Run all cleanup rules and return a report."""
    config = load_config()
    service = get_gmail_service()

    print(f"{'[DRY-RUN] ' if dry_run else ''}Starting Gmail cleanup...")
    print("=" * 50)

    all_results = []

    print("\n-- Newsletters --")
    results = process_newsletters(service, config, dry_run)
    all_results.extend(results)
    if not results:
        print("  No matches")

    print("\n-- Promotions --")
    results = process_promotions(service, config, dry_run)
    all_results.extend(results)
    if not results:
        print("  No matches")

    print("\n-- Custom Rules --")
    results = process_custom_rules(service, config, dry_run)
    all_results.extend(results)
    if not results:
        print("  No matches")

    # Summary
    total = sum(r["count"] for r in all_results)
    print(f"\n{'=' * 50}")
    print(f"Total emails processed: {total}")
    for r in all_results:
        print(f"  {r['rule']}: {r['count']} ({r['action']})")

    # Save report
    LOGS_DIR.mkdir(exist_ok=True)
    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dry_run": dry_run,
        "total_processed": total,
        "results": all_results,
    }
    report_path = LOGS_DIR / f"cleanup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    with open(report_path, "w") as f:
        json.dump(report, f, indent=2)
    print(f"\nReport saved to {report_path}")

    return report


def mark_all_as_read(dry_run=False):
    """Mark ALL unread emails as read."""
    service = get_gmail_service()
    print("Searching for all unread emails...")
    messages = search_messages(service, "is:unread", max_results=5000)
    count = len(messages)
    print(f"Found {count} unread emails")

    if count == 0:
        print("Nothing to do!")
        return

    if dry_run:
        print(f"[DRY-RUN] Would mark {count} emails as read")
        return

    msg_ids = [m["id"] for m in messages]
    for i in range(0, len(msg_ids), 1000):
        batch = msg_ids[i:i + 1000]
        service.users().messages().batchModify(
            userId="me",
            body={"ids": batch, "removeLabelIds": ["UNREAD"]}
        ).execute()
        print(f"  Marked {min(i + 1000, len(msg_ids))}/{len(msg_ids)} as read")

    print(f"Done! {count} emails marked as read")


def main():
    parser = argparse.ArgumentParser(description="Gmail Cleanup Tool")
    parser.add_argument("--dry-run", action="store_true", help="Preview actions without executing")
    parser.add_argument("--clean-unread", action="store_true", help="Mark ALL unread emails as read")
    args = parser.parse_args()

    try:
        if args.clean_unread:
            mark_all_as_read(dry_run=args.dry_run)
        else:
            run_cleanup(dry_run=args.dry_run)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
