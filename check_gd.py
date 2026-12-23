#!/usr/bin/env python3
"""
Geometry Dash Daily / Weekly / Event / Gauntlet / Rated Levels Telegram Notifier.
Designed to run via GitHub Actions on a cron schedule (no VPS required).
Uses GDBrowser public API (works reliably from GitHub Actions without Cloudflare 403),
with automatic fallback to boomlings.com. Uses only the Python standard library.
"""

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

MSK = timezone(timedelta(hours=3))
HISTORY_RETENTION_SEC = 45 * 86400

DIFF_ORDER = [
    "Auto", "Easy", "Normal", "Hard", "Harder", "Insane",
    "Easy Demon", "Medium Demon", "Hard Demon", "Insane Demon", "Extreme Demon", "Demon",
]

TIER_ORDER = ["Star Rate", "Featured", "Epic", "Legendary", "Mythic"]

GDBROWSER_BASE = "https://gdbrowser.com/api"
GD_BASE = "https://www.boomlings.com/database"
MODSLIST_URL = "https://clarifygdps.com/gdutils/modslist.php"
GD_SECRET = "Wmfd2893gb7"
STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.json")

MOD_ROLES = {
    0: "Developer",
    1: "Elder Moderator",
    2: "Moderator",
    3: "Leaderboard Moderator",
}

GAUNTLET_NAMES = {
    1: "Fire", 2: "Ice", 3: "Poison", 4: "Shadow", 5: "Lava",
    6: "Bonus", 7: "Chaos", 8: "Demon", 9: "Time", 10: "Crystal",
    11: "Magic", 12: "Spike", 13: "Monster", 14: "Doom", 15: "Death",
    16: "Forest", 17: "Rune", 18: "Force", 19: "Spooky", 20: "Dragon",
    21: "Water", 22: "Haunted", 23: "Acid", 24: "Witch", 25: "Power",
    26: "Potion", 27: "Snakes", 28: "Toxic", 29: "Halloween", 30: "Treasure",
    31: "Ghost", 32: "Spider", 33: "Gem", 34: "Inferno", 35: "Portal",
    36: "Strange", 37: "Fantasy", 38: "Christmas", 39: "Surprise", 40: "Mystery",
    41: "Cursed", 42: "Cyborg", 43: "Castle", 44: "Grave", 45: "Temple",
    46: "Universe", 47: "Discord", 48: "Split", 49: "NCS I", 50: "NCS II",
    51: "Space", 52: "Cosmos", 53: "Random", 54: "Chance", 55: "Future",
    56: "Utopia", 57: "Cinema", 58: "Love",
}

DIFF_NAMES = {
    10: "Easy", 20: "Normal", 30: "Hard", 40: "Harder", 50: "Insane",
}

DEMON_NAMES = {
    3: "Easy Demon", 4: "Medium Demon", 0: "Hard Demon",
    5: "Insane Demon", 6: "Extreme Demon",
}

EPIC_TIERS = {
    1: "Epic",
    2: "Legendary",
    3: "Mythic",
}

CP_BY_TIER = {
    "Star Rate": 1,
    "Featured": 2,
    "Epic": 3,
    "Legendary": 4,
    "Mythic": 5,
}

_PROFILE_CACHE: dict[str, dict | None] = {}


def gdbrowser_get(path: str):
    url = f"{GDBROWSER_BASE}/{path.lstrip('/')}"
    last_err = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "gd-tg-notifier/1.0 (+https://github.com)"},
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw = resp.read().decode("utf-8", errors="replace").strip()
                if not raw or raw == "-1":
                    return None
                return json.loads(raw)
        except Exception as e:
            last_err = e
            if attempt == 0:
                time.sleep(2)
    raise last_err


