"""Build one data model for the dashboard and its tabular exports."""

from dataclasses import asdict
from datetime import datetime
from zoneinfo import ZoneInfo

from mahjong_rating import MODE_BY_ID, level_info
from rating_metadata import load_metadata
from rating_paths import LEGACY_HISTORY, cache_child
from rating_sources import read_json
from rating_stats import TECH_METRICS, load_hand_stats, rate, summarize

CHINA = ZoneInfo("Asia/Shanghai")


def room_name(mode):
    label = MODE_BY_ID.get(mode, str(mode)).removeprefix("三")
    if not label.endswith("东"):
        label += "南"
    return ("三麻" if mode >= 21 else "四麻") + label


def snapshot(uid, nickname, seats, state, metadata):
    official = metadata.get("profile", {})
    current = official.get(f"level{seats}", {}) if official.get("uid") == uid else {}
    if current.get("id"):
        return current | {"source": "雀魂登录快照", "observed_at": official.get("observed_at"), "current": True}
    source = state.get("stats", {})
    level = (source.get("all") or {}).get("level") or {}
    if level.get("id"):
        origin = "雀魂登录快照" if state["source"].startswith("雀魂官方") else "牌谱屋档案"
        return level | {"source": origin, "observed_at": (source.get("now") or 0) / 1000 or None,
                        "current": True}
    history = (LEGACY_HISTORY / "state" / "jobs").glob("*.json") if LEGACY_HISTORY else ()
    for path in sorted(history, key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = read_json(path)
            games = data.get("spec", {}).get("modes") or []
            if not games or any((mode >= 21) != (seats == 3) for mode in games):
                continue
            groups = data.get("groups", {}).values()
            level = next((g.get("profile", {}).get("level") for g in groups if g.get("account") == uid
                          and g.get("name") == nickname and g.get("profile", {}).get("level")), None)
            if level and level.get("id"):
                return level | {"current": False, "source": "历史清单档案"}
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return {"current": False, "source": "未获取"}


def build_report(folder, state, games):
    uid, name, modes = state["uid"], state["nickname"], state["modes"]
    seats = 3 if min(modes) >= 21 else 4
    from rating_workflow import OUTPUTS
    model_folder = cache_child(OUTPUTS, state["model"])
    metadata = load_metadata(uid)
    profile = snapshot(uid, name, seats, state, metadata)
    if profile.get("id"):
        label, cap = level_info(profile["id"])
        profile |= {"label": "雀" + label if label.startswith(("豪", "圣")) else label, "max_score": cap}
    rows = []
    for g in sorted(reversed(games), key=lambda game: game.start_time or 0):
        item = asdict(g)
        item["when"] = g.when
        item["room"] = room_name(g.mode_id)
        item["rating_status"] = "已评分" if g.rating is not None else (g.error or "缺失")
        reliable = metadata.get("games", {}).get(g.uuid, {})
        raw_path = cache_child(model_folder, "牌谱", str(uid), f"{g.uuid}.json")
        if not reliable and raw_path.exists():
            try:
                reliable = read_json(raw_path).get("_rating_meta") or {}
            except (ValueError, OSError):
                pass
        if (reliable.get("uuid") == g.uuid and reliable.get("uid") == uid and reliable.get("mode") == g.mode_id
                and (g.seat is None or reliable.get("seat") == g.seat)
                and (g.score is None or reliable.get("score") == g.score)):
            item["rank_at_game"] = reliable.get("level")
            if type(reliable.get("pt_delta")) is int:
                item["pt_delta"] = reliable["pt_delta"]
                item["pt_source"] = reliable.get("source") or "雀魂官方 grading_score"
                if reliable.get("pt_evidence"):
                    item["pt_evidence"] = reliable["pt_evidence"]
        if "pt_source" not in item:
            item["pt_source"] = None
            if item["pt_delta"] is not None:
                origin = state["source"]
                item["pt_source"] = ("牌谱屋 gradingScore" if origin.startswith("牌谱屋") else
                                     "雀魂官方 grading_score" if origin.startswith("雀魂官方") else "历史清单 / 导入字段")
        item["bad5_rate"] = g.bad5 / g.reviewed if g.reviewed and g.bad5 is not None else None
        item["bad10_rate"] = g.bad10 / g.reviewed if g.reviewed and g.bad10 is not None else None
        item["hand_stats"], item["hand_status"] = load_hand_stats(g, uid, folder, model_folder)
        hands = item["hand_stats"] or {}
        for metric, numerator in (("win_rate", "wins"), ("deal_rate", "deal_ins"),
                                  ("riichi_rate", "riichi"), ("call_rate", "calls")):
            item[metric] = rate(hands.get(numerator, 0), hands.get("hands", 0))
        rows.append(item)
    split = len(rows) // 2
    comparison = [[f"前 {split} 场", summarize(rows[:split], seats)],
                  [f"后 {len(rows) - split} 场", summarize(rows[split:], seats)]] if split else []
    all_stats = (state.get("stats", {}).get("all") or {})
    overall = all_stats.get("rank_rates")
    if not isinstance(overall, list) or len(overall) < seats or any(
            not isinstance(value, (int, float)) or not 0 <= value <= 1 for value in overall[:seats]):
        overall = None
    stamps = [row["start_time"] for row in rows if row["start_time"] is not None]
    return {"schema": 1, "uid": uid, "nickname": name, "rooms": [room_name(mode) for mode in modes],
            "model_id": state["model"], "model": "Mortal " + state.get("model_label", state["model"]),
            "source": state["source"], "wanted": state.get("wanted", len(rows)), "seats": seats,
            "first_time": min(stamps, default=None), "last_time": max(stamps, default=None),
            "latest": next((row for row in reversed(rows) if row["start_time"] is not None), rows[-1] if rows else None),
            "profile": profile, "pt_status": metadata.get("last_error"),
            "overview": summarize(rows, seats), "comparison": comparison, "games": rows,
            "overall_rank_distribution": overall[:seats] if overall else None,
            "overall_count": all_stats.get("count") if overall else None,
            "definitions": {key: {"label": label, "method": method} for key, label, method in TECH_METRICS}}


def beijing(stamp, fmt="%Y-%m-%d %H:%M"):
    return datetime.fromtimestamp(stamp, CHINA).strftime(fmt) if stamp else "未获取"


def display(value, format_spec=".1f"):
    return format(value, format_spec) if value is not None else "暂缺"
