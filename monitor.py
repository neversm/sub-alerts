"""
Indeed job alert monitor.

Searches Indeed for an exact phrase (default: "Substitute Teacher") near your
location(s), remembers which postings it has already seen, and sends a push
notification to your phone for every new one.

Designed to run every few minutes on GitHub Actions (free), but it runs
anywhere Python 3.10+ runs:  pip install python-jobspy  &&  python monitor.py

All settings come from environment variables (see the workflow file).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import requests

# --------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------

PLACEHOLDER_LOCATION = "Your City, ST"


def env(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    return value.strip() if value and value.strip() else default


def split_list(value: str) -> list[str]:
    return [part.strip() for part in value.split(";") if part.strip()]


SEARCH_PHRASES = split_list(env("SEARCH_PHRASES", "Substitute Teacher"))
LOCATIONS = split_list(env("LOCATIONS", PLACEHOLDER_LOCATION))
RADIUS_MILES = int(env("RADIUS_MILES", "25"))
TITLE_ONLY = env("TITLE_ONLY", "false").lower() in ("1", "true", "yes")
ONLY_STATES = {s.upper() for s in split_list(env("ONLY_STATES", "").replace(",", ";"))}
EXCLUDE_CITIES = {c.lower() for c in split_list(env("EXCLUDE_CITIES", ""))}
WATCH_LABEL = env("WATCH_LABEL")  # friendly description used in messages
HOURS_BACK = int(env("HOURS_BACK", "24"))
RESULTS_PER_SEARCH = int(env("RESULTS_PER_SEARCH", "300"))
MAX_ALERTS_PER_RUN = int(env("MAX_ALERTS_PER_RUN", "8"))
HEARTBEAT_HOUR = env("HEARTBEAT_HOUR", "7")  # local hour 0-23, or "off"
TIMEZONE = ZoneInfo(env("TIMEZONE", "America/Chicago"))
FAIL_ALERT_AFTER = int(env("FAIL_ALERT_AFTER", "6"))  # failed runs in a row
FORGET_AFTER_DAYS = int(env("FORGET_AFTER_DAYS", "60"))

NTFY_SERVER = env("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
NTFY_TOPIC = env("NTFY_TOPIC")
NTFY_TOKEN = env("NTFY_TOKEN")
DISCORD_WEBHOOK_URL = env("DISCORD_WEBHOOK_URL")

STATE_FILE = Path(env("STATE_FILE", "seen_jobs.json"))


# --------------------------------------------------------------------------
# Notifications
# --------------------------------------------------------------------------

def notify(title: str, message: str, url: str | None = None,
           priority: int = 4, tags: list[str] | None = None) -> bool:
    """Send one notification to every configured channel.
    Returns True if at least one channel accepted it."""
    delivered = False

    if NTFY_TOPIC:
        payload: dict = {
            "topic": NTFY_TOPIC,
            "title": title[:250],
            "message": message[:3500],
            "priority": priority,
            "tags": tags or [],
        }
        if url:
            payload["click"] = url
            payload["actions"] = [{"action": "view", "label": "Open job", "url": url}]
        headers = {"Authorization": f"Bearer {NTFY_TOKEN}"} if NTFY_TOKEN else {}
        delivered |= post_with_retry(NTFY_SERVER, payload, headers, "ntfy")

    if DISCORD_WEBHOOK_URL:
        text = f"**{title}**\n{message}" + (f"\n{url}" if url else "")
        delivered |= post_with_retry(DISCORD_WEBHOOK_URL, {"content": text[:1990]}, {}, "Discord")

    return delivered


def post_with_retry(endpoint: str, payload: dict, headers: dict, label: str) -> bool:
    for attempt in range(3):
        try:
            response = requests.post(endpoint, json=payload, headers=headers, timeout=20)
            if response.status_code < 300:
                return True
            print(f"  {label} answered {response.status_code}: {response.text[:200]}")
            if response.status_code == 429:  # rate limited, back off longer
                time.sleep(10)
        except requests.RequestException as exc:
            print(f"  {label} send failed: {exc}")
        time.sleep(2 * (attempt + 1))
    return False


# --------------------------------------------------------------------------
# State (which jobs we've already alerted on)
# --------------------------------------------------------------------------

def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except json.JSONDecodeError:
            print("State file was unreadable; starting fresh.")
    return {}


def save_state(state: dict) -> None:
    new_text = json.dumps(state, indent=1, sort_keys=True) + "\n"
    if not STATE_FILE.exists() or STATE_FILE.read_text() != new_text:
        STATE_FILE.write_text(new_text)


def settings_signature() -> str:
    key = json.dumps([sorted(p.lower() for p in SEARCH_PHRASES),
                      sorted(l.lower() for l in LOCATIONS),
                      RADIUS_MILES, TITLE_ONLY,
                      sorted(ONLY_STATES), sorted(EXCLUDE_CITIES)])
    return hashlib.sha256(key.encode()).hexdigest()[:16]


# --------------------------------------------------------------------------
# Searching Indeed
# --------------------------------------------------------------------------

def normalize(text: str) -> str:
    return re.sub(r"[\s\-_/]+", " ", text or "").strip().lower()


def matches_phrase(job: dict) -> bool:
    """Double-check that the phrase really appears (Indeed's search is fuzzy)."""
    title = normalize(clean(job.get("title")))
    description = normalize(clean(job.get("description")))
    for phrase in SEARCH_PHRASES:
        p = normalize(phrase)
        if p in title:
            return True
        if not TITLE_ONLY and (p in description or not description):
            # No description returned -> trust Indeed's exact-phrase match.
            return True
    return False


def city_and_state(value) -> tuple[str, str]:
    if isinstance(value, dict):
        return clean(value.get("city")), clean(value.get("state")).upper()
    parts = [p.strip() for p in clean(value).split(",")]  # "City, ST, US" style
    city = parts[0] if len(parts) > 1 else ""
    state = parts[1].upper() if len(parts) > 1 else ""
    return city, state


def in_wanted_area(job: dict) -> bool:
    city, state = city_and_state(job.get("location"))
    if ONLY_STATES and state not in ONLY_STATES:
        return False  # out of state, or no state listed (e.g. "Remote")
    if city.lower() in EXCLUDE_CITIES:
        return False
    return True


def search_indeed() -> tuple[list[dict], list[str]]:
    """Returns (jobs, errors). Each job is a plain dict."""
    from jobspy import scrape_jobs  # imported here so tests can stub it

    jobs: dict[str, dict] = {}
    errors: list[str] = []
    for phrase in SEARCH_PHRASES:
        for location in LOCATIONS:
            query = f'"{phrase}"'  # quotes = exact phrase on Indeed
            where = "" if location.lower() in ("usa", "us", "nationwide", "anywhere") else location
            print(f"Searching Indeed: {query} near {where or 'the whole US'} ({RADIUS_MILES} mi)")
            try:
                df = scrape_jobs(
                    site_name=["indeed"],
                    search_term=query,
                    location=where or None,
                    distance=RADIUS_MILES,
                    results_wanted=RESULTS_PER_SEARCH,
                    hours_old=HOURS_BACK,
                    country_indeed="USA",
                    verbose=1,
                )
            except Exception as exc:  # network trouble, Indeed changes, etc.
                errors.append(f"{type(exc).__name__}: {exc}")
                continue
            site_errors = (getattr(df, "attrs", {}) or {}).get("errors") or {}
            errors.extend(f"{site}: {msg}" for site, msg in site_errors.items())
            for row in df.to_dict(orient="records"):
                job_id = str(row.get("id") or row.get("job_url") or "")
                if job_id and job_id not in jobs:
                    jobs[job_id] = row
            print(f"  {len(df)} results")
    return list(jobs.values()), errors


# --------------------------------------------------------------------------
# Formatting
# --------------------------------------------------------------------------

INTERVALS = {"hourly": "/hr", "daily": "/day", "weekly": "/wk",
             "monthly": "/mo", "yearly": "/yr"}


def clean(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value != value:  # NaN
        return ""
    return str(getattr(value, "value", value)).strip()


def format_location(value) -> str:
    if isinstance(value, dict):
        parts = [clean(value.get("city")), clean(value.get("state"))]
        return ", ".join(p for p in parts if p)
    return clean(value)


def format_pay(job: dict) -> str:
    def money(x) -> str:
        try:
            amount = float(x)
        except (TypeError, ValueError):
            return ""
        if amount != amount:  # NaN
            return ""
        return f"${amount:,.0f}" if amount >= 100 else f"${amount:,.2f}".replace(".00", "")
    low, high = money(job.get("min_amount")), money(job.get("max_amount"))
    if not low and not high:
        return ""
    span = f"{low}–{high}" if low and high and low != high else (low or high)
    return span + INTERVALS.get(clean(job.get("interval")).lower(), "")


def job_alert_text(job: dict) -> tuple[str, str]:
    title = clean(job.get("title")) or "New posting"
    company = clean(job.get("company"))
    lines = [company] if company else []
    details = " · ".join(x for x in [format_location(job.get("location")), format_pay(job)] if x)
    if details:
        lines.append(details)
    return title, "\n".join(lines) or "Tap to open on Indeed"


def indeed_search_link() -> str:
    params = {"q": f'"{SEARCH_PHRASES[0]}"', "sort": "date", "fromage": "1"}
    if LOCATIONS and LOCATIONS[0].lower() not in ("usa", "us", "nationwide", "anywhere"):
        params |= {"l": LOCATIONS[0], "radius": str(RADIUS_MILES)}
    return "https://www.indeed.com/jobs?" + urlencode(params)


def describe_watch() -> str:
    phrases = " or ".join(f'"{p}"' for p in SEARCH_PHRASES)
    if WATCH_LABEL:
        return f"{phrases} in {WATCH_LABEL}"
    places = "; ".join(LOCATIONS)
    return f"{phrases} within {RADIUS_MILES} mi of {places}"


def sort_key(job: dict) -> str:
    return clean(job.get("date_posted"))


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main() -> int:
    if not (NTFY_TOPIC or DISCORD_WEBHOOK_URL):
        print("ERROR: No notification channel set. Add the NTFY_TOPIC secret "
              "(or DISCORD_WEBHOOK_URL) in your repository settings.")
        return 1

    if any(loc == PLACEHOLDER_LOCATION for loc in LOCATIONS):
        print("ERROR: LOCATIONS is still the placeholder. Edit the workflow file.")
        state = load_state()
        if not state.get("placeholder_warning_sent"):
            notify("Job alert setup isn't finished",
                   "Open the workflow file on GitHub and change LOCATIONS from "
                   f'"{PLACEHOLDER_LOCATION}" to your city (for example "Naperville, IL").',
                   priority=3, tags=["warning"])
            state["placeholder_warning_sent"] = True
            save_state(state)
        return 1

    now = datetime.now(timezone.utc)
    state = load_state()
    seen: dict[str, str] = state.get("seen", {})

    jobs, errors = search_indeed()
    jobs = [j for j in jobs if matches_phrase(j) and in_wanted_area(j)]
    total_failure = bool(errors) and not jobs

    # ---- Trouble reaching Indeed? Alert once, then stay quiet until fixed.
    if errors:
        print("Errors:", *errors, sep="\n  ")
        state["consecutive_failures"] = state.get("consecutive_failures", 0) + 1
        if (state["consecutive_failures"] >= FAIL_ALERT_AFTER
                and not state.get("failure_alert_sent")):
            if notify("Job monitor is having trouble",
                      f"The last {state['consecutive_failures']} checks couldn't reach "
                      f"Indeed properly, so you may miss postings until it recovers. "
                      f"Latest error: {errors[-1][:300]}",
                      url=indeed_search_link(), priority=3, tags=["warning"]):
                state["failure_alert_sent"] = True
    else:
        if state.get("failure_alert_sent"):
            notify("Job monitor is back to normal",
                   "Indeed is reachable again. Alerts have resumed.",
                   priority=2, tags=["white_check_mark"])
        state["consecutive_failures"] = 0
        state["failure_alert_sent"] = False

    # ---- First run (or settings changed): remember what's already posted.
    signature = settings_signature()
    if state.get("signature") != signature:
        if total_failure:
            save_state(state)
            return 0  # try to set up again next run
        for job in jobs:
            seen[str(job.get("id") or job.get("job_url"))] = now.isoformat()
        sent = notify("Job monitor is live",
                      f"Watching Indeed for {describe_watch()}.\n"
                      f"{len(jobs)} posting(s) from the last {HOURS_BACK}h are already up; "
                      f"tap to see them. You'll get an alert for each new one from now on.",
                      url=indeed_search_link(), priority=3, tags=["tada"])
        if sent:  # only mark set up once the phone actually got the message
            state["signature"] = signature
        state["seen"] = seen
        state.pop("placeholder_warning_sent", None)
        save_state(state)
        print(f"Set up: {len(jobs)} existing postings marked as seen. Notified: {sent}")
        return 0 if sent else 1

    # ---- Normal run: alert on anything new.
    new_jobs = [j for j in jobs if str(j.get("id") or j.get("job_url")) not in seen]
    new_jobs.sort(key=sort_key, reverse=True)
    print(f"{len(jobs)} matching postings, {len(new_jobs)} new")

    alerts_log: list[str] = state.get("alerts_log", [])
    delivery_failed = False

    for job in new_jobs[:MAX_ALERTS_PER_RUN]:
        title, message = job_alert_text(job)
        url = clean(job.get("job_url")) or indeed_search_link()
        if notify(title, message, url=url, priority=4, tags=["school"]):
            seen[str(job.get("id") or job.get("job_url"))] = now.isoformat()
            alerts_log.append(now.isoformat())
            print(f"  Alerted: {title} | {message.replace(chr(10), ' | ')}")
        else:
            delivery_failed = True  # leave unseen so the next run retries it
        time.sleep(1)

    overflow = new_jobs[MAX_ALERTS_PER_RUN:]
    if overflow and not delivery_failed:
        companies = sorted({clean(j.get("company")) for j in overflow if clean(j.get("company"))})
        if notify(f"+{len(overflow)} more new posting(s)",
                  "Also new: " + (", ".join(companies[:8]) or "several employers")
                  + ("…" if len(companies) > 8 else "") + "\nTap to see them all on Indeed.",
                  url=indeed_search_link(), priority=4, tags=["school"]):
            for job in overflow:
                seen[str(job.get("id") or job.get("job_url"))] = now.isoformat()
                alerts_log.append(now.isoformat())

    # ---- Once-a-day "still running" check-in (silent, low priority).
    local_now = now.astimezone(TIMEZONE)
    today = local_now.date().isoformat()
    day_ago = (now - timedelta(hours=24)).isoformat()
    alerts_log = [t for t in alerts_log if t >= day_ago]
    if (HEARTBEAT_HOUR.isdigit() and local_now.hour >= int(HEARTBEAT_HOUR)
            and state.get("last_heartbeat") != today):
        status = ("⚠️ Having trouble reaching Indeed right now."
                  if state.get("failure_alert_sent") else "Checks are running normally.")
        if notify("Job monitor: still watching",
                  f"{len(alerts_log)} new posting(s) in the last 24h for {describe_watch()}.\n{status}",
                  url=indeed_search_link(), priority=2, tags=["eyes"]):
            state["last_heartbeat"] = today

    # ---- Forget very old postings so the file stays small.
    cutoff = (now - timedelta(days=FORGET_AFTER_DAYS)).isoformat()
    state["seen"] = {k: v for k, v in seen.items() if v >= cutoff}
    state["alerts_log"] = alerts_log
    save_state(state)  # only rewrites the file when something actually changed
    return 1 if delivery_failed else 0


if __name__ == "__main__":
    sys.exit(main())
