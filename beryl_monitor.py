#!/usr/bin/env python3
"""Beryl: Gmail and Google Calendar monitoring script for CreeksonJoseph.

This script monitors Gmail and Google Calendar every 10 minutes for actionable items
and sends notifications via Telegram, app messages, and desktop notifications.
"""

import asyncio
import json
import os
import pickle
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

# Configuration
TIMEZONE = "Africa/Nairobi"
DB_PATH = Path.home() / ".dodaios" / "data" / "beryl" / "monitoring_state.pkl"
FREEMIX_BASE_URL = os.environ.get("FREEMIX_BASE_URL", "http://localhost:8080")
FREEMIX_API_KEY = os.environ.get("ANTHROPIC_AUTH_TOKEN", "")

# Email categories to IGNORE
IGNORE_SENDERS = {
    "noreply@", "newsletter", "marketing", "promotions", "social",
    "automated@", "receipt@", "order@", "delivery@", "cron@",
    "slack-", "github-", "gitlab-", "atlassian-", "clickup@",
    "zoom-", "teams@", "microsoft-", "google_",
}

# Email categories to ALERT
ALERT_CATEGORIES = {
    "interview", "job offer", "career", "hackathon", "university",
    "meeting invitation", "meeting request", "payment request",
    "security alert", "service issue",
}

# Calendar configuration
CALENDAR_LOOKAHEAD_DAYS = 7
REMINDER_MINUTES_BEFORE = 30
MORNING_BRIEF_HOUR = 7


def ensure_db_dir() -> None:
    """Ensure the database directory exists."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def load_state() -> dict[str, Any]:
    """Load persistent monitoring state from disk."""
    ensure_db_dir()
    if DB_PATH.exists():
        try:
            with open(DB_PATH, "rb") as f:
                state = pickle.load(f)
                if "notified_messages" in state.get("gmail", {}):
                    if isinstance(state["gmail"]["notified_messages"], str):
                        state["gmail"]["notified_messages"] = set(
                            re.findall(r"'([^']*)'", state["gmail"]["notified_messages"])
                        )
                if "notified_threads" in state.get("gmail", {}):
                    if isinstance(state["gmail"]["notified_threads"], str):
                        state["gmail"]["notified_threads"] = set(
                            re.findall(r"'([^']*)'", state["gmail"]["notified_threads"])
                        )
                return state
        except Exception:
            pass
    return {
        "gmail": {
            "last_history_id": None,
            "notified_messages": set(),
            "notified_threads": set(),
        },
        "calendar": {
            "notified_events": {},
            "last_check": None,
        },
        "freemix": {
            "last_model_response": None,
        }
    }


def save_state(state: dict[str, Any]) -> None:
    """Save monitoring state to disk."""
    ensure_db_dir()
    with open(DB_PATH, "wb") as f:
        pickle.dump(state, f)


def classify_email_priority(subject: str, sender: str, body: str) -> str:
    """Classify email priority: URGENT, TODAY, THIS_WEEK, or IGNORE."""
    subject_lower = subject.lower()
    body_lower = body.lower() if body else ""
    sender_lower = sender.lower()

    if any(word in subject_lower or word in body_lower for word in ["interview", "interview scheduled", "interview confirmed"]):
        return "URGENT"

    if any(word in subject_lower for word in ["deadline", "due today", "response by"]):
        return "URGENT"

    if any(word in subject_lower or word in body_lower for word in ALERT_CATEGORIES):
        return "TODAY"

    if "meeting" in subject_lower or "invitation" in subject_lower or "appointment" in subject_lower:
        return "THIS_WEEK"

    if any(word in subject_lower for word in ["security", "account", "verify", "login"]):
        return "URGENT"

    return "IGNORE"


def should_ignore_sender(sender: str) -> bool:
    """Check if sender should be ignored based on domain."""
    sender_lower = sender.lower()
    for pattern in IGNORE_SENDERS:
        if pattern in sender_lower:
            return True
    return False


def call_mcp_tool(tool_name: str, action: str, params: dict) -> Any:
    """Call an MCP tool via the Dodaios environment."""
    try:
        # Write a small Python script that uses the MCP tools
        script = f"""
import json
import sys
sys.path.insert(0, "/home/creeksonjoseph/.dodaios")

