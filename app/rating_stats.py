"""Aggregate match records and verified MJAI hand events for the report."""

import re
from dataclasses import dataclass, fields
from statistics import fmean

from rating_paths import LEGACY_HISTORY, cache_child
from rating_sources import encoded_id, read_json


@dataclass
class HandStats:
    hands: int = 0
    wins: int = 0
    deal_ins: int = 0
    tsumo: int = 0
    dama: int = 0
    draws: int = 0
    exhaustive: int = 0
    tenpai: int = 0
    tenpai_known: int = 0
    calls: int = 0
    riichi: int = 0
    win_turns: int = 0
    win_points: int = 0
    win_points_n: int = 0
    deal_points: int = 0
    deal_points_n: int = 0


def rate(numerator, denominator):
    return numerator / denominator if denominator else None


def mean(values):
    values = [v for v in values if v is not None]
    return fmean(values) if values else None


def base_points(text, tsumo, seats):
    match = re.search(r"(\d+)(?:[-–](\d+))?点(∀)?$", text)
    if not match:
        return None
    a, b, all_pay = match.groups()
    if not tsumo:
        return int(a) if b is None and not all_pay else None
    if all_pay and b is None:
        return (seats - 1) * int(a)
    if b is not None and not all_pay:
        return (seats - 2) * int(a) + int(b)
    return None


def count_hands(events, actor, raw_hands=None):
    if not events or events[0]["type"] != "start_game" or events[-1]["type"] != "end_game":
        raise ValueError("MJAI 缺少开场或终局")
    stats = HandStats()
    hand = None
    for event in events[1:]:
        kind = event["type"]
        if kind == "start_kyoku":
            if hand is not None:
                raise ValueError("MJAI 小局未正常结束")
            hand = []
            seats = len(event["scores"])
        elif kind == "end_kyoku":
            if hand is None:
                raise ValueError("MJAI 小局缺少起始事件")
            index = stats.hands
            finish = raw_hands[index][-1] if raw_hands is not None and index < len(raw_hands) else None
            count_hand(stats, hand, actor, seats, finish)
            hand = None
        elif hand is not None:
            hand.append(event)
    if hand is not None or not stats.hands or (raw_hands is not None and len(raw_hands) != stats.hands):
        raise ValueError("MJAI 小局数与原始记录不符")
    return stats


def count_hand(stats, events, actor, seats, finish):
    own = [event["type"] for event in events if event.get("actor") == actor]
    wins = [event for event in events if event["type"] == "hora"]
    draws = [event for event in events if event["type"] == "ryukyoku"]
    if bool(wins) == bool(draws) or len(draws) > 1:
        raise ValueError("MJAI 小局缺少唯一结算")
    won = any(event["actor"] == actor for event in wins)
    dealt = any(event["target"] == actor and event["actor"] != actor for event in wins)
    called = any(kind in ("chi", "pon", "daiminkan", "kakan") for kind in own)
    reached = "reach_accepted" in own
    stats.hands += 1
    stats.calls += called
    stats.riichi += reached
    stats.wins += won
    stats.deal_ins += dealt
    if won:
        stats.tsumo += any(event["actor"] == event["target"] == actor for event in wins)
        stats.dama += not called and "reach" not in own
        stats.win_turns += own.count("dahai") + 1
    if draws:
        stats.draws += 1
        if finish and finish[0] == "流局":
            stats.exhaustive += 1
            deltas = draws[0].get("deltas")
            if deltas and len(deltas) == seats and sum(deltas) == 0 and any(deltas):
                stats.tenpai_known += 1
                stats.tenpai += deltas[actor] > 0
            elif reached:
                stats.tenpai_known += 1
                stats.tenpai += 1
    if wins and finish and finish[0] == "和了":
        expected = {(event["actor"], event["target"]) for event in wins}
        details = finish[2::2]
        if len(details) != len(wins) or {(row[0], row[1]) for row in details} != expected:
            raise ValueError("和牌座位与 Tenhou 结算不符")
        for winner, payer, _liability, text, *_ in details:
            points = base_points(text, winner == payer, seats)
            if points is not None and winner == actor:
                stats.win_points += points
                stats.win_points_n += 1
            elif points is not None and payer == actor:
                stats.deal_points += points
                stats.deal_points_n += 1


TECH_METRICS = (
    ("win_rate", "和牌率", "和牌小局 / 已核验小局"),
    ("deal_rate", "放铳率", "放铳小局 / 已核验小局。双响计一个小局"),
    ("tsumo_rate", "自摸率", "自摸和牌 / 和牌小局"),
    ("dama_rate", "默听率", "门清且未宣告立直的和牌 / 和牌小局"),
    ("draw_rate", "流局率", "荒牌与途中流局 / 已核验小局"),
    ("tenpai_rate", "流听率", "听牌 / 可判定的荒牌流局。依据流局罚符或已成立立直"),
    ("call_rate", "副露率", "有吃、碰或明杠的小局 / 已核验小局"),
    ("riichi_rate", "立直率", "已成立立直的小局 / 已核验小局"),
    ("bust_rate", "被飞率", "终局点数为负的对局 / 有终局点数的对局"),
    ("avg_turn", "和了巡数", "和牌前本人打牌次数加一，再按和牌小局平均"),
    ("avg_win", "平均打点", "Tenhou 和牌结算的本体点数，按和牌次数平均，不计本场与立直棒"),
    ("avg_deal", "平均铳点", "Tenhou 荣和结算的本体点数，按放铳给各和牌者的次数平均，不计本场与立直棒"),
)


