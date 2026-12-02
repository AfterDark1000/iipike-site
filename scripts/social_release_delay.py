"""Site-first distribution delay; deterministic RSS admission checkpoints."""
import datetime as dt
import json
import re
from pathlib import Path

POLICY = Path("data/social_release_delays.json")
STATE = Path("data/rss_release_watermarks.json")
PLATFORMS = ("dzen", "vk", "telegram", "threads", "x", "instagram")
RSS_PLATFORMS = ("dzen", "vk")

def stamp(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value):
        raise ValueError("Distribution timestamp must be exact UTC seconds")
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))

def iso(value):
    return value.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def load_policy(root):
    path = root / POLICY
    if not path.is_file():
        if (root / STATE).exists():
            raise ValueError("Missing distribution policy; refuse implicit disable")
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or set(data) != {"schema_version", "grandfather_through_utc", "hours"}
            or type(data["schema_version"]) is not int or data["schema_version"] != 1
            or not isinstance(data["hours"], dict) or set(data["hours"]) != set(PLATFORMS)
            or any(type(x) is not int or not 0 <= x <= 168 for x in data["hours"].values())):
        raise ValueError("Invalid distribution delay policy")
    stamp(data["grandfather_through_utc"])
    return data

def load_state(root, policy):
    data = json.loads((root / STATE).read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or set(data) != {"schema_version", "admitted_through_utc"}
            or type(data["schema_version"]) is not int or data["schema_version"] != 1
            or not isinstance(data["admitted_through_utc"], dict)
            or set(data["admitted_through_utc"]) != set(RSS_PLATFORMS)):
        raise ValueError("Invalid RSS admission checkpoint")
    if any(stamp(v) < stamp(policy["grandfather_through_utc"]) for v in data["admitted_through_utc"].values()):
        raise ValueError("RSS checkpoint predates the grandfather boundary")
    return data

def rss_watermark(root, platform):
    if platform not in RSS_PLATFORMS:
        raise ValueError("Unknown RSS platform")
    policy = load_policy(root)
    return None if policy is None else stamp(load_state(root, policy)["admitted_through_utc"][platform])

def advance(policy, state, rows, now):
    """Advance only for real newly matured timestamps; never retract admissions."""
    if now.tzinfo is None:
        raise ValueError("UTC-aware now required")
    next_state = {"schema_version": 1, "admitted_through_utc": dict(state["admitted_through_utc"])}
    dates = []
    for row in rows:
        if not isinstance(row, dict) or row.get("dzen_id"):
            continue
        try:
            dates.append(stamp(row.get("published_at_utc")))
        except ValueError:
            continue
    for platform in RSS_PLATFORMS:
        previous = stamp(state["admitted_through_utc"][platform])
        due = now - dt.timedelta(hours=policy["hours"][platform])
        matured = [x for x in dates if previous < x <= due]
        if matured:
            next_state["admitted_through_utc"][platform] = iso(max(matured))
    return next_state
