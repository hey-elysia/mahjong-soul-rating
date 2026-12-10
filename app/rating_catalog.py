"""Resolve a player and obtain a reusable, room-scoped replay catalog."""

import asyncio
import re
import time
from dataclasses import asdict

from mahjong_rating import MODE_FULL, Game, to_game
from rating_paths import OUTPUTS as ROOT
from rating_review import ServicePause
from rating_sources import Koromo, UUID, encoded_id, read_json, validate_game_rows, write_json

CATALOG = ROOT / "牌谱清单"


class NoMatchingGames(ValueError):
    pass


def snapshots(ident, modes, emit):
    matches = []
    for path in CATALOG.glob("*.json"):
        try:
            row = read_json(path)
            if ident in (str(row["uid"]), row["nickname"]) and set(modes) <= set(row["modes"]):
                validate_selection(row)
                matches.append(row)
        except (OSError, TypeError, ValueError, KeyError):
            if ident.isdecimal() and path.name.startswith(f"{ident}-"):
                emit(f"本机对局清单读取失败（{path.name}）。将使用其他可用缓存。")
            continue
    if len({row["uid"] for row in matches}) > 1:
        raise ValueError("本机缓存有重名玩家，请输入数字 UID。")
    return sorted(matches, key=lambda row: row["checked_at"], reverse=True)


def validate_selection(row):
    if type(row["uid"]) is not int or row["uid"] < 1:
        raise ValueError("清单 UID 无效。")
    if any(type(mode) is not int or mode not in MODE_FULL for mode in row["modes"]):
        raise ValueError("清单房间无效。")
    validate_game_rows(row["games"], row["modes"])


def pick(row, modes, count):
    validate_selection(row)
    games = [Game(**record) for record in row["games"] if record["mode_id"] in modes]
    return (row["uid"], row["nickname"], games[:count], row["stats"], row["source"])


def saved_tasks(ident, modes, count, emit):
    from rating_local import LOCAL_MODEL, LOCAL_OUTPUTS

    for path in LOCAL_OUTPUTS.glob("*/results.json"):
        try:
            row = read_json(path)
            if (row.get("model") == LOCAL_MODEL and ident in (str(row["uid"]), row["nickname"])
                    and set(modes) <= set(row["modes"])):
                yield pick(row, modes, count)
        except (OSError, ValueError, TypeError, KeyError):
            if ident.isdecimal() and path.parent.name.startswith(f"{ident}-"):
                emit(f"本机历史任务读取失败（{path.parent.name}）。将使用其他可用缓存。")
            continue


def cache_selection(uid, name, modes, games, stats, source):
    CATALOG.mkdir(parents=True, exist_ok=True)
    from rating_workflow import job_lock

    path = CATALOG / f"{uid}-{'-'.join(str(mode) for mode in modes)}.json"
    with job_lock(CATALOG):
        if path.is_file():
            previous = read_json(path)
            validate_selection(previous)
            if previous["uid"] != uid or previous["modes"] != modes:
                raise ValueError("历史清单与当前账号或房间不符。")
            items = {item["uuid"]: Game(**item) for item in previous["games"]}
            for game in games:
                if game.uuid in items and game.pt_delta is None:
                    game.pt_delta = items[game.uuid].pt_delta
                items[game.uuid] = game
            games = list(items.values())
            stats = previous.get("stats", {}) | stats
        games.sort(key=lambda game: (game.start_time or 0, game.uuid), reverse=True)
        row = {"uid": uid, "nickname": name, "modes": modes, "games": [asdict(game) for game in games],
               "stats": stats, "source": source, "checked_at": time.time()}
        write_json(path, row)
    return row


async def koromo_selection(ident, modes, count, credentials, paused, emit):
    ROOT.mkdir(parents=True, exist_ok=True)
    client = Koromo(modes, ROOT / "koromo-access.json", credentials, paused, emit)
    uid, name = await client.resolve(ident)
    rows = await client.records_api(uid, count)
    if not rows:
        raise NoMatchingGames("牌谱屋成功返回空列表。所选玩家和房间目前没有可列出的对局。")
    unique = {}
    for item in rows:
        uuid = item.get("uuid") or ""
        if item.get("_masked") or item.get("modeId") not in modes or not re.fullmatch(UUID, uuid, re.I):
            continue
        game = to_game(item, uid)
        if game is None:
            continue
        player = next(p for p in item["players"] if str(p["accountId"]) == str(uid))
        name = player.get("nickname") or name
        unique[game.uuid] = game
    if not unique:
        raise ServicePause("牌谱屋没有返回可用的分享记录。可从本机已保存任务或分享链接 TXT 继续。")
    catalog = cache_selection(uid, name, modes, list(unique.values()), {}, "牌谱屋 API")
    try:
        stats = await client.overview(uid, min(game.start_time for game in unique.values()) * 1000, compact=True)
    except (ServicePause, OSError, ValueError) as exc:
        emit(f"已保存 {len(catalog['games'])} 场历史对局。战绩概览未刷新。{exc}")
        return catalog
    name = (stats.get("all") or {}).get("nickname") or name
    return cache_selection(uid, name, modes, list(unique.values()), stats, "牌谱屋 API")