def gd_post(endpoint: str, params: dict) -> str:
    payload = {
        "secret": GD_SECRET,
        "gameVersion": "22",
        "binaryVersion": "45",
        "gdw": "0",
    }
    payload.update(params)
    data = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{GD_BASE}/{endpoint}",
        data=data,
        headers={
            "User-Agent": "",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8", errors="replace").strip()


def parse_kv(raw: str, sep: str = ":") -> dict:
    parts = raw.split(sep)
    out = {}
    for i in range(0, len(parts) - 1, 2):
        out[parts[i]] = parts[i + 1]
    return out


def parse_users_section(raw_users: str) -> dict[str, str]:
    users: dict[str, str] = {}
    for entry in raw_users.split("|"):
        if not entry:
            continue
        parts = entry.split(":")
        if len(parts) >= 2:
            users[parts[0]] = parts[1]
    return users


def normalize_difficulty(diff: str | None) -> str:
    if not diff:
        return "N/A"
    if "demon" in diff.lower():
        return "Demon"
    return diff


def normalize_gdbrowser_level(d: dict) -> dict:
    stars = int(d.get("stars") or 0)
    length_str = str(d.get("length") or "").lower()
    is_platformer = (length_str == "plat." or length_str == "platformer" or bool(d.get("platformer")))
    coins = int(d.get("coins") or 0)
    verified_coins = bool(d.get("verifiedCoins"))

    epic_val = d.get("epicValue")
    if isinstance(epic_val, int) and epic_val in EPIC_TIERS:
        rate_tier = EPIC_TIERS[epic_val]
    elif d.get("mythic"):
        rate_tier = "Mythic"
    elif d.get("legendary"):
        rate_tier = "Legendary"
    elif d.get("epic"):
        rate_tier = "Epic"
    elif d.get("featured"):
        rate_tier = "Featured"
    elif stars > 0:
        rate_tier = "Star Rate"
    else:
        rate_tier = None

    daily_num = d.get("dailyNumber")
    if isinstance(daily_num, str) and daily_num.isdigit():
        daily_num = int(daily_num)
    elif not isinstance(daily_num, int):
        daily_num = None

    return {
        "level_id": str(d.get("id")) if d.get("id") is not None else None,
        "name": d.get("name") or "Unknown",
        "author": d.get("author") or None,
        "stars": stars,
        "is_platformer": is_platformer,
        "coins": coins,
        "verified_coins": verified_coins,
        "difficulty": normalize_difficulty(d.get("difficulty")),
        "rate_tier": rate_tier,
        "daily_id": daily_num,
    }


def parse_level_kv(kv: dict, users: dict[str, str] | None = None) -> dict:
    stars = int(kv["18"]) if kv.get("18", "").isdigit() else 0
    is_platformer = kv.get("15") == "5"
    coins = int(kv["37"]) if kv.get("37", "").isdigit() else 0
    verified_coins = kv.get("38") == "1"
    feature_score = int(kv["19"]) if kv.get("19", "").isdigit() else 0
    epic_val = int(kv["42"]) if kv.get("42", "").isdigit() else 0

    if epic_val in EPIC_TIERS:
        rate_tier = EPIC_TIERS[epic_val]
    elif feature_score > 0:
        rate_tier = "Featured"
    elif stars > 0:
        rate_tier = "Star Rate"
    else:
        rate_tier = None

    if kv.get("17") == "1":
        difficulty = "Demon"
    elif kv.get("25") == "1":
        difficulty = "Auto"
    else:
        num = int(kv.get("9", "0")) if kv.get("9", "").isdigit() else 0
        difficulty = DIFF_NAMES.get(num, "N/A")

    uid = kv.get("6", "")
    author = users.get(uid) if (users and uid) else None

    return {
        "level_id": kv.get("1"),
        "name": kv.get("2") or "Unknown",
        "author": author,
        "stars": stars,
        "is_platformer": is_platformer,
        "coins": coins,
        "verified_coins": verified_coins,
        "difficulty": difficulty,
        "rate_tier": rate_tier,
        "daily_id": int(kv["41"]) if kv.get("41", "").isdigit() else None,
    }


def normalize_timely_id(timely_type: int, daily_id: int | None) -> int | None:
    """Normalize Daily/Weekly/Event ID across GDBrowser and boomlings.com.
    boomlings returns: Daily=N, Weekly=100000+N, Event=200000+N.
    GDBrowser returns: Daily=N, Weekly=N (no +100000), Event=N or None.
    Normalize all to canonical boomlings range so switching sources never triggers duplicates.
    """
    if daily_id is None:
        return None
    if timely_type == 1 and 0 < daily_id < 100000:
        return daily_id + 100000
    if timely_type == 2 and 0 < daily_id < 100000:
        return daily_id + 200000
    return daily_id


def fetch_timely(timely_type: int) -> dict | None:
    """timely_type: 0=Daily, 1=Weekly, 2=Event"""
    slug = {0: "daily", 1: "weekly", 2: "event"}[timely_type]

    # 1) Try GDBrowser API first
    try:
        d = gdbrowser_get(f"level/{slug}")
        if isinstance(d, dict) and d.get("id"):
            info = normalize_gdbrowser_level(d)
            if info["daily_id"] is not None:
                info["daily_id"] = normalize_timely_id(timely_type, info["daily_id"])
            return info
    except Exception as e:
        print(f"[warn] gdbrowser level/{slug} failed: {e}", file=sys.stderr)

    # 2) Fallback to boomlings.com
    daily_num = None
    try:
        raw = gd_post("getGJDailyLevel.php", {"type": str(timely_type)})
        if raw and raw != "-1" and "|" in raw:
            p0 = raw.split("|")[0]
            if p0.lstrip("-").isdigit():
                daily_num = int(p0)
    except Exception as e:
        print(f"[warn] boomlings getGJDailyLevel({timely_type}) failed: {e}", file=sys.stderr)

    special_id = -(timely_type + 1)
    try:
        lvl_raw = gd_post("downloadGJLevel22.php", {"levelID": str(special_id)})
        if lvl_raw and lvl_raw != "-1":
            parsed = parse_level_kv(parse_kv(lvl_raw.split("#")[0], ":"))
            if daily_num is not None:
                parsed["daily_id"] = normalize_timely_id(timely_type, daily_num)
            elif parsed["daily_id"] is not None:
                parsed["daily_id"] = normalize_timely_id(timely_type, parsed["daily_id"])
            if not parsed.get("author") and parsed.get("level_id"):
                extra = fetch_levels_by_ids([str(parsed["level_id"])])
                if extra and extra[0].get("author"):
                    parsed["author"] = extra[0]["author"]
            return parsed
    except Exception as e:
        print(f"[warn] boomlings downloadGJLevel22({special_id}) failed: {e}", file=sys.stderr)

    return None


def fetch_player_profile(username: str | None = None, account_id: str | None = None) -> dict | None:
    """Fetch GD player profile stats (stars, moons, user_coins, secret_coins, demons, cp).
    Uses GDBrowser first, falls back to boomlings.com. Cached per run, never raises.
    """
    cache_key = f"acc:{account_id}" if account_id else f"u:{(username or '').lower()}"
    if not username and not account_id:
        return None
    if cache_key in _PROFILE_CACHE:
        return _PROFILE_CACHE[cache_key]

    result: dict | None = None

    # 1) Try GDBrowser /api/profile/<username or account_id>
    target = account_id or username
    if target:
        try:
            url = f"{GDBROWSER_BASE}/profile/{urllib.parse.quote(str(target))}"
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "gd-tg-notifier/1.0 (+https://github.com)"},
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=6) as resp:
                raw = resp.read().decode("utf-8", errors="replace").strip()
            if raw and raw != "-1":
                d = json.loads(raw)
                if isinstance(d, dict) and d.get("username"):
                    result = {
                        "username": d.get("username"),
                        "stars": int(d.get("stars") or 0),
                        "moons": int(d.get("moons") or 0),
                        "user_coins": int(d.get("userCoins") or 0),
                        "secret_coins": int(d.get("coins") or 0),
                        "demons": int(d.get("demons") or 0),
                        "cp": int(d.get("cp") or 0),
                    }
        except Exception:
            pass

    # 2) Fallback to boomlings.com
    if result is None:
        try:
            acc = account_id
            if not acc and username:
                raw_u = gd_post("getGJUsers20.php", {"str": username, "page": "0"})
                if raw_u and raw_u != "-1":
                    for entry in raw_u.split("#")[0].split("|"):
                        kv = parse_kv(entry, ":")
                        if kv.get("1", "").lower() == username.lower() and kv.get("16"):
                            acc = kv["16"]
                            break
                    if not acc:
                        first_kv = parse_kv(raw_u.split("#")[0].split("|")[0], ":")
                        acc = first_kv.get("16")
            if acc and str(acc).isdigit():
                raw_info = gd_post("getGJUserInfo20.php", {"targetAccountID": str(acc)})
                if raw_info and raw_info != "-1":
                    kv = parse_kv(raw_info.split("#")[0], ":")
                    if kv.get("1"):
                        result = {
                            "username": kv.get("1"),
                            "stars": int(kv["3"]) if kv.get("3", "").isdigit() else 0,
                            "moons": int(kv["52"]) if kv.get("52", "").isdigit() else 0,
                            "user_coins": int(kv["17"]) if kv.get("17", "").isdigit() else 0,
                            "secret_coins": int(kv["13"]) if kv.get("13", "").isdigit() else 0,
                            "demons": int(kv["4"]) if kv.get("4", "").isdigit() else 0,
                            "cp": int(kv["8"]) if kv.get("8", "").isdigit() else 0,
                        }
        except Exception:
            pass

    _PROFILE_CACHE[cache_key] = result
    return result


