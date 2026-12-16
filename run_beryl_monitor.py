#!/usr/bin/env python3
"""Runner script for Beryl monitor that uses MCP tools directly."""

import json
import subprocess
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

TIMEZONE = "Africa/Nairobi"


def call_mcp_gmail(action: str, params: dict) -> dict:
    """Call the Gmail MCP tool via the Dodaios environment."""
    # Use the tool directly through the MCP protocol
    # The mcp__dodaios__gmail tool is available in the environment
    try:
        result = subprocess.run([
            "python3", "-c", f"""
import json
import sys

# Use the Gmail MCP tool
import os
os.environ['PYTHONPATH'] = '/home/creeksonjoseph/.dodaios:' + os.environ.get('PYTHONPATH', '')

from mcp__dodaios__gmail import gmail
result = gmail(action="{action}", params={json.dumps(params)})
print(json.dumps(result))
"""
        ], capture_output=True, text=True, timeout=60, cwd="/home/creeksonjoseph/.dodaios")

        if result.returncode == 0:
            return json.loads(result.stdout.strip())
        else:
            print(f"MCP Gmail error: {result.stderr}", file=sys.stderr)
            return {}
    except Exception as e:
        print(f"Error calling Gmail MCP: {e}", file=sys.stderr)
        return {}


def call_mcp_calendar(action: str, params: dict) -> dict:
    """Call the Calendar MCP tool."""
    try:
        result = subprocess.run([
            "python3", "-c", f"""
import json
import sys

from mcp__dodaios__google_calendar import google_calendar
result = google_calendar(action="{action}", params={json.dumps(params)})
print(json.dumps(result))
"""
        ], capture_output=True, text=True, timeout=60, cwd="/home/creeksonjoseph/.dodaios")

        if result.returncode == 0:
            return json.loads(result.stdout.strip())
        else:
            print(f"MCP Calendar error: {result.stderr}", file=sys.stderr)
            return {}
    except Exception as e:
        print(f"Error calling Calendar MCP: {e}", file=sys.stderr)
        return {}


def get_gmail_messages() -> list:
    """Get Gmail messages."""
    result = call_mcp_gmail("list_messages", {"query": "newer_than:1d", "max_results": 20})
    messages = result.get("messages", []) if isinstance(result, dict) else []

    detailed_messages = []
    for msg in messages[:20]:
        msg_id = msg.get("id")
        if not msg_id:
            continue
        msg_detail = call_mcp_gmail("get_message", {"message_id": msg_id})
        if isinstance(msg_detail, dict) and not msg_detail.get("error"):
            detailed_messages.append(msg_detail)

    return detailed_messages


def get_calendar_events() -> list:
    """Get Google Calendar events."""
    now = datetime.now().astimezone(ZoneInfo(TIMEZONE))
    future = now + timedelta(days=7)

    time_min = now.isoformat()
    time_max = future.isoformat()

    result = call_mcp_calendar("list_events", {
        "time_min": time_min,
        "time_max": time_max,
        "max_results": 50
    })

    if isinstance(result, dict) and result.get("events"):
        return result.get("events", [])
    return []


def main():
    """Main entry point."""
    print("Fetching Gmail messages...", file=sys.stderr)
    gmail_messages = get_gmail_messages()
    print(f"Found {len(gmail_messages)} Gmail messages", file=sys.stderr)

    print("Fetching Calendar events...", file=sys.stderr)
    calendar_events = get_calendar_events()
    print(f"Found {len(calendar_events)} Calendar events", file=sys.stderr)

    # Now run the monitoring logic
    from beryl_monitor import run_monitoring_cycle
    result = run_monitoring_cycle(gmail_messages, calendar_events)

    print(json.dumps(result))


if __name__ == "__main__":
    main()