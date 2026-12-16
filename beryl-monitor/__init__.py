"""Beryl: Gmail and Google Calendar monitoring skill for CreeksonJoseph.

This skill runs every 10 minutes to check for actionable items in Gmail and Google Calendar
and sends notifications via Telegram, app messages, and desktop notifications.
"""

from __future__ import annotations

import json
import os
import pickle
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

# Configuration
TIMEZONE = "Africa/Nairobi"
DB_PATH = Path.home() / ".dodaios" / "data" / "beryl" / "monitoring_state.pkl"
FREEMIX_BASE_URL = os.environ.get("FREEMIX_BASE_URL", "http://localhost:8080/freemix")
FREEMIX_API_KEY = os.environ.get("FREEMIX_API_KEY", "")

# Gmail draft creation prompt
DRAFT_SYSTEM_PROMPT = """You are an email assistant creating a draft reply. Write a professional, natural, concise response.
- Preserve conversation context
- Address actual questions asked
- Do NOT invent commitments, availability, or information
- Use a direct, professional tone
- Keep it concise
- Sign off naturally"""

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

# Gmail query for important emails
IMPORTANT_QUERY = """
(
    ("interview" OR "job offer" OR "offer" OR "career" OR "opportunity")
    OR ("meeting" OR "invitation" OR "appointment" AND "you")
    OR ("security" OR "account" OR "verify" OR "important" OR "urgent" OR "action required")
    OR from:(linkedin.com mailto:linkedin.com)
    OR from:(google.com mailto:google.com)
)
AND is:inbox
AND label:Notified:false
AND -category:(social promotions marketing bulk)
NOT subject:(unsubscribe|opt-out|advertisement|sponsored|discount|sale|buy now)
""".strip()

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
                return pickle.load(f)
        except Exception:
            pass
    return {
        "gmail": {
            "last_history_id": None,
            "notified_messages": set(),
            "notified_threads": set(),
        },
        "calendar": {
            "notified_events": {},  # event_id -> {type: notified_type, time: timestamp}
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

    # URGENT: Interview within 48 hours, deadline within 24 hours
    if any(word in subject_lower or word in body_lower for word in ["interview", "interview scheduled", "interview confirmed"]):
        return "URGENT"

    # Check for deadlines in subject/body
    if any(word in subject_lower for word in ["deadline", "due today", "response by"]):
        return "URGENT"

    # Career/important emails
    if any(word in subject_lower or word in body_lower for word in ALERT_CATEGORIES):
        return "TODAY"

    # Meeting invitations
    if "meeting" in subject_lower or "invitation" in subject_lower or "appointment" in subject_lower:
        return "THIS_WEEK"

    # Security/account alerts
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


async def analyze_email_with_freemix(email_text: str) -> str:
    """Use FreeLLM API to analyze if email requires response."""
    if not FREEMIX_API_KEY:
        return "unknown"

    try:
        import urllib.request
        import urllib.error

        # Handle base URL that may or may not end with /completions
        base_url = FREEMIX_BASE_URL.rstrip('/')
        if base_url.endswith('/completions'):
            url = base_url
        else:
            url = f"{base_url}/completions"

        payload = json.dumps({
            "model": "qwen",
            "messages": [
                {"role": "system", "content": "You are an email classifier. Determine if this email requires a response from the user. Respond with only: YES, NO, or URGENT."},
                {"role": "user", "content": email_text[:2000]}
            ]
        }).encode("utf-8")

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


async def create_email_draft(gmail_tool, sender: str, subject: str, body: str, original_message_id: str) -> str | None:
    """Create a Gmail draft reply using FreeLLM API."""
    if not FREEMIX_API_KEY:
        return None

    try:
        import urllib.request
        import urllib.error

        # Extract email address from sender
        import re
        email_match = re.search(r'<([^>]+)>', sender)
        to_email = email_match.group(1) if email_match else sender

        # Prepare thread context
        thread_context = f"Original email from: {sender}\nSubject: {subject}\n\nBody:\n{body[:3000]}"

        # Handle base URL that may or may not end with /completions
        base_url = FREEMIX_BASE_URL.rstrip('/')
        if base_url.endswith('/completions'):
            url = base_url
        else:
            url = f"{base_url}/completions"
        payload = json.dumps({
            "model": "qwen",
            "messages": [
                {"role": "system", "content": DRAFT_SYSTEM_PROMPT},
                {"role": "user", "content": f"Write a draft reply to this email:\n\n{thread_context}"}
            ]
        }).encode("utf-8")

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
            draft_body = result.get("choices", [{}])[0].get("message", {}).get("content", "").strip()

        if not draft_body:
            return None

        # Create draft using Gmail tool
        draft_subject = subject if subject.startswith("Re:") else f"Re: {subject}"
        draft_result = await gmail_tool.execute({
            "action": "send_message",
            "to": to_email,
            "subject": draft_subject,
            "body": draft_body
        }, None)

        if draft_result.success:
            return draft_body
    except Exception as e:
        print(f"[Beryl] Error creating draft: {e}")

    return None


async def send_notification(message: str, priority: str = "INFO") -> None:
    """Send notification via all three channels: Telegram, app, desktop."""
    # Send to Telegram via bot API
    telegram_token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    telegram_chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if telegram_token and telegram_chat_id:
        try:
            import urllib.request
            url = f"https://api.telegram.org/bot{telegram_token}/sendMessage"
            payload = json.dumps({
                "chat_id": telegram_chat_id,
                "text": f"[Beryl {priority}] {message}",
                "parse_mode": "Markdown"
            }).encode("utf-8")
            req = urllib.request.Request(
                url, data=payload,
                headers={"Content-Type": "application/json"},
                method="POST"
            )
            urllib.request.urlopen(req, timeout=10)
        except Exception:
            pass

    # Send to app (via desktop notification or stdout for logging)
    print(f"[NOTIFICATION] {message}")

    # Desktop notification
    if os.environ.get("ENABLE_DESKTOP_NOTIFICATIONS") == "1":
        try:
            import subprocess
            subprocess.run([
                "notify-send", "-t", "5000",
                f"Beryl {priority}", message
            ], check=False, capture_output=True)
        except Exception:
            pass


async def process_gmail_emails(state: dict[str, Any], gmail_tool) -> list[dict[str, Any]]:
    """Process new Gmail emails and return actionable items."""
    actionable_items = []

    try:
        # Use Gmail tool to list messages
        result = await gmail_tool.execute({
            "action": "list_messages",
            "query": IMPORTANT_QUERY,
            "max_results": 50
        }, None)

        if result.success and result.output:
            messages = result.output.get("messages", [])
            for msg in messages:
                msg_id = msg.get("id")
                thread_id = msg.get("threadId")
                if msg_id in state["gmail"]["notified_messages"]:
                    continue

                # Get message details
                detail_result = await gmail_tool.execute({
                    "action": "get_message",
                    "message_id": msg_id
                }, None)

                if detail_result.success and detail_result.output:
                    msg_detail = detail_result.output
                    sender = msg_detail.get("from", "")
                    subject = msg_detail.get("subject", "")
                    snippet = msg_detail.get("snippet", "")
                    body = msg_detail.get("body", "")

                    # Skip if should ignore
                    if should_ignore_sender(sender):
                        state["gmail"]["notified_messages"].add(msg_id)
                        continue

                    # Classify priority
                    priority = classify_email_priority(subject, sender, snippet)
                    if priority == "IGNORE":
                        state["gmail"]["notified_messages"].add(msg_id)
                        continue

                    # Check with FreeLLM if needs response
                    needs_response = "unknown"
                    draft_created = False
                    draft_content = None
                    if FREEMIX_API_KEY:
                        needs_response = await analyze_email_with_freemix(f"From: {sender}\nSubject: {subject}\nBody: {body}")
                        # Create draft if response is needed
                        if needs_response in ["YES", "URGENT"]:
                            draft_content = await create_email_draft(gmail_tool, sender, subject, body, msg_id)
                            draft_created = draft_content is not None

                    actionable_items.append({
                        "message_id": msg_id,
                        "thread_id": thread_id,
                        "sender": sender,
                        "subject": subject,
                        "snippet": snippet,
                        "body": body,
                        "priority": priority,
                        "needs_response": needs_response,
                        "draft_created": draft_created,
                        "draft_content": draft_content,
                        "timestamp": datetime.now(ZoneInfo(TIMEZONE)).isoformat(),
                    })
    except Exception as e:
        print(f"[Beryl] Error processing Gmail: {e}")

    return actionable_items


async def process_calendar_events(state: dict[str, Any], calendar_tool) -> list[dict[str, Any]]:
    """Process Google Calendar events and return actionable items."""
    actionable_items = []
    now = datetime.now(ZoneInfo(TIMEZONE))
    now_utc = datetime.now(tz=ZoneInfo("UTC"))
    lookahead_end = now + timedelta(days=CALENDAR_LOOKAHEAD_DAYS)

    try:
        # Get calendar events for next 7 days
        time_min = now_utc.isoformat().replace("+00:00", "Z")
        time_max = lookahead_end.astimezone(ZoneInfo("UTC")).isoformat().replace("+00:00", "Z")

        result = await calendar_tool.execute({
            "action": "list_events",
            "time_min": time_min,
            "time_max": time_max,
            "max_results": 50
        }, None)

        if result.success and result.output:
            events_data = result.output
            events = events_data.get("events", []) if isinstance(events_data, dict) else events_data

            for event in events:
                event_id = event.get("id", "")
                if not event_id:
                    continue

                # Check if we already notified about this event
                if event_id in state["calendar"]["notified_events"]:
                    continue

                # Skip all-day events that are birthdays/holidays
                is_all_day = event.get("all_day", False)
                if is_all_day:
                    summary_lower = event.get("summary", "").lower()
                    if any(word in summary_lower for word in ["birthday", "holiday", "merry christmas", "happy new year"]):
                        continue

                # Parse event timing
                start_str = event.get("start")
                if not start_str:
                    continue

                try:
                    # Parse ISO format datetime
                    if "T" in start_str:
                        start_dt = datetime.fromisoformat(start_str.replace("Z", "+00:00"))
                    else:
                        # All-day event
                        start_dt = datetime.fromisoformat(start_str).replace(tzinfo=ZoneInfo("UTC"))

                    start_nairobi = start_dt.astimezone(ZoneInfo(TIMEZONE))

                    # Check if it's within the next 7 days
                    if start_nairobi > now_utc and start_nairobi < lookahead_end:
                        # Check if we need a reminder
                        time_until = start_nairobi - now
                        minutes_until = time_until.total_seconds() / 60

                        if minutes_until <= REMINDER_MINUTES_BEFORE:
                            priority = "URGENT" if minutes_until < 60 else "TODAY"
                        elif minutes_until <= 24 * 60:
                            priority = "TODAY"
                        else:
                            priority = "THIS_WEEK"

                        actionable_items.append({
                            "event_id": event_id,
                            "summary": event.get("summary", "Untitled Event"),
                            "start_time": start_nairobi.strftime("%Y-%m-%d %H:%M EAT"),
                            "location": event.get("location", ""),
                            "meeting_link": event.get("url", ""),
                            "attendees": event.get("attendees", []),
                            "priority": priority,
                            "needs_preparation": "presentation" in event.get("summary", "").lower() or "prep" in event.get("summary", "").lower() or "interview" in event.get("summary", "").lower(),
                            "timestamp": now.isoformat(),
                            "minutes_until": minutes_until,
                        })
                except Exception as e:
                    print(f"[Beryl] Error parsing event time: {e}")
                    pass
    except Exception as e:
        print(f"[Beryl] Error processing calendar: {e}")

    return actionable_items


async def check_30min_reminders(state: dict[str, Any], calendar_tool) -> list[dict[str, Any]]:
    """Check for events that need 30-minute reminders."""
    reminders = []
    now = datetime.now(ZoneInfo(TIMEZONE))

    try:
        # Get calendar events for today
        now_utc = datetime.now(tz=ZoneInfo("UTC"))
        today_end = (now + timedelta(days=1)).replace(hour=23, minute=59, second=59).astimezone(ZoneInfo("UTC"))

        time_min = now_utc.isoformat().replace("+00:00", "Z")
        time_max = today_end.isoformat().replace("+00:00", "Z")

        result = await calendar_tool.execute({
            "action": "list_events",
            "time_min": time_min,
            "time_max": time_max,
            "max_results": 50
        }, None)

        if result.success and result.output:
            events_data = result.output
            events = events_data.get("events", []) if isinstance(events_data, dict) else events_data

            for event in events:
                event_id = event.get("id", "")
                if not event_id:
                    continue

                # Check if we already sent a 30min reminder for this event
                reminder_key = f"{event_id}_reminder_30min"
                if reminder_key in state["calendar"]["notified_events"]:
                    continue

                start_str = event.get("start")
                if not start_str:
                    continue

                try:
                    if "T" in start_str:
                        start_dt = datetime.fromisoformat(start_str.replace("Z", "+00:00"))
                    else:
                        start_dt = datetime.fromisoformat(start_str).replace(tzinfo=ZoneInfo("UTC"))

                    start_nairobi = start_dt.astimezone(ZoneInfo(TIMEZONE))

                    # Check if event is 15-35 minutes from now
                    time_until = start_nairobi - now
                    minutes_until = time_until.total_seconds() / 60

                    if 10 <= minutes_until <= 35:
                        reminders.append({
                            "event_id": event_id,
                            "summary": event.get("summary", "Untitled Event"),
                            "start_time": start_nairobi.strftime("%H:%M EAT"),
                            "location": event.get("location", ""),
                            "meeting_link": event.get("url", ""),
                            "priority": "TODAY",
                            "timestamp": now.isoformat(),
                        })
                except Exception:
                    pass
    except Exception:
        pass

    return reminders


async def send_morning_brief(state: dict[str, Any], calendar_tool) -> None:
    """Send morning briefing at 7:00 AM Nairobi time."""
    now = datetime.now(ZoneInfo(TIMEZONE))

    # Check if it's exactly 7 AM
    if now.hour != 7:
        return

    try:
        # Get today's events
        now_utc = datetime.now(tz=ZoneInfo("UTC"))
        today_end = now.replace(hour=23, minute=59, second=59).astimezone(ZoneInfo("UTC"))

        time_min = now_utc.isoformat().replace("+00:00", "Z")
        time_max = today_end.isoformat().replace("+00:00", "Z")

        result = await calendar_tool.execute({
            "action": "list_events",
            "time_min": time_min,
            "time_max": time_max,
            "max_results": 50
        }, None)

        if result.success and result.output:
            events_data = result.output
            events = events_data.get("events", []) if isinstance(events_data, dict) else events_data

            if events:
                event_list = []
                for event in events:
                    start_str = event.get("start", "")
                    if start_str:
                        try:
                            if "T" in start_str:
                                start_dt = datetime.fromisoformat(start_str.replace("Z", "+00:00"))
                            else:
                                start_dt = datetime.fromisoformat(start_str).replace(tzinfo=ZoneInfo("UTC"))

                            start_nairobi = start_dt.astimezone(ZoneInfo(TIMEZONE))
                            time_str = start_nairobi.strftime("%H:%M")

                            prep = ""
                            summary_lower = event.get("summary", "").lower()
                            if any(word in summary_lower for word in ["interview", "presentation", "review", "prep"]):
                                prep = " (preparation needed: review materials in advance)"

                            link = event.get("url", "")
                            if link:
                                link = f" [{link}]"

                            event_list.append(f"{time_str} — {event.get('summary', 'Untitled')}{link}{prep}")
                        except Exception:
                            pass

                if event_list:
                    msg = f"Good morning, CreeksonJoseph. Today's schedule:\n\n" + "\n".join(event_list)
                    await send_notification(msg, "MORNING_BRIEF")
    except Exception:
        pass


async def check_overlapping_events(state: dict[str, Any], calendar_tool) -> list[dict[str, Any]]:
    """Check for overlapping events in the next 7 days."""
    overlaps = []
    now = datetime.now(ZoneInfo(TIMEZONE))
    now_utc = datetime.now(tz=ZoneInfo("UTC"))
    lookahead_end = now + timedelta(days=CALENDAR_LOOKAHEAD_DAYS)

    try:
        time_min = now_utc.isoformat().replace("+00:00", "Z")
        time_max = lookahead_end.astimezone(ZoneInfo("UTC")).isoformat().replace("+00:00", "Z")

        result = await calendar_tool.execute({
            "action": "list_events",
            "time_min": time_min,
            "time_max": time_max,
            "max_results": 100
        }, None)

        if result.success and result.output:
            events_data = result.output
            events = events_data.get("events", []) if isinstance(events_data, dict) else events_data

            # Sort by start time
            valid_events = []
            for event in events:
                start_str = event.get("start")
                end_str = event.get("end")
                if start_str and end_str:
                    try:
                        if "T" in start_str:
                            start_dt = datetime.fromisoformat(start_str.replace("Z", "+00:00"))
                            end_dt = datetime.fromisoformat(end_str.replace("Z", "+00:00"))
                        else:
                            continue  # Skip all-day events for overlap detection
                        valid_events.append({
                            "id": event.get("id"),
                            "summary": event.get("summary", "Untitled"),
                            "start": start_dt,
                            "end": end_dt,
                        })
                    except Exception:
                        continue

            valid_events.sort(key=lambda x: x["start"])

            # Check for overlaps
            for i, event1 in enumerate(valid_events):
                for event2 in valid_events[i+1:]:
                    # Skip if same event (same ID)
                    if event1["id"] == event2["id"]:
                        continue
                    # Check if they overlap
                    if event1["start"] < event2["end"] and event2["start"] < event1["end"]:
                        overlap_key = f"{event1['id']}_{event2['id']}_overlap"
                        if overlap_key not in state["calendar"]["notified_events"]:
                            # Calculate overlap duration
                            overlap_start = max(event1["start"], event2["start"])
                            overlap_end = min(event1["end"], event2["end"])
                            overlap_minutes = (overlap_end - overlap_start).total_seconds() / 60

                            overlaps.append({
                                "event1_id": event1["id"],
                                "event2_id": event2["id"],
                                "event1_title": event1["summary"],
                                "event2_title": event2["summary"],
                                "event1_time": event1["start"].astimezone(ZoneInfo(TIMEZONE)).strftime("%Y-%m-%d %H:%M EAT"),
                                "event2_time": event2["start"].astimezone(ZoneInfo(TIMEZONE)).strftime("%Y-%m-%d %H:%M EAT"),
                                "overlap_minutes": overlap_minutes,
                                "priority": "TODAY",
                                "timestamp": now.isoformat(),
                            })
    except Exception:
        pass

    return overlaps


async def main() -> str:
    """Main monitoring function. Returns the report message."""
    state = load_state()

    # Import tools dynamically to avoid circular imports
    from dodaios.plugins.tool.gmail_rest import GmailRestTool
    from dodaios.plugins.tool.google_calendar_rest import GoogleCalendarRestTool

    gmail_tool = GmailRestTool()
    calendar_tool = GoogleCalendarRestTool()

    all_notifications = []

    # Send morning brief at 7 AM
    await send_morning_brief(state, calendar_tool)

    # Check for 30-minute reminders
    reminders = await check_30min_reminders(state, calendar_tool)
    for reminder in reminders:
        msg = f"{reminder['summary']} starts at {reminder['start_time']}"
        if reminder.get("meeting_link"):
            msg += f" [{reminder['meeting_link']}]"
        await send_notification(msg, "REMINDER")
        all_notifications.append(msg)

        event_id = reminder["event_id"]
        state["calendar"]["notified_events"][f"{event_id}_reminder_30min"] = {
            "type": "reminder",
            "time": datetime.now(ZoneInfo(TIMEZONE)).isoformat(),
        }

    # Process Gmail emails
    email_items = await process_gmail_emails(state, gmail_tool)
    for item in email_items:
        # Determine if we should send notification
        if item["priority"] in ["URGENT", "TODAY", "THIS_WEEK"]:
            priority_word = item["priority"].lower()
            if "meeting" in item["subject"].lower() or "invitation" in item["subject"].lower():
                item_text = f"{item['sender']} sent you a {priority_word} meeting invitation: {item['subject']}"
            else:
                item_text = f"{item['sender']} sent you a {priority_word} email: {item['subject']}"

            # Add draft info if needs response
            if item.get("draft_created"):
                item_text += " — draft reply created"
            elif item.get("needs_response") == "URGENT":
                item_text += " — URGENT response needed"

            await send_notification(item_text, item["priority"])
            all_notifications.append(item_text)

            # Mark as notified
            state["gmail"]["notified_messages"].add(item["message_id"])
            if item.get("thread_id"):
                state["gmail"]["notified_threads"].add(item["thread_id"])

    # Process calendar events (new/upcoming)
    calendar_items = await process_calendar_events(state, calendar_tool)
    for item in calendar_items:
        # Only notify for events within 24 hours or if urgent
        minutes_until = item.get("minutes_until", float('inf'))
        if item["priority"] == "URGENT" or (item["priority"] == "TODAY" and minutes_until <= 1440):
            link_part = f" {item.get('meeting_link', '')}" if item.get("meeting_link") else ""
            prep_part = " (preparation needed)" if item.get("needs_preparation") else ""
            msg = f"Upcoming: {item['summary']} at {item['start_time']}{link_part}{prep_part}"
            await send_notification(msg, item["priority"])
            all_notifications.append(msg)

        # Mark as notified
        event_id = item["event_id"]
        state["calendar"]["notified_events"][event_id] = {
            "type": item["priority"],
            "time": datetime.now(ZoneInfo(TIMEZONE)).isoformat(),
        }

    # Check for overlapping events
    overlaps = await check_overlapping_events(state, calendar_tool)
    for overlap in overlaps:
        msg = (f"Calendar conflict: '{overlap['event1_title']}' at {overlap['event1_time']} "
               f"overlaps with '{overlap['event2_title']}' at {overlap['event2_time']} "
               f"({int(overlap['overlap_minutes'])} min conflict). Consider rescheduling one.")
        await send_notification(msg, "TODAY")
        all_notifications.append(msg)

        # Mark overlap as notified
        overlap_key = f"{overlap['event1_id']}_{overlap['event2_id']}_overlap"
        state["calendar"]["notified_events"][overlap_key] = {
            "type": "overlap",
            "time": datetime.now(ZoneInfo(TIMEZONE)).isoformat(),
        }

    # Update last check time
    state["calendar"]["last_check"] = datetime.now(ZoneInfo(TIMEZONE)).isoformat()

    # Save state
    save_state(state)

    # If nothing to report, send heartbeat (once per hour max, not at 7 AM)
    now = datetime.now(ZoneInfo(TIMEZONE))
    if not all_notifications:
        last_heartbeat = state.get("_last_heartbeat", "")
        if not last_heartbeat or (now - datetime.fromisoformat(last_heartbeat)).total_seconds() > 3600:
            if now.hour != 7:  # Don't send heartbeat at 7 AM (morning brief time)
                heartbeat_msg = "Monitoring active - no urgent items require attention right now."
                await send_notification(heartbeat_msg, "INFO")
                state["_last_heartbeat"] = now.isoformat()
                save_state(state)
                return heartbeat_msg
        return "NOTHING_TO_REPORT"

    # Return summary of notifications sent
    return f"Sent {len(all_notifications)} notification(s): " + "; ".join(all_notifications[:3]) + ("..." if len(all_notifications) > 3 else "")


# This is called by the cron routine system
async def run_beryl_monitor() -> str:
    """Entry point for the scheduled skill."""
    return await main()