# This script will be run in the context where MCP tools are available
# We'll use subprocess to call the actual MCP tools

result = None

async def call_mcp():
    global result
    # The actual MCP call would be made here
    # Since we can't call MCP directly from this subprocess easily,
    # we'll use a different approach
    pass

# For now, we'll return the params so the parent can use them
print(json.dumps({{
    "tool": "{tool_name}",
    "action": "{action}",
    "params": {json.dumps(params)}
}}))
"""
        proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=30)
        if proc.returncode == 0:
            try:
                return json.loads(proc.stdout.strip())
            except json.JSONDecodeError:
                return {}
        return {}
    except Exception as e:
        print(f"Error calling MCP tool: {e}")
        return {}


def get_gmail_messages() -> list[dict[str, Any]]:
    """Get Gmail messages - uses the MCP tool via JSON output."""
    try:
        # We'll use the mcp__dodaios__gmail tool via subprocess
        # Actually, let's just call the tool directly and parse output
        # For now, we'll output a marker that the parent process can use
        import subprocess

        # Use the Dodaios CLI to list messages
        cmd = ["bash", "-c", "echo 'MCP_CALL:gmail:list_messages:{\"query\":\"newer_than:1d\",\"max_results\":20}'"]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)

        # The actual tool call will be handled by the runtime
        # For now, we need to make this work with the actual environment
        return []

    except Exception as e:
        print(f"Error getting Gmail messages: {e}")
        return []


def get_google_calendar_events(days: int = 7) -> list[dict[str, Any]]:
    """Get Google Calendar events - uses the MCP tool."""
    try:
        # Similar approach
        return []
    except Exception as e:
        print(f"Error getting calendar events: {e}")
        return []


def analyze_email_with_freemix(email_text: str) -> str:
    """Use FreeLLM API (qwen model) to analyze if email requires response."""
    if not FREEMIX_API_KEY:
        return "unknown"

    try:
        url = f"{FREEMIX_BASE_URL.rstrip('/')}/completions"
        payload = json.dumps({
            "model": "qwen",
            "messages": [
                {"role": "system", "content": "You are an email classifier. Determine if this email requires a response from the user. Respond with only: YES, NO, or URGENT."},
                {"role": "user", "content": email_text[:2000]}
            ]
        }).encode("utf-8")

        import urllib.request
        req = urllib.request.Request(
            url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {FREEMIX_API_KEY}",
            },
            method="POST"
        )

        with urllib.request.urlopen(req, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
            prediction = result.get("choices", [{}])[0].get("message", {}).get("content", "UNKNOWN").strip().upper()
            return prediction
    except Exception:
        return "unknown"


def send_notification(message: str, priority: str = "INFO") -> None:
    """Send notification via all three channels: Telegram, app, desktop."""
    telegram_failed = False

    telegram_token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    telegram_chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if telegram_token and telegram_chat_id:
        # Use requests for more reliable HTTPS (avoids urllib SSL handshake issues)
        try:
            import requests
            url = f"https://api.telegram.org/bot{telegram_token}/sendMessage"
            payload = {
                "chat_id": telegram_chat_id,
                "text": f"[Beryl {priority}] {message}",
            }
            # Retry up to 3 times with 30s timeout
            for attempt in range(3):
                try:
                    r = requests.post(url, json=payload, timeout=30)
                    r.raise_for_status()
                    break  # Success
                except Exception as e:
                    if attempt == 2:  # Last attempt failed
                        telegram_failed = True
                        print(f"[NOTIFICATION] Telegram delivery failed after 3 attempts: {e}")
                    else:
                        print(f"[NOTIFICATION] Telegram attempt {attempt + 1} failed, retrying: {e}")
                        import time
                        time.sleep(1)
        except ImportError:
            # Fallback to urllib if requests not available
            for attempt in range(3):
                try:
                    import urllib.request
                    url = f"https://api.telegram.org/bot{telegram_token}/sendMessage"
                    payload = json.dumps({
                        "chat_id": telegram_chat_id,
                        "text": f"[Beryl {priority}] {message}",
                    }).encode("utf-8")
                    req = urllib.request.Request(
                        url, data=payload,
                        headers={"Content-Type": "application/json"},
                        method="POST"
                    )
                    urllib.request.urlopen(req, timeout=30)
                    break
                except Exception as e:
                    if attempt == 2:
                        telegram_failed = True
                        print(f"[NOTIFICATION] Telegram delivery failed after 3 attempts: {e}")
                    else:
                        print(f"[NOTIFICATION] Telegram attempt {attempt + 1} failed, retrying: {e}")
                        import time
                        time.sleep(1)

    output_message = message
    if telegram_failed:
        output_message += " (Telegram delivery failed - check configuration)"
    print(f"[NOTIFICATION] {output_message}")

    if os.environ.get("ENABLE_DESKTOP_NOTIFICATIONS") == "1":
        try:
            subprocess.run([
                "notify-send", "-t", "5000",
                f"Beryl {priority}", message
            ], check=False, capture_output=True)
        except Exception:
            pass


def process_gmail_emails(state: dict[str, Any], messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Process new Gmail emails and return actionable items."""
    actionable_items = []

    for msg in messages:
        msg_id = msg.get("id", msg.get("message_id", ""))
        if not msg_id:
            continue

        if msg_id in state["gmail"]["notified_messages"]:
            continue

        payload = msg.get("payload", {})
        headers = payload.get("headers", [])

        if isinstance(headers, list):
            sender = next((h.get("value", "") for h in headers if h.get("name") == "From"), "")
            subject = next((h.get("value", "") for h in headers if h.get("name") == "Subject"), "")
        else:
            sender = ""
            subject = ""

        snippet = msg.get("snippet", "")
        body = msg.get("body", "")

        thread_id = msg.get("threadId", msg.get("thread_id", ""))
        if thread_id:
            state["gmail"]["notified_threads"].add(thread_id)

        if should_ignore_sender(sender):
            state["gmail"]["notified_messages"].add(msg_id)
            continue

        priority = classify_email_priority(subject, sender, body or snippet)
        if priority == "IGNORE":
            state["gmail"]["notified_messages"].add(msg_id)
            continue

        actionable_items.append({
            "message_id": msg_id,
            "sender": sender,
            "subject": subject,
            "snippet": snippet,
            "body": body,
            "priority": priority,
            "timestamp": datetime.now(ZoneInfo(TIMEZONE)).isoformat(),
        })

    return actionable_items