def own_selection(ident, modes, count, login, engine, paused):
    profile = engine.open_session(login) or {}
    uid, name = profile.get("uid"), profile.get("nickname")
    if not uid or ident not in (str(uid), name):
        return None
    games = {}
    offset = 0
    while offset < 1000 and len(games) < count and not paused():
        page = engine.request({"uid": uid, "list_start": offset})
        for item in page["rows"]:
            uuid, mode = item["uuid"], item["mode"]
            if mode not in modes or not re.fullmatch(UUID, uuid, re.I):
                continue
            url = f"https://game.maj-soul.com/1/?paipu={uuid}_a{encoded_id(uid)}"
            games[uuid] = Game(uuid, mode, item["start_time"], item["seat"], item.get("rank"), item["score"], url,
                               item.get("pt_delta"))
        offset += page["received"]
        if not page["received"] or offset >= page["total"]:
            break
    if not games:
        return None
    level = profile["level3" if min(modes) >= 21 else "level4"]
    return cache_selection(uid, name, modes, list(games.values()),
                           {"all": {"level": level}, "now": profile["observed_at"] * 1000}, "雀魂官方本人记录")


def official_profile(engine, login, expected_uid, status_path, emit):
    from rating_local import ReplayFetchError

    if not login:
        raise ReplayFetchError("请由账号本人在本机取谱窗口登录。", provider="雀魂国服",
                               stage="登录雀魂", code="LOGIN_REQUIRED")
    profile = engine.open_session(login) or {}
    uid, name, region = profile.get("uid"), profile.get("nickname"), profile.get("region")
    if (type(uid) is not int or uid <= 0 or not isinstance(name, str) or not name.strip() or region != "CN"
            or (expected_uid is not None and uid != expected_uid)):
        raise ReplayFetchError("账号身份未通过本次任务核对。", provider="雀魂国服",
                               stage="核对账号", code="PROFILE_MISMATCH")
    write_json(status_path, {"stage": "账号已核对", "uid": uid, "nickname": name, "region": region})
    emit(f"登录已核对 · {name}（UID {uid}）· 国服（CN）")
    return profile


def official_selection(engine, login, modes, count, expected_uid, status_path, emit, paused):
    from rating_local import ReplayFetchError

    profile = official_profile(engine, login, expected_uid, status_path, emit)
    uid, name = profile["uid"], profile["nickname"]
    audit = read_json(status_path) | {"stage": "获取雀魂历史列表"}
    write_json(status_path, audit)
    games = {}
    offsets = set()
    offset = 0
    while not paused():
        page = engine.request({"uid": uid, "list_start": offset})
        signature = tuple(row["uuid"] for row in page["rows"])
        if page["received"] and signature in offsets:
            raise ReplayFetchError("官方历史分页重复，无法核定最近场次。", provider="雀魂国服",
                                   stage="获取雀魂历史列表", code="REPEATED_PAGE")
        offsets.add(signature)
        for row in page["rows"]:
            uuid, mode, stamp = row["uuid"], row["mode"], row["start_time"]
            if mode not in modes or row["players"] != 4 or not stamp or not re.fullmatch(UUID, uuid, re.I):
                continue
            url = f"https://game.maj-soul.com/1/?paipu={uuid}_a{encoded_id(uid)}"
            games[uuid] = Game(uuid, mode, stamp, row["seat"], row["rank"], row["score"], url, row["pt_delta"])
        offset += page["received"]
        write_json(status_path, audit | {"official_records_read": offset, "eligible_found": len(games)})
        if not page["received"] or (page["total"] and offset >= page["total"]):
            break
    if paused():
        raise ReplayFetchError("已暂停官方历史查询。", provider="雀魂国服", stage="获取雀魂历史列表")
    if not games:
        raise NoMatchingGames("官方历史没有符合条件的对局。")
    ordered = sorted(games.values(), key=lambda game: (game.start_time, game.uuid), reverse=True)[:count]
    stats = {"all": {"level": profile["level4"]}, "now": profile["observed_at"] * 1000}
    return uid, name, ordered, stats, "雀魂官方本人记录", {}


def select_player(ident, modes, count, *, fresh, offline, login, engine, credentials, emit, paused):
    from rating_local import cached_games

    candidates = [pick(row, modes, count) for row in snapshots(ident, modes, emit)]
    candidates.extend(saved_tasks(ident, modes, count, emit))
    try:
        uid, name, games, known = cached_games(ident, modes, count, allow_partial=True)
        candidates.append((uid, name, games, {}, "已核验历史清单"))
    except ValueError:
        known = {}
    if len({row[0] for row in candidates}) > 1:
        raise ValueError("本机有重名玩家，请使用数字 UID。")
    candidates = [row for row in candidates if row[2]]
    best = max(candidates, key=lambda row: (len(row[2]), row[2][0].start_time or 0), default=None)
    if offline or (best and len(best[2]) >= count and not fresh):
        if not best:
            raise ValueError("本机没有此玩家和房间的缓存清单。已有任务请用「继续历史任务」。")
        return (*best, known)
    online = None
    if login:
        try:
            online = own_selection(ident, modes, count, login, engine(), paused)
        except (OSError, RuntimeError, ValueError) as exc:
            emit(f"雀魂本人历史清单不可用。{exc}")
    try:
        if online is None:
            online = asyncio.run(koromo_selection(ident, modes, count, credentials, paused, emit))
    except NoMatchingGames as exc:
        if best:
            emit(f"采用本机缓存 {len(best[2])} 场。{exc}")
            return (*best, known)
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        if best:
            emit(f"采用本机缓存 {len(best[2])} 场。{exc}")
            return (*best, known)
        raise ServicePause(f"历史对局查询失败。{exc}") from None
    uid, name, games, stats, source = pick(online, modes, count)
    if best and best[0] == uid and len(games) < count:
        older = {game.uuid: game for game in best[2]}
        older.update((game.uuid, game) for game in games)
        games = sorted(older.values(), key=lambda game: (game.start_time or 0, game.uuid), reverse=True)[:count]
        source += "与历史缓存"
    return uid, name, games, stats, source, known