def fetch_gauntlets() -> dict[int, dict]:
    """Returns {gauntlet_id: {'name': str, 'levels': [level_id, ...]}}"""
    # 1) Try GDBrowser API first
    try:
        data = gdbrowser_get("gauntlets")
        if isinstance(data, list) and data:
            out: dict[int, dict] = {}
            for item in data:
                if not isinstance(item, dict):
                    continue
                gid = item.get("id")
                if isinstance(gid, str) and gid.isdigit():
                    gid = int(gid)
                if not isinstance(gid, int):
                    continue
                lvls = [str(x) for x in (item.get("levels") or []) if x]
                name = item.get("name") or GAUNTLET_NAMES.get(gid, f"Gauntlet #{gid}")
                out[gid] = {"name": name, "levels": lvls}
            if out:
                return out
    except Exception as e:
        print(f"[warn] gdbrowser gauntlets failed: {e}", file=sys.stderr)

    # 2) Fallback to boomlings.com
    try:
        raw = gd_post("getGJGauntlets21.php", {"special": "1"})
        if raw and raw != "-1":
            out = {}
            for entry in raw.split("#")[0].split("|"):
                if not entry:
                    continue
                kv = parse_kv(entry, ":")
                if "1" in kv and kv["1"].isdigit():
                    gid = int(kv["1"])
                    lvls = [x for x in kv.get("3", "").split(",") if x]
                    out[gid] = {
                        "name": GAUNTLET_NAMES.get(gid, f"Gauntlet #{gid}"),
                        "levels": lvls,
                    }
            return out
    except Exception as e:
        print(f"[warn] boomlings getGJGauntlets21 failed: {e}", file=sys.stderr)

    return {}


def fetch_levels_by_ids(level_ids: list[str]) -> list[dict]:
    if not level_ids:
        return []
    by_id: dict[str, dict] = {}

    # 1) Try GDBrowser API first
    try:
        query = ",".join(level_ids)
        data = gdbrowser_get(f"search/{query}?type=10")
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict) and item.get("id"):
                    norm = normalize_gdbrowser_level(item)
                    by_id[norm["level_id"]] = norm
    except Exception as e:
        print(f"[warn] gdbrowser search({level_ids}) failed: {e}", file=sys.stderr)

    # 2) Fallback to boomlings.com if empty
    if not by_id:
        try:
            raw = gd_post("getGJLevels21.php", {"type": "10", "str": ",".join(level_ids)})
            if raw and raw != "-1":
                sections = raw.split("#")
                users = parse_users_section(sections[1]) if len(sections) > 1 else {}
                for entry in sections[0].split("|"):
                    if not entry:
                        continue
                    parsed = parse_level_kv(parse_kv(entry, ":"), users)
                    if parsed["level_id"]:
                        by_id[parsed["level_id"]] = parsed
        except Exception as e:
            print(f"[warn] boomlings getGJLevels21({level_ids}) failed: {e}", file=sys.stderr)

    result = []
    for lid in level_ids:
        if lid in by_id:
            result.append(by_id[lid])
        else:
            result.append({
                "level_id": lid,
                "name": f"Level #{lid}",
                "author": None,
                "stars": 0,
                "is_platformer": False,
                "coins": 0,
                "verified_coins": False,
                "difficulty": None,
                "rate_tier": None,
            })
    return result


def fetch_recent_rated(pages: int = 2) -> list[dict]:
    """Fetch most recently rated (Awarded) levels across N pages (10 per page)."""
    levels: list[dict] = []
    seen: set[str] = set()

    # 1) Try GDBrowser API first
    try:
        for page in range(pages):
            data = gdbrowser_get(f"search/*?type=awarded&count=10&page={page}")
            if not isinstance(data, list) or not data:
                break
            for item in data:
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                norm = normalize_gdbrowser_level(item)
                lid = norm["level_id"]
                if lid and lid not in seen:
                    seen.add(lid)
                    levels.append(norm)
        if levels:
            return levels
    except Exception as e:
        print(f"[warn] gdbrowser awarded failed: {e}", file=sys.stderr)

    # 2) Fallback to boomlings.com
    for page in range(pages):
        try:
            raw = gd_post("getGJLevels21.php", {"type": "11", "page": str(page)})
            if not raw or raw == "-1":
                break
            sections = raw.split("#")
            users = parse_users_section(sections[1]) if len(sections) > 1 else {}
            for entry in sections[0].split("|"):
                if not entry:
                    continue
                parsed = parse_level_kv(parse_kv(entry, ":"), users)
                lid = parsed.get("level_id")
                if lid and lid not in seen:
                    seen.add(lid)
                    levels.append(parsed)
        except Exception as e:
            print(f"[warn] boomlings getGJLevels21(type=11, page={page}) failed: {e}", file=sys.stderr)
            break
    return levels


def escape_html(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def format_reward(info: dict) -> str:
    stars = info.get("stars") or 0
    if stars <= 0:
        return ""
    icon = "🌙" if info.get("is_platformer") else "⭐"
    return f"{stars}{icon}"


def format_coins(info: dict) -> str:
    coins = info.get("coins") or 0
    if coins <= 0:
        return ""
    return "🌑" * coins


def format_reward_line(info: dict) -> str:
    parts = []
    rew = format_reward(info)
    if rew:
        parts.append(rew)
    coins_str = format_coins(info)
    if coins_str:
        parts.append(coins_str)
    return " • ".join(parts)


GDLINK_BASE = "https://aegorgd.github.io/gdlinks/?"


def gdlink_html(text: str, route: str) -> str:
    if not route:
        return f"<b>{escape_html(text)}</b>"
    return f'<a href="{GDLINK_BASE}{route}"><b>{escape_html(text)}</b></a>'


def user_link_html(username: str) -> str:
    url = f"https://gdbrowser.com/u/{urllib.parse.quote(username)}"
    return f'<a href="{url}"><b>{escape_html(username)}</b></a>'


def format_profile_blockquote(profile: dict | None, cp_gain: int | None = None) -> str | None:
    if not profile:
        return None
    stars = profile.get("stars", 0)
    moons = profile.get("moons", 0)
    ucoins = profile.get("user_coins", 0)
    scoins = profile.get("secret_coins", 0)
    demons = profile.get("demons", 0)
    cp = profile.get("cp", 0)

    cp_str = f"{cp}(+{cp_gain}) 🛠️" if cp_gain else f"{cp} 🛠️"
    line1 = f"{stars} ⭐ • {ucoins} 🌑 • {cp_str}"
    line2_parts = [f"{scoins} 🟡", f"{demons} 😈"]
    if moons > 0:
        line2_parts.append(f"{moons} 🌙")
    line2 = " • ".join(line2_parts)
    return f"<blockquote>{line1}\n{line2}</blockquote>"


def format_level_card(info: dict, include_rate: bool = True) -> str:
    card_lines: list[str] = []
    rew_line = format_reward_line(info)
    if rew_line:
        card_lines.append(rew_line)
    diff_parts: list[str] = []
    if info.get("difficulty"):
        diff_parts.append(normalize_difficulty(info["difficulty"]))
    if include_rate and info.get("rate_tier"):
        diff_parts.append(info["rate_tier"])
    if diff_parts:
        card_lines.append(" • ".join(diff_parts))
    if not card_lines:
        return ""
    return f"<blockquote>{'\n'.join(card_lines)}</blockquote>"


def format_level_block(
    prefix: str,
    info: dict,
    include_rate: bool = False,
    gdlink_route: str | None = None,
    include_author_stats: bool = False,
    include_cp_gain: bool = False,
) -> str:
    raw_name = info.get("name") or "Unknown"
    route = gdlink_route if gdlink_route is not None else (str(info["level_id"]) if info.get("level_id") else "")
    sections: list[str] = []

    top_lines = [f"{prefix}{gdlink_html(raw_name, route)}"]
    card = format_level_card(info, include_rate=include_rate)
    if card:
        top_lines.append(card)
    sections.append("\n".join(top_lines))

    author = info.get("author")
    if author:
        author_lines = [f"Автор: {user_link_html(author)}"]
        if include_author_stats:
            prof = fetch_player_profile(username=author)
            cp_gain = CP_BY_TIER.get(info.get("rate_tier") or "") if include_cp_gain else None
            p_box = format_profile_blockquote(prof, cp_gain=cp_gain)
            if p_box:
                author_lines.append(p_box)
        sections.append("\n".join(author_lines))

    if info.get("level_id"):
        sections.append(f"ID: <code>{info['level_id']}</code>")

    return "\n\n".join(sections)


def format_timely_msg(emoji: str, label: str, info: dict, timely_kind: str) -> tuple[str, str | None]:
    lid = info.get("level_id")
    did = info.get("daily_id")
    if lid and did is not None:
        route = f"{timely_kind}/{lid}/{did}"
    elif lid:
        route = str(lid)
    else:
        route = timely_kind

    sections = [f"{emoji} <b>Новый {label}!</b>"]

    top_lines: list[str] = []
    if info.get("name"):
        top_lines.append(gdlink_html(info["name"], route))
    card = format_level_card(info, include_rate=True)
    if card:
        top_lines.append(card)
    if top_lines:
        sections.append("\n".join(top_lines))

    author = info.get("author")
    if author:
        author_lines = [f"Автор: {user_link_html(author)}"]
        prof = fetch_player_profile(username=author)
        cp_gain = CP_BY_TIER.get(info.get("rate_tier") or "")
        p_box = format_profile_blockquote(prof, cp_gain=cp_gain)
        if p_box:
            author_lines.append(p_box)
        sections.append("\n".join(author_lines))

    footer_lines: list[str] = []
    if lid:
        footer_lines.append(f"ID: <code>{lid}</code>")
    if did is not None:
        display_did = did - 100000 if (timely_kind == "weekly" and 100000 <= did < 200000) else (
            did - 200000 if (timely_kind == "event" and 200000 <= did < 300000) else did
        )
        footer_lines.append(f"#{display_did}")
    if footer_lines:
        sections.append("\n".join(footer_lines))

    btn_url = f"https://gdbrowser.com/{lid}" if lid else (
        f"https://gdbrowser.com/{timely_kind}" if timely_kind in ("daily", "weekly") else "https://gdbrowser.com/"
    )
    return "\n\n".join(sections), btn_url


def format_gauntlet_msg(gid: int, ginfo: dict, prefetched_levels: list[dict] | None = None) -> tuple[str, str]:
    gname = ginfo.get("name") or GAUNTLET_NAMES.get(gid, f"Gauntlet #{gid}")
    levels = prefetched_levels if prefetched_levels is not None else fetch_levels_by_ids(ginfo.get("levels") or [])
    header = (
        f"🗺️ <b>Новый Gauntlet!</b>\n\n"
        f"{gdlink_html(f'{gname} Gauntlet', f'gauntlet/{gid}')}\n"
        f"ID гаунтлета: <code>{gid}</code>"
    )
    level_lines: list[str] = []
    for idx, lvl in enumerate(levels, start=1):
        name = lvl.get("name") or f"Level #{lvl.get('level_id', '?')}"
        route = f"gauntlet/{gid}/{idx}"
        meta_parts: list[str] = []
        rew = format_reward_line(lvl)
        if rew:
            meta_parts.append(rew)
        if lvl.get("difficulty"):
            meta_parts.append(normalize_difficulty(lvl["difficulty"]))
        if lvl.get("rate_tier"):
            meta_parts.append(lvl["rate_tier"])
        author = lvl.get("author")
        lid = lvl.get("level_id")
        line1 = f"{idx}. {gdlink_html(name, route)}" + (f" — {escape_html(author)}" if author else "")
        line2_parts = []
        if meta_parts:
            line2_parts.append(" • ".join(meta_parts))
        if lid:
            line2_parts.append(f"ID: <code>{lid}</code>")
        if line2_parts:
            level_lines.append(f"{line1}\n{' • '.join(line2_parts)}")
        else:
            level_lines.append(line1)
    body = f"<blockquote>{'\n\n'.join(level_lines)}</blockquote>" if level_lines else ""
    msg = f"{header}\n\n{body}" if body else header
    return msg, "https://gdbrowser.com/gauntlets"


def fetch_moderators() -> dict[str, dict]:
    """Fetch live GD moderators list from GDUtils (clarifygdps.com/gdutils/modslist.php)."""
    try:
        req = urllib.request.Request(
            MODSLIST_URL,
            headers={"User-Agent": "gd-tg-notifier/1.0 (+https://github.com)"},
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8", errors="replace").strip()
        if not raw:
            return {}
        mods: dict[str, dict] = {}
        for entry in raw.split("|"):
            if not entry:
                continue
            parts = entry.split("?")
            kv = {parts[i]: parts[i + 1] for i in range(0, len(parts) - 1, 2)}
            name = (kv.get("1") or "").strip()
            acc_id = (kv.get("2") or kv.get("7") or name).strip()
            role_str = (kv.get("3") or "").strip()
            if not name or not role_str.isdigit():
                continue
            role = int(role_str)
            if role == 0:
                continue  # Skip RobTop (Developer)
            if acc_id not in mods:
                mods[acc_id] = {"name": name, "roles": [role]}
            else:
                mods[acc_id]["name"] = name
                if role not in mods[acc_id]["roles"]:
                    mods[acc_id]["roles"].append(role)
                    mods[acc_id]["roles"].sort()
        return mods
    except Exception as e:
        print(f"[warn] fetch_moderators failed: {e}", file=sys.stderr)
        return {}


def format_roles(roles: list[int]) -> str:
    return ", ".join(MOD_ROLES.get(r, f"Role {r}") for r in sorted(roles))


def format_moderator_changes(old_mods: dict[str, dict], cur_mods: dict[str, dict]) -> list[tuple[str, str | None]]:
    out: list[tuple[str, str | None]] = []

    def build_mod_msg(header: str, name: str, acc_id: str, footer_lines: list[str]) -> tuple[str, str]:
        url = f"https://gdbrowser.com/u/{urllib.parse.quote(name)}"
        prof = fetch_player_profile(username=name, account_id=acc_id if str(acc_id).isdigit() else None)
        p_box = format_profile_blockquote(prof)
        player_block = f"Игрок: {user_link_html(name)}" + (f"\n{p_box}" if p_box else "")
        sections = [header, player_block, "\n".join(footer_lines)]
        return "\n\n".join(sections), url

    # Added moderators
    for acc_id, cur in cur_mods.items():
        if acc_id not in old_mods:
            name = cur["name"]
            out.append(build_mod_msg(
                "📈 <b>Новый модератор GD!</b>",
                name,
                acc_id,
                [f"Ранг: {format_roles(cur['roles'])}"],
            ))
        else:
            old_roles = sorted(old_mods[acc_id].get("roles", []))
            new_roles = sorted(cur.get("roles", []))
            if old_roles != new_roles:
                name = cur["name"]
                out.append(build_mod_msg(
                    "🔄 <b>Изменение ранга модератора GD!</b>",
                    name,
                    acc_id,
                    [f"Было: {format_roles(old_roles)}", f"Стало: {format_roles(new_roles)}"],
                ))

    # Removed moderators
    for acc_id, old in old_mods.items():
        if acc_id not in cur_mods:
            name = old["name"]
            out.append(build_mod_msg(
                "📉 <b>Снят модератор GD!</b>",
                name,
                acc_id,
                [f"Был ранг: {format_roles(old.get('roles', []))}"],
            ))

    return out


def format_rated_msgs(new_levels: list[dict]) -> list[tuple[str, str | None]]:
    """Return one separate Telegram message (text, gdbrowser_url) per newly rated level (oldest-to-newest)."""
    out: list[tuple[str, str | None]] = []
    for lvl in reversed(new_levels):
        body = format_level_block(
            "",
            lvl,
            include_rate=True,
            include_author_stats=True,
            include_cp_gain=True,
        )
        lid = lvl.get("level_id")
        btn_url = f"https://gdbrowser.com/{lid}" if lid else None
        out.append((f"⭐ <b>Новый оценённый уровень!</b>\n\n{body}", btn_url))
    return out


STATS_ROLLOVER_HOUR_MSK = 5


def msk_period_keys(ts: float) -> tuple[str, str, str]:
    """Compute logical day/week/month keys with rollover at 05:00 MSK."""
    dt = datetime.fromtimestamp(ts, tz=MSK) - timedelta(hours=STATS_ROLLOVER_HOUR_MSK)
    return dt.strftime("%Y-%m-%d"), dt.strftime("%G-W%V"), dt.strftime("%Y-%m")


def entry_matches_period(entry: dict, period: str, period_key: str) -> bool:
    ts = entry.get("ts")
    if not isinstance(ts, (int, float)):
        return False
    d_key, w_key, m_key = msk_period_keys(ts)
    if period == "day":
        return d_key == period_key
    if period == "week":
        return w_key == period_key
    if period == "month":
        return m_key == period_key
    return False


def format_rated_stats_msg(period: str, period_key: str, history: list[dict]) -> str:
    entries = [e for e in history if entry_matches_period(e, period, period_key)]
    titles = {
        "day": f"📊 <b>Статистика рейтов за день ({period_key})</b>",
        "week": f"📊 <b>Статистика рейтов за неделю ({period_key})</b>",
        "month": f"📊 <b>Статистика рейтов за месяц ({period_key})</b>",
    }
    header = titles.get(period, f"📊 <b>Статистика рейтов ({period_key})</b>")

    total = len(entries)
    if total == 0:
        return f"{header}\n\n<blockquote>За этот период новых оценённых уровней не было.</blockquote>"

    total_stars = sum(int(e.get("stars") or 0) for e in entries if not e.get("plat"))
    total_moons = sum(int(e.get("stars") or 0) for e in entries if e.get("plat"))
    total_coins = sum(int(e.get("coins") or 0) for e in entries)

    reward_parts = []
    if total_stars > 0:
        reward_parts.append(f"{total_stars}⭐")
    if total_moons > 0:
        reward_parts.append(f"{total_moons}🌙")
    reward_str = " + ".join(reward_parts) if reward_parts else "0"
    if total_coins > 0:
        reward_str = f"{reward_str} • {total_coins}🌑"

    summary_box = f"<blockquote>Всего оценено: <b>{total}</b>\nНаграды: {reward_str}</blockquote>"
    sections = [header, summary_box]

    # Difficulty breakdown (group demons into "Demon" like in the mockup)
    diff_counts: dict[str, int] = {}
    demons_total = 0
    for e in entries:
        d = e.get("diff") or "N/A"
        if "Demon" in d:
            demons_total += 1
        else:
            diff_counts[d] = diff_counts.get(d, 0) + 1

    diff_lines = []
    for d in ("Auto", "Easy", "Normal", "Hard", "Harder", "Insane"):
        if diff_counts.get(d):
            diff_lines.append(f"• {d}: <b>{diff_counts[d]}</b>")
    if demons_total > 0:
        diff_lines.append(f"• Demon: <b>{demons_total}</b>")
    for d, cnt in sorted(diff_counts.items()):
        if d not in ("Auto", "Easy", "Normal", "Hard", "Harder", "Insane") and cnt:
            diff_lines.append(f"• {d}: <b>{cnt}</b>")
    if diff_lines:
        sections.append("<b>По сложностям</b>\n<blockquote>" + "\n".join(diff_lines) + "</blockquote>")

    # Rate tier breakdown
    tier_counts: dict[str, int] = {}
    for e in entries:
        t = e.get("tier")
        if t:
            tier_counts[t] = tier_counts.get(t, 0) + 1

    tier_lines = []
    for t in TIER_ORDER:
        if tier_counts.get(t):
            tier_lines.append(f"• {t}: <b>{tier_counts[t]}</b>")
    for t, cnt in sorted(tier_counts.items()):
        if t not in TIER_ORDER and cnt:
            tier_lines.append(f"• {t}: <b>{cnt}</b>")
    if tier_lines:
        sections.append("<b>По оценкам:</b>\n<blockquote>" + "\n".join(tier_lines) + "</blockquote>")

    return "\n\n".join(sections)


def parse_thread_id(*env_names: str) -> int | None:
    """Return the first configured Telegram forum topic message_thread_id (> 1).
    In Telegram Bot API, omitting message_thread_id sends to the General topic (or a normal chat).
    """
    for name in env_names:
        val = os.environ.get(name, "").strip()
        if val.isdigit():
            tid = int(val)
            if tid > 1:
                return tid
    return None


def send_telegram(
    token: str,
    chat_id: str,
    text: str,
    button_url: str | None = None,
    thread_id: int | None = None,
) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload: dict = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if thread_id is not None and thread_id > 1:
        payload["message_thread_id"] = thread_id
    if button_url:
        payload["reply_markup"] = {
            "inline_keyboard": [[
                {"text": "🌐 Открыть в GDBrowser", "url": button_url}
            ]]
        }
    data = json.dumps(payload).encode("utf-8")
    backoffs = (2, 5, 10, 15)
    last_err: Exception | None = None
    for attempt in range(len(backoffs) + 1):
        try:
            req = urllib.request.Request(
                url,
                data=data,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=25) as resp:
                res = json.loads(resp.read().decode("utf-8"))
                if not res.get("ok"):
                    raise RuntimeError(f"Telegram API error: {res}")
                return
        except urllib.error.HTTPError as e:
            last_err = e
            wait_sec = backoffs[attempt] if attempt < len(backoffs) else None
            if e.code == 429:
                try:
                    body = json.loads(e.read().decode("utf-8", errors="replace"))
                    wait_sec = int(body.get("parameters", {}).get("retry_after", wait_sec or 10)) + 1
                except Exception:
                    pass
            elif e.code < 500:
                raise
            if attempt >= len(backoffs):
                raise
            print(f"[warn] send_telegram HTTP {e.code}, retrying in {wait_sec}s...", file=sys.stderr)
            time.sleep(wait_sec or 5)
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
            last_err = e
            if attempt >= len(backoffs):
                raise
            wait_sec = backoffs[attempt]
            print(f"[warn] send_telegram network error ({e}), retrying in {wait_sec}s...", file=sys.stderr)
            time.sleep(wait_sec)
    if last_err:
        raise last_err


def load_state() -> dict:
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_state(state: dict) -> None:
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)
        f.write("\n")


def send_test_topics(token: str, chat_id: str) -> int:
    """Send one formatted test message (using real production formatters) to every topic without touching state.json."""
    thread_daily = parse_thread_id("TG_THREAD_DAILY", "TG_THREAD_TIMELY")
    thread_weekly = parse_thread_id("TG_THREAD_WEEKLY", "TG_THREAD_TIMELY")
    thread_event = parse_thread_id("TG_THREAD_EVENT", "TG_THREAD_TIMELY")
    thread_rated = parse_thread_id("TG_THREAD_RATED")
    thread_gauntlets = parse_thread_id("TG_THREAD_GAUNTLETS")
    thread_mods = parse_thread_id("TG_THREAD_MODS")
    thread_stats = parse_thread_id("TG_THREAD_STATS", "TG_THREAD_RATED")

    daily = fetch_timely(0) or {
        "level_id": "154279802", "name": "TooThPastE", "author": "Author",
        "stars": 8, "is_platformer": False, "coins": 3, "verified_coins": True,
        "difficulty": "Insane", "rate_tier": "Featured", "daily_id": 3682,
    }
    weekly = fetch_timely(1) or {
        "level_id": "152862257", "name": "Paradox Of Pangea", "author": "Author",
        "stars": 10, "is_platformer": False, "coins": 3, "verified_coins": True,
        "difficulty": "Easy Demon", "rate_tier": "Epic", "daily_id": 100489,
    }
    event = fetch_timely(2) or {
        "level_id": "153036840", "name": "Sawdust", "author": "Author",
        "stars": 10, "is_platformer": False, "coins": 3, "verified_coins": True,
        "difficulty": "Medium Demon", "rate_tier": "Legendary", "daily_id": 200030,
    }
    rated = fetch_recent_rated(pages=1)
    sample_rated = rated[0] if rated else {
        "level_id": "154301921", "name": "Winter Blitz III", "author": "Tfor1",
        "stars": 10, "is_platformer": False, "coins": 3, "verified_coins": True,
        "difficulty": "Medium Demon", "rate_tier": "Legendary",
    }
    # If runner IP is temporarily blocked by Cloudflare during test, seed sample profile so blockquote card still renders
    for fallback_user in (
        daily.get("author"),
        weekly.get("author"),
        event.get("author"),
        sample_rated.get("author"),
        "Viprin",
    ):
        if fallback_user and fetch_player_profile(username=fallback_user) is None:
            _PROFILE_CACHE[f"u:{fallback_user.lower()}"] = {
                "username": fallback_user,
                "stars": 12030,
                "moons": 540,
                "user_coins": 1029,
                "secret_coins": 164,
                "demons": 312,
                "cp": 13,
            }
    gauntlets = fetch_gauntlets()
    if gauntlets:
        max_gid = max(gauntlets.keys())
        g_txt, g_btn = format_gauntlet_msg(max_gid, gauntlets[max_gid])
    else:
        sample_gauntlet_levels = [
            {"level_id": "27732941", "name": "OuterSpace", "author": "Nicki1202", "stars": 5, "is_platformer": False, "coins": 3, "difficulty": "Hard", "rate_tier": "Featured"},
            {"level_id": "27786218", "name": "First Race", "author": "Stamina", "stars": 5, "is_platformer": False, "coins": 3, "difficulty": "Hard", "rate_tier": "Featured"},
            {"level_id": "28200611", "name": "Shock", "author": "Danolex", "stars": 5, "is_platformer": False, "coins": 3, "difficulty": "Hard", "rate_tier": "Featured"},
            {"level_id": "27874270", "name": "Sonar", "author": "JerkRat", "stars": 5, "is_platformer": False, "coins": 3, "difficulty": "Hard", "rate_tier": "Featured"},
            {"level_id": "27880970", "name": "Magmatic Sanctuary", "author": "KaotikJumper", "stars": 6, "is_platformer": False, "coins": 3, "difficulty": "Harder", "rate_tier": "Featured"},
        ]
        g_txt, g_btn = format_gauntlet_msg(1, {"name": "Fire", "levels": [x["level_id"] for x in sample_gauntlet_levels]}, prefetched_levels=sample_gauntlet_levels)

    d_txt, d_btn = format_timely_msg("📅", "daily уровень", daily, "daily")
    w_txt, w_btn = format_timely_msg("😈", "weekly demon", weekly, "weekly")
    e_txt, e_btn = format_timely_msg("🎉", "event уровень", event, "event")
    r_txt, r_btn = format_rated_msgs([sample_rated])[0]

    now_ts = int(time.time())
    cur_day, _, _ = msk_period_keys(now_ts)
    sample_history = [
        {"id": "1", "ts": now_ts, "stars": 10, "plat": False, "coins": 3, "diff": "Extreme Demon", "tier": "Epic"},
        {"id": "2", "ts": now_ts, "stars": 8, "plat": True, "coins": 0, "diff": "Insane", "tier": "Featured"},
        {"id": "3", "ts": now_ts, "stars": 5, "plat": False, "coins": 2, "diff": "Hard", "tier": "Star Rate"},
        {"id": "4", "ts": now_ts, "stars": 10, "plat": False, "coins": 1, "diff": "Easy Demon", "tier": "Legendary"},
    ]
    s_txt = format_rated_stats_msg("day", cur_day, sample_history)

    m_txt, m_btn = format_moderator_changes(
        {},
        {"test": {"name": "Viprin", "roles": [1]}},
    )[0]

    items = [
        ("DAILY", thread_daily, f"🧪 <i>Тест темы Daily</i>\n\n{d_txt}", d_btn),
        ("WEEKLY", thread_weekly, f"🧪 <i>Тест темы Weekly</i>\n\n{w_txt}", w_btn),
        ("EVENT", thread_event, f"🧪 <i>Тест темы Event</i>\n\n{e_txt}", e_btn),
        ("RATED", thread_rated, f"🧪 <i>Тест темы Rated</i>\n\n{r_txt}", r_btn),
        ("STATS", thread_stats, f"🧪 <i>Тест темы Stats</i>\n\n{s_txt}", None),
        ("GAUNTLETS", thread_gauntlets, f"🧪 <i>Тест темы Gauntlets</i>\n\n{g_txt}", g_btn),
        ("MODS", thread_mods, f"🧪 <i>Тест темы Mods</i>\n\n{m_txt}", m_btn),
    ]

    failures = 0
    for idx, (label, tid, txt, btn) in enumerate(items):
        try:
            send_telegram(token, chat_id, txt, button_url=btn, thread_id=tid)
            print(f"[test] {label} (thread_id={tid or 'General'}) -> SENT")
        except Exception as e:
            failures += 1
            print(f"[test] {label} (thread_id={tid or 'General'}) -> FAIL: {e}", file=sys.stderr)
        if idx + 1 < len(items):
            time.sleep(2)

    print("[test] state.json untouched")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Fetch and print without sending Telegram or writing state")
    parser.add_argument("--test-topics", action="store_true", help="Send one formatted test message to each topic without touching state.json")
    args = parser.parse_args()

    token = os.environ.get("TG_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TG_CHAT_ID", "").strip()

    if not args.dry_run and (not token or not chat_id):
        print("ERROR: TG_BOT_TOKEN and TG_CHAT_ID environment variables are required.", file=sys.stderr)
        return 1

    if args.test_topics:
        return send_test_topics(token, chat_id)

    state = load_state()
    first_run = len(state) == 0

    daily = fetch_timely(0)
    weekly = fetch_timely(1)
    event = fetch_timely(2)
    gauntlets = fetch_gauntlets()
    rated = fetch_recent_rated(pages=2)
    moderators = fetch_moderators()

    print(f"Daily:      {daily}")
    print(f"Weekly:     {weekly}")
    print(f"Event:      {event}")
    print(f"Gauntlets:  {len(gauntlets)} total (max ID: {max(gauntlets.keys()) if gauntlets else None})")
    print(f"Rated:      {len(rated)} fetched (latest: {rated[0]['name'] if rated else None})")
    print(f"Moderators: {len(moderators)} tracked")

    thread_daily = parse_thread_id("TG_THREAD_DAILY", "TG_THREAD_TIMELY")
    thread_weekly = parse_thread_id("TG_THREAD_WEEKLY", "TG_THREAD_TIMELY")
    thread_event = parse_thread_id("TG_THREAD_EVENT", "TG_THREAD_TIMELY")
    thread_rated = parse_thread_id("TG_THREAD_RATED")
    thread_gauntlets = parse_thread_id("TG_THREAD_GAUNTLETS")
    thread_mods = parse_thread_id("TG_THREAD_MODS")
    thread_stats = parse_thread_id("TG_THREAD_STATS", "TG_THREAD_RATED")

    now_ts = int(time.time())
    cur_day, cur_week, cur_month = msk_period_keys(now_ts)

    # Each entry: (text, button_url, message_thread_id)
    messages: list[tuple[str, str | None, int | None]] = []
    new_state = dict(state)

    if first_run:
        if daily:
            new_state["daily_id"] = daily["daily_id"]
            if daily.get("level_id"):
                new_state["daily_level_id"] = daily["level_id"]
        if weekly:
            new_state["weekly_id"] = weekly["daily_id"]
            if weekly.get("level_id"):
                new_state["weekly_level_id"] = weekly["level_id"]
        if event:
            new_state["event_id"] = event["daily_id"]
            if event.get("level_id"):
                new_state["event_level_id"] = event["level_id"]
        if gauntlets:
            new_state["gauntlet_ids"] = sorted(gauntlets.keys())
        if rated:
            new_state["rated_ids"] = [lvl["level_id"] for lvl in rated if lvl.get("level_id")]
        new_state["rated_history"] = []
        new_state["last_stats_day"] = cur_day
        new_state["last_stats_week"] = cur_week
        new_state["last_stats_month"] = cur_month
        if len(moderators) >= 20:
            new_state["moderators"] = moderators

        summary_blocks = [
            "✅ <b>GD Notifier подключён!</b>\nТеперь я буду присылать уведомления о новых Daily, Weekly, Event, Gauntlet и оценённых уровнях.",
        ]
        if daily and daily.get("name"):
            d_route = f"daily/{daily['level_id']}/{daily['daily_id']}" if daily.get("level_id") and daily.get("daily_id") is not None else "daily"
            summary_blocks.append(format_level_block("☀️ Daily: ", daily, gdlink_route=d_route))
        if weekly and weekly.get("name"):
            w_route = f"weekly/{weekly['level_id']}/{weekly['daily_id']}" if weekly.get("level_id") and weekly.get("daily_id") is not None else "weekly"
            summary_blocks.append(format_level_block("😈 Weekly: ", weekly, gdlink_route=w_route))
        if event and event.get("name"):
            e_route = f"event/{event['level_id']}/{event['daily_id']}" if event.get("level_id") and event.get("daily_id") is not None else "event"
            summary_blocks.append(format_level_block("🎉 Event: ", event, gdlink_route=e_route))
        if rated:
            summary_blocks.append(format_level_block("⭐ Последний оценённый: ", rated[0], include_rate=True))
        if gauntlets:
            summary_blocks.append(f"🗺️ Гаунтлетов в базе: <b>{len(gauntlets)}</b>")
        messages.append(("\n\n".join(summary_blocks), "https://gdbrowser.com/", None))
    else:
        for t_type, key, lvl_key, emoji, label, slug, info, tid in (
            (0, "daily_id", "daily_level_id", "📅", "daily уровень", "daily", daily, thread_daily),
            (1, "weekly_id", "weekly_level_id", "😈", "weekly demon", "weekly", weekly, thread_weekly),
            (2, "event_id", "event_level_id", "🎉", "event уровень", "event", event, thread_event),
        ):
            if not info:
                continue
            cur_did = normalize_timely_id(t_type, info.get("daily_id"))
            old_did = normalize_timely_id(t_type, state.get(key))
            cur_lid = str(info["level_id"]) if info.get("level_id") else None
            old_lid = str(state[lvl_key]) if state.get(lvl_key) else None

            # Always backfill level_id in state without sending if daily_id matches
            same_did = (cur_did is not None and old_did is not None and cur_did == old_did)
            same_lid = (cur_lid is not None and old_lid is not None and cur_lid == old_lid)

            if same_did or same_lid or (cur_did is None and old_lid is None):
                if cur_did is not None and state.get(key) != cur_did:
                    new_state[key] = cur_did
                if cur_lid and state.get(lvl_key) != cur_lid:
                    new_state[lvl_key] = cur_lid
            elif cur_did is not None or cur_lid is not None:
                if cur_did is not None:
                    new_state[key] = cur_did
                if cur_lid:
                    new_state[lvl_key] = cur_lid
                txt, btn = format_timely_msg(emoji, label, info, slug)
                messages.append((txt, btn, tid))

        if gauntlets:
            old_ids = set(state.get("gauntlet_ids", []))
            cur_ids = sorted(gauntlets.keys())
            if not old_ids:
                new_state["gauntlet_ids"] = cur_ids
            else:
                added = [gid for gid in cur_ids if gid not in old_ids]
                if added:
                    new_state["gauntlet_ids"] = cur_ids
                    for gid in added:
                        txt, btn = format_gauntlet_msg(gid, gauntlets[gid])
                        messages.append((txt, btn, thread_gauntlets))

        # Prune old rated_history entries (> 45 days) and prepare list
        history: list[dict] = [
            e for e in state.get("rated_history", [])
            if isinstance(e, dict) and isinstance(e.get("ts"), (int, float))
            and e["ts"] >= now_ts - HISTORY_RETENTION_SEC
        ]
        history_ids = {str(e.get("id")) for e in history if e.get("id")}

        if rated:
            old_rated = set(state.get("rated_ids", []))
            if not old_rated:
                new_state["rated_ids"] = [lvl["level_id"] for lvl in rated if lvl.get("level_id")]
            else:
                newly_rated = [lvl for lvl in rated if lvl.get("level_id") and lvl["level_id"] not in old_rated]
                if newly_rated:
                    merged_ids = [lvl["level_id"] for lvl in rated if lvl.get("level_id")]
                    for oid in state.get("rated_ids", []):
                        if oid not in merged_ids and len(merged_ids) < 100:
                            merged_ids.append(oid)
                    new_state["rated_ids"] = merged_ids
                    for lvl in newly_rated:
                        lid = str(lvl["level_id"])
                        if lid not in history_ids:
                            history_ids.add(lid)
                            history.append({
                                "id": lid,
                                "ts": now_ts,
                                "stars": int(lvl.get("stars") or 0),
                                "plat": bool(lvl.get("is_platformer")),
                                "coins": int(lvl.get("coins") or 0),
                                "diff": lvl.get("difficulty") or "N/A",
                                "tier": lvl.get("rate_tier"),
                            })
                    for txt, btn in format_rated_msgs(newly_rated):
                        messages.append((txt, btn, thread_rated))

        # Check period rollovers (day / week / month in MSK) for rated stats summaries
        for period, state_key, cur_key in (
            ("day", "last_stats_day", cur_day),
            ("week", "last_stats_week", cur_week),
            ("month", "last_stats_month", cur_month),
        ):
            old_key = state.get(state_key)
            if not old_key:
                new_state[state_key] = cur_key
            elif old_key != cur_key:
                new_state[state_key] = cur_key
                stats_msg = format_rated_stats_msg(period, old_key, history)
                messages.append((stats_msg, None, thread_stats))

        if history != state.get("rated_history", []):
            new_state["rated_history"] = history

        if len(moderators) >= 20:
            old_mods = state.get("moderators")
            if not old_mods:
                # First run after enabling moderator tracking: save baseline without spamming
                new_state["moderators"] = moderators
            else:
                mod_msgs = format_moderator_changes(old_mods, moderators)
                if mod_msgs:
                    new_state["moderators"] = moderators
                    for txt, btn in mod_msgs:
                        messages.append((txt, btn, thread_mods))

    if args.dry_run:
        print("\n--- DRY RUN MESSAGES ---")
        for text, btn, tid in messages:
            if tid:
                print(f"[Topic thread_id={tid}]")
            print(text)
            if btn:
                print(f"[Button: 🌐 Открыть в GDBrowser -> {btn}]")
            print("---")
        return 0

    for idx, (msg, btn_url, tid) in enumerate(messages):
        send_telegram(token, chat_id, msg, button_url=btn_url, thread_id=tid)
        print(f"Sent Telegram notification (thread_id={tid}).")
        if idx + 1 < len(messages):
            time.sleep(5)

    if new_state != state:
        save_state(new_state)
        print("Updated state.json.")
    else:
        print("No changes detected.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