def summarize(rows, seats):
    hands = HandStats(**{f.name: sum(row["hand_stats"][f.name] for row in rows if row["hand_stats"] is not None)
                         for f in fields(HandStats)})
    ranks = [row["rank"] for row in rows if row["rank"] in range(1, seats + 1)]
    scores = [row["score"] for row in rows if row["score"] is not None]
    changes = [row["pt_delta"] for row in rows if row["pt_delta"] is not None]
    decision_count = 0
    decision_matches = 0
    for row in rows:
        tally = re.fullmatch(r"(\d+)/(\d+)", row["accordance_detail"] or "")
        if row["reviewed"]:
            decision_count += row["reviewed"]
            decision_matches += 1
        elif tally and int(tally[1]) <= int(tally[2]):
            decision_count += int(tally[2])
            decision_matches += 1
    reviewed = sum(row["reviewed"] for row in rows if row["reviewed"] and row["bad5"] is not None
                   and row["bad10"] is not None)
    bad5 = sum(row["bad5"] for row in rows if row["reviewed"] and row["bad5"] is not None and row["bad10"] is not None)
    bad10 = sum(row["bad10"] for row in rows if row["reviewed"] and row["bad5"] is not None and row["bad10"] is not None)
    return {
        "matches": len(rows), "scored": sum(row["rating"] is not None for row in rows),
        "rating": mean(row["rating"] for row in rows), "agreement": mean(row["accordance"] for row in rows),
        "agreement_count": sum(row["accordance"] is not None for row in rows),
        "decision_count": decision_count, "decision_matches": decision_matches,
        "bad_move_matches": sum(bool(row["reviewed"]) and row["bad5"] is not None and row["bad10"] is not None
                                for row in rows),
        "bad_move_decisions": reviewed, "bad5_count": bad5, "bad10_count": bad10,
        "bad5_rate": rate(bad5, reviewed), "bad10_rate": rate(bad10, reviewed),
        "rank_count": len(ranks), "rank_distribution": [rate(ranks.count(n), len(ranks)) for n in range(1, seats + 1)],
        "avg_rank": mean(ranks), "top2": rate(sum(r <= 2 for r in ranks), len(ranks)),
        "avoid_last": rate(sum(r != seats for r in ranks), len(ranks)), "average_final_score": mean(scores),
        "pt_count": len(changes), "pt_total_known": sum(changes) if changes else None,
        "hands_matches": sum(row["hand_stats"] is not None for row in rows), "hand_counts": vars(hands),
        "win_rate": rate(hands.wins, hands.hands), "deal_rate": rate(hands.deal_ins, hands.hands),
        "tsumo_rate": rate(hands.tsumo, hands.wins), "dama_rate": rate(hands.dama, hands.wins),
        "draw_rate": rate(hands.draws, hands.hands), "tenpai_rate": rate(hands.tenpai, hands.tenpai_known),
        "call_rate": rate(hands.calls, hands.hands), "riichi_rate": rate(hands.riichi, hands.hands),
        "bust_rate": rate(sum(score < 0 for score in scores), len(scores)),
        "avg_turn": rate(hands.win_turns, hands.wins), "avg_win": rate(hands.win_points, hands.win_points_n),
        "avg_deal": rate(hands.deal_points, hands.deal_points_n),
    }


def load_hand_stats(game, uid, folder, model_folder):
    filename = f"{game.uuid}.json"
    raw_file = cache_child(model_folder, "牌谱", str(uid), filename)
    candidates = [cache_child(folder.resolve(), "逐局检讨", filename),
                  cache_child(model_folder, "逐局检讨", str(uid), filename)]
    if model_folder.name == "4.1b" and LEGACY_HISTORY:
        candidates.append(cache_child(LEGACY_HISTORY, "results", "majsoul", f"a{encoded_id(uid)}",
                                      "4.1b", f"mode_{game.mode_id}", filename))
    path = next((path for path in candidates if path.is_file()), None)
    if path is None:
        return None, "缺少完整 MJAI 事件"
    try:
        detail = read_json(path)
        actor = detail.get("player_id")
        if type(actor) is not int or actor not in range(4) or (game.seat is not None and actor != game.seat):
            raise ValueError("检讨记录座位与对局不符")
        raw = read_json(raw_file) if raw_file.exists() else None
        if raw and raw.get("_target_actor") not in (None, actor):
            raise ValueError("原始牌谱视角与检讨记录不符")
        split = detail.get("split_logs") or []
        hands = raw["log"] if raw else [hand for part in split for hand in part["log"]] or None
        return vars(count_hands(detail["mjai_log"], actor, hands)), None
    except (ValueError, OSError, IndexError, KeyError, TypeError) as exc:
        return None, f"技术统计无法核对（{exc}）"