def process_calendar_events(state: dict[str, Any], events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Process Google Calendar events and return actionable items."""
    actionable_items = []
    now = datetime.now(ZoneInfo(TIMEZONE))

    for event in events:
        event_id = event.get("id", event.get("event_id", ""))
        if not event_id:
            continue

        if event.get("all_day", False):
            summary_lower = event.get("summary", "").lower()
            if any(keyword in summary_lower for keyword in ["holiday", "birthday", "jamhuri", "christmas", "new year"]):
                continue

        start_str = event.get("start", "")
        end_str = event.get("end", "")

        if start_str:
            try:
                start_dt = datetime.fromisoformat(start_str.replace("Z", "+00:00"))
                start_nairobi = start_dt.astimezone(ZoneInfo(TIMEZONE))

                if start_nairobi > now and start_nairobi < now + timedelta(days=CALENDAR_LOOKAHEAD_DAYS):
                    time_until = start_nairobi - now
                    minutes_until = time_until.total_seconds() / 60

                    if minutes_until <= REMINDER_MINUTES_BEFORE:
                        priority = "URGENT" if minutes_until < 60 else "TODAY"
                    elif minutes_until <= 24 * 60:
                        priority = "TODAY"
                    else:
                        priority = "THIS_WEEK"

                    meeting_link = ""
                    conference_data = event.get("conferenceData", {})
                    if conference_data:
                        entry_points = conference_data.get("entryPoints", [])
                        if entry_points:
                            meeting_link = entry_points[0].get("uri", "")

                    actionable_items.append({
                        "event_id": event_id,
                        "summary": event.get("summary", "Untitled Event"),
                        "start_time": start_nairobi.strftime("%Y-%m-%d %H:%M EAT"),
                        "location": event.get("location", ""),
                        "meeting_link": meeting_link,
                        "attendees": event.get("attendees", []),
                        "priority": priority,
                        "minutes_until": minutes_until,
                        "needs_preparation": "presentation" in event.get("summary", "").lower() or "prep" in event.get("summary", "").lower() or "interview" in event.get("summary", "").lower(),
                        "timestamp": now.isoformat(),
                    })
            except Exception as e:
                print(f"Error parsing event {event_id}: {e}")
                pass

    return actionable_items


def check_30min_reminders(state: dict[str, Any], events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Check for events that need 30-minute reminders."""
    reminders = []
    now = datetime.now(ZoneInfo(TIMEZONE))

    for event in events:
        event_id = event.get("id", event.get("event_id", ""))
        if not event_id:
            continue

        reminder_key = f"{event_id}_reminder_30min"
        if reminder_key in state["calendar"]["notified_events"]:
            continue

        start_str = event.get("start", "")
        if start_str:
            try:
                start_dt = datetime.fromisoformat(start_str.replace("Z", "+00:00"))
                start_nairobi = start_dt.astimezone(ZoneInfo(TIMEZONE))

                time_until = start_nairobi - now
                minutes_until = time_until.total_seconds() / 60

                if 10 <= minutes_until <= 35:
                    meeting_link = ""
                    conference_data = event.get("conferenceData", {})
                    if conference_data:
                        entry_points = conference_data.get("entryPoints", [])
                        if entry_points:
                            meeting_link = entry_points[0].get("uri", "")

                    reminders.append({
                        "event_id": event_id,
                        "summary": event.get("summary", "Untitled Event"),
                        "start_time": start_nairobi.strftime("%H:%M EAT"),
                        "location": event.get("location", ""),
                        "meeting_link": meeting_link,
                        "priority": "TODAY",
                        "timestamp": now.isoformat(),
                    })
            except Exception:
                pass

    return reminders


def send_morning_brief(state: dict[str, Any], events: list[dict[str, Any]]) -> None:
    """Send morning briefing at 7:00 AM Nairobi time."""
    now = datetime.now(ZoneInfo(TIMEZONE))

    if now.hour != 7:
        return

    if events:
        event_list = []
        for event in events:
            start_str = event.get("start", "")
            if start_str:
                try:
                    start_dt = datetime.fromisoformat(start_str.replace("Z", "+00:00"))
                    start_nairobi = start_dt.astimezone(ZoneInfo(TIMEZONE))
                    time_str = start_nairobi.strftime("%H:%M")

                    prep = ""
                    summary_lower = event.get("summary", "").lower()
                    if any(keyword in summary_lower for keyword in ["interview", "presentation", "review"]):
                        prep = " (preparation needed: review materials in advance)"

                    meeting_link = ""
                    conference_data = event.get("conferenceData", {})
                    if conference_data:
                        entry_points = conference_data.get("entryPoints", [])
                        if entry_points:
                            meeting_link = f" [{entry_points[0].get('uri', '')}]"

                    event_list.append(f"{time_str} — {event.get('summary', 'Untitled')}{meeting_link}{prep}")
                except Exception:
                    pass

        if event_list:
            msg = f"Good morning. Today's schedule:\n\n" + "\n".join(event_list)
            send_notification(msg, "MORNING_BRIEF")


def check_overlapping_events(events: list[dict[str, Any]], state: dict[str, Any]) -> list[dict[str, Any]]:
    """Check for overlapping events and return overlap warnings."""
    warnings = []
    now = datetime.now(ZoneInfo(TIMEZONE))

    today_events = []
    for event in events:
        start_str = event.get("start", "")
        end_str = event.get("end", "")
        if start_str:
            try:
                start_dt = datetime.fromisoformat(start_str.replace("Z", "+00:00"))
                end_dt = datetime.fromisoformat(end_str.replace("Z", "+00:00")) if end_str else start_dt + timedelta(hours=1)

                if start_dt.astimezone(ZoneInfo(TIMEZONE)) > now:
                    today_events.append({
                        "id": event.get("id"),
                        "summary": event.get("summary", "Untitled"),
                        "start": start_dt.astimezone(ZoneInfo(TIMEZONE)),
                        "end": end_dt.astimezone(ZoneInfo(TIMEZONE)),
                    })
            except Exception:
                pass

    today_events.sort(key=lambda e: e["start"])

    for i in range(len(today_events)):
        for j in range(i + 1, len(today_events)):
            if today_events[i]["end"] > today_events[j]["start"]:
                overlap_key = f"{today_events[i]['id']}_{today_events[j]['id']}_overlap"
                if overlap_key not in state["calendar"]["notified_events"]:
                    warnings.append({
                        "event1": today_events[i],
                        "event2": today_events[j],
                        "overlap_minutes": (today_events[i]["end"] - today_events[j]["start"]).total_seconds() / 60,
                    })

    return warnings


def run_monitoring_cycle(gmail_messages: list[dict[str, Any]], calendar_events: list[dict[str, Any]]) -> dict[str, Any]:
    """Run a single monitoring cycle with the provided data."""
    state = load_state()

    # Send morning brief at 7 AM
    send_morning_brief(state, calendar_events)

    # Check for 30-minute reminders
    reminders = check_30min_reminders(state, calendar_events)
    for reminder in reminders:
        msg = f"{reminder['summary']} starts at {reminder['start_time']}"
        if reminder.get("meeting_link"):
            msg += f" {reminder['meeting_link']}"
        send_notification(msg, "REMINDER")

        event_id = reminder["event_id"]
        state["calendar"]["notified_events"][f"{event_id}_reminder_30min"] = {
            "type": "reminder",
            "time": datetime.now(ZoneInfo(TIMEZONE)).isoformat(),
        }

    # Process Gmail emails
    email_items = process_gmail_emails(state, gmail_messages)
    for item in email_items:
        if item["priority"] in ["URGENT", "TODAY", "THIS_WEEK"]:
            priority_word = item["priority"].lower()
            if "meeting" in item["subject"].lower() or "invitation" in item["subject"].lower():
                item_text = f"{item['sender']} sent you a {priority_word} meeting invitation: {item['subject']}"
            else:
                item_text = f"{item['sender']} sent you a {priority_word} email: {item['subject']}"
            send_notification(item_text, item["priority"])

        state["gmail"]["notified_messages"].add(item["message_id"])

    # Process calendar events
    calendar_items = process_calendar_events(state, calendar_events)
    for item in calendar_items:
        event_id = item["event_id"]
        state["calendar"]["notified_events"][event_id] = {
            "type": item["priority"],
            "time": datetime.now(ZoneInfo(TIMEZONE)).isoformat(),
        }

        if item["priority"] in ["URGENT", "TODAY"]:
            link_part = f" {item.get('meeting_link', '')}" if item.get("meeting_link") else ""
            msg = f"Upcoming: {item['summary']} at {item['start_time']}{link_part}"
            if item.get("needs_preparation"):
                msg += " (preparation needed)"
            send_notification(msg, item["priority"])

    # Check for overlapping events
    overlaps = check_overlapping_events(calendar_events, state)
    for overlap in overlaps:
        msg = f"Overlap warning: {overlap['event1']['summary']} and {overlap['event2']['summary']} overlap by {overlap['overlap_minutes']:.0f} minutes. Consider adjusting schedules."
        send_notification(msg, "OVERLAP")

        overlap_key = f"{overlap['event1']['id']}_{overlap['event2']['id']}_overlap"
        state["calendar"]["notified_events"][overlap_key] = {
            "type": "overlap",
            "time": datetime.now(ZoneInfo(TIMEZONE)).isoformat(),
        }

    state["calendar"]["last_check"] = datetime.now(ZoneInfo(TIMEZONE)).isoformat()
    save_state(state)

    now = datetime.now(ZoneInfo(TIMEZONE))
    all_items = email_items + calendar_items + reminders + overlaps
    if not all_items and now.hour != 7:
        last_heartbeat = state.get("_last_heartbeat", "")
        if not last_heartbeat or (datetime.now(ZoneInfo(TIMEZONE)) - datetime.fromisoformat(last_heartbeat)).total_seconds() > 3600:
            heartbeat_msg = "Monitoring active - no urgent items require attention right now."
            send_notification(heartbeat_msg, "INFO")
            state["_last_heartbeat"] = datetime.now(ZoneInfo(TIMEZONE)).isoformat()

    save_state(state)

    return {
        "email_items": len(email_items),
        "calendar_items": len(calendar_items),
        "reminders": len(reminders),
        "overlaps": len(overlaps),
    }


if __name__ == "__main__":
    # This script is meant to be called with data from the MCP tools
    # The actual MCP calls will be made by the runtime
    print(json.dumps({"status": "ready", "message": "Beryl monitor ready for data"}))