"""Coordinate scoring, checkpoints and report export."""

import argparse
import asyncio
import os
import pathlib
import re
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from zoneinfo import ZoneInfo

import mahjong_rating as rating
from rating_paths import OUTPUTS, ROOT, cache_child
from rating_review import MODEL, ServicePause, apply_report, review_game
from rating_sources import SITE, UUID, Koromo, read_json, replay_link, validate_game_rows, write_json

CHINA = ZoneInfo("Asia/Shanghai")
SOUTH_ROOMS = {9, 12, 16}


class CheckpointError(ValueError):
    pass


@contextmanager
def job_lock(folder):
    with cache_child(folder.resolve(), ".lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise ValueError("该任务正在另一窗口运行。") from None
        yield


def player_page(ident, modes):
    group = ".".join(map(str, modes))
    return f"{SITE}/player/{ident}/{group}" if ident.isascii() and ident.isdecimal() else SITE


def import_games(path, uid, mode, count):
    content = pathlib.Path(path).read_bytes()
    try:
        lines = content.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError:
        lines = content.decode("gb18030").splitlines()
    games = {}
    for index, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            url, date, rank, score, pt = (line.split("|") + [""] * 4)[:5]
            uuid, url = replay_link(url, uid)
            stamp = int(datetime.fromisoformat(date).replace(tzinfo=CHINA).timestamp()) if date else None
            game = rating.Game(uuid, mode, stamp, None, int(rank) if rank else None,
                               int(score) if score else None, url, int(pt) if pt else None)
        except ValueError as exc:
            raise ValueError(f"牌谱文件第 {index} 行有误。{exc}") from None
        games.setdefault(uuid, game)
    return list(games.values())[:count]


def export(folder, state, games, show=False, *, comprehensive_only=False, svg=False):
    from rating_export import export_comprehensive

    report = export_comprehensive(folder, state, games, svg=svg)
    if show:
        rating.open_file(report)
    if comprehensive_only:
        return
    uid = state["uid"]
    nickname = state["nickname"]
    modes = state["modes"]
    mode_names = "/".join(rating.MODE_FULL[m] for m in modes)
    stats = state["stats"] | {"nickname": nickname}
    ranks = [g.rank for g in games if g.rank is not None]
    recent = {"count": len(games)}
    if ranks and len(ranks) == len(games):
        recent["rank_rates"] = [ranks.count(i) / len(ranks) for i in range(1, 4 if min(modes) >= 21 else 5)]
        recent["avg_rank"] = sum(ranks) / len(ranks)
    stats["recent"] = stats.get("recent") or recent
    overview = rating.format_overview(stats, games, mode_names, uid)
    if state["source"] == "链接导入":
        overview.insert(3, "来源  手动导入的历史牌谱")
    if state.get("model_label"):
        overview.insert(3, f"模型  Mortal {state['model_label']}")
        if state["source"] == "已核验历史清单":
            start, end = games[-1].when[:10], games[0].when[:10]
            dates = start if start == end else f"{start} 至 {end}"
            overview.insert(4, f"取样  历史清单 {dates}（北京时间）")
    samples = [g for g in games if g.reviewed]
    if samples:
        n = sum(g.reviewed for g in samples)
        overview.extend([
            f"5% 恶手率 {sum(g.bad5 for g in samples) / n:.2%}",
            f"10% 恶手率 {sum(g.bad10 for g in samples) / n:.2%}",
            f"恶手统计覆盖 {len(samples)}/{len(games)} 场，{n} 次决策",
        ])
    (folder / f"summary_{uid}.txt").write_text("\n".join(overview) + "\n", encoding="utf-8")
    rating.write_csv(games, folder / f"rating_{uid}.csv")
    if not any(game.rating is not None for game in games):
        return
    png = folder / f"rating_{uid}.png"
    level = (state["stats"].get("all") or {}).get("level") or {}
    all_four_player_rooms = {mode for mode in rating.MODE_FULL if mode < 21}
    score = level.get("score") if set(modes) == all_four_player_rooms else None
    rating.draw_chart(games, uid, nickname, overview, score, rating.level_info(level.get("id"))[1], png,
                      model=state.get("model_label", state["model"]))


def save_detail(folder, game, data):
    target = cache_child(folder.resolve(), "逐局检讨")
    target.mkdir(exist_ok=True)
    write_json(cache_child(target, f"{game.uuid}.json"), data)


def save(folder, state, games):
    write_json(cache_child(folder.resolve(), "results.json"), state | {"games": [asdict(game) for game in games]})


def read_checkpoint(folder):
    try:
        state = read_json(cache_child(pathlib.Path(folder).resolve(), "results.json"))
        if (not isinstance(state, dict) or not isinstance(state.get("nickname"), str)
                or not isinstance(state.get("model"), str) or type(state.get("uid")) is not int or state["uid"] < 1
                or type(state.get("wanted")) is not int or state["wanted"] < 1
                or not isinstance(state.get("modes"), list) or not state["modes"]
                or any(type(mode) is not int or mode not in rating.MODE_FULL for mode in state["modes"])):
            raise ValueError("任务字段不完整")
        if not isinstance(state.get("games"), list) or not state["games"]:
            raise ValueError("对局清单为空或格式无效")
        validate_game_rows(state["games"], state["modes"])
    except FileNotFoundError:
        raise CheckpointError("找不到历史任务的 results.json。请选择原来的任务文件。") from None
    except (ValueError, OSError) as exc:
        raise CheckpointError(f"历史任务检查点读取失败（{exc}）。") from None
    return state


def load_checkpoint(folder, expected_model=MODEL):
    state = read_checkpoint(folder)
    if state.get("model") != expected_model:
        raise ValueError(f"任务缓存与模型 {expected_model} 不匹配。")
    try:
        games = [rating.Game(**item) for item in state["games"]]
    except (TypeError, ValueError):
        raise CheckpointError("历史任务的对局记录格式无效。") from None
    return state, games


def import_report(folder, uuid, path):
    with job_lock(folder):
        state, games = load_checkpoint(folder)
        game = next((game for game in games if game.uuid == uuid), None)
        if game is None:
            raise ValueError("任务中找不到这局牌谱。")
        data = read_json(pathlib.Path(path))
        log_id = data.get("log_id")
        if isinstance(log_id, str) and log_id and uuid not in log_id.lower():
            raise ValueError("Mortal 报告中的牌谱编号与选中对局不同。")
        apply_report(game, data)
        save_detail(folder, game, data)
        game.error = ""
        game.task_id = ""
        save(folder, state, games)
        export(folder, state, games)


async def run(args: argparse.Namespace, emit=print, progress=lambda *_: None,
              paused=lambda: False, credentials=None, phases=lambda *_: None):
    from rating_local import LOCAL_MODEL, run_local

    backend = getattr(args, "backend", "local")
    if args.resume:
        state = read_checkpoint(args.out)
        if state["model"] not in (LOCAL_MODEL, MODEL):
            raise CheckpointError(f"当前工具无法打开模型 {state['model']} 的历史任务。")
        backend = "local" if state["model"] == LOCAL_MODEL else "web"
    if backend == "local":
        return await asyncio.to_thread(run_local, args, emit, progress, paused, credentials, phases)
    if getattr(args, "report_only", False):
        if not args.resume:
            raise ValueError("重绘网页 Mortal 的报告时请选择历史任务。")
        folder = pathlib.Path(args.out)
        with job_lock(folder):
            state, games = load_checkpoint(folder)
            export(folder, state, games, show=not args.no_show, comprehensive_only=True,
                   svg=getattr(args, "svg", False))
        return 0

    from playwright.async_api import async_playwright

    folder = pathlib.Path(args.out).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    with job_lock(folder):
        cache = folder / "results.json"
        if args.resume:
            if not cache.exists():
                raise ValueError("这个任务没有已保存的对局。")
            state, games = load_checkpoint(folder)
        else:
            wanted = args.games
            if wanted < 1 or args.concurrency < 1:
                raise ValueError("分析局数和并发都须大于零。")
            modes = list(dict.fromkeys(int(m) if m.isdigit() else rating.MODES.get(m) for m in args.mode))
            if any(m not in rating.MODE_FULL for m in modes):
                raise ValueError("包含未知房间。")
            if min(modes) < 21 <= max(modes):
                raise ValueError("请分别建立四麻和三麻任务。")
            if cache.exists() and not args.fresh:
                state, games = load_checkpoint(folder)
                requested = (args.id or args.name, modes, wanted, str(args.import_file or ""))
                saved = (state["ident"], state["modes"], state["wanted"], state["import_file"])
                if requested != saved:
                    raise ValueError("输出目录已有另一组任务，请继续该任务或用新目录。")
                emit("将继续输出目录中的已保存任务。")
            else:
                emit("[1/3] 读取对局和战绩概览。")
                stats = {}
                ident = args.id or args.name
                if args.import_file:
                    if not args.id or not args.id.isascii() or not args.id.isdecimal() or int(args.id) < 1:
                        raise ValueError("请为导入牌谱填写牌谱屋数字 UID。")
                    if len(modes) != 1:
                        raise ValueError("请为导入牌谱选择一个房间。")
                    uid = int(args.id)
                    nickname = str(uid)
                    games = import_games(args.import_file, uid, modes[0], wanted)
                    source = "链接导入"
                else:
                    client = Koromo(modes, OUTPUTS / "koromo-access.json", credentials, paused, emit)
                    uid, nickname = await client.resolve(ident)
                    if credentials:
                        raws = await client.records_api(uid, wanted)
                    else:
                        client.check()
                        async with async_playwright() as pw:
                            ctx = await pw.chromium.launch_persistent_context(
                                str(folder / ".browser_profile"), channel="chrome", headless=False)
                            try:
                                raws = await client.records_web(ctx.pages[0], uid, wanted)
                            finally:
                                await ctx.close()
                    source = "牌谱屋"
                    ordered = sorted((row for row in raws if row.get("modeId") in modes),
                                     key=lambda row: row["startTime"], reverse=True)[:wanted]
                    games = [g for row in ordered if not row.get("_masked")
                             and re.fullmatch(UUID, row.get("uuid") or "", re.IGNORECASE)
                             and (g := rating.to_game(row, uid))]
                    if ordered and not games:
                        raise ServicePause("牌谱屋未提供可用的分享链接。可使用授权 API Key 或手动导入。")
                    if games:
                        stats = await client.overview(uid, min(g.start_time for g in games) * 1000)
                        nickname = (stats.get("all") or {}).get("nickname") or nickname
                if not games:
                    raise ValueError("没有取得符合条件的牌谱。")
                state = {"uid": uid, "nickname": nickname, "modes": modes, "model": MODEL, "source": source,
                         "stats": stats, "ident": ident, "wanted": wanted, "import_file": str(args.import_file or "")}
                save(folder, state, games)
                emit(f"已保存 {len(games)}/{wanted} 局，来源 {source}。")

        def update():
            save(folder, state, games)
            progress(sum(g.rating is not None for g in games), len(games))

        update()
        todo = [g for g in games if g.rating is None and g.mode_id in SOUTH_ROOMS]
        for game in games:
            if game.mode_id not in SOUTH_ROOMS and game.rating is None:
                game.error = "Mortal 在线服务只支持四人南场。"

        if todo and not args.history_only and not paused():
            emit(f"[2/3] Mortal {MODEL}，并发 {args.concurrency}。")
            stop = asyncio.Event()
            gate = asyncio.Semaphore(args.concurrency)

            async def analyze(ctx, game):
                async with gate:
                    if paused() or stop.is_set():
                        return
                    try:
                        data = await review_game(ctx, game, lambda: paused() or stop.is_set(), update, emit)
                        if data is not None:
                            apply_report(game, data)
                            save_detail(folder, game, data)
                            game.error = ""
                            game.task_id = ""
                            emit(f"{game.when or game.uuid}  Rating {game.rating:.1f}  AI 一致率 {game.accordance:.1%}")
                    except ServicePause as exc:
                        game.error = str(exc)
                        emit(game.error)
                        stop.set()
                    except ValueError as exc:
                        game.error = str(exc)
                        emit(f"{game.when or game.uuid}  {game.error}")
                    finally:
                        update()
                    if not paused() and not stop.is_set() and game is not todo[-1]:
                        await asyncio.sleep(6)

            async with async_playwright() as pw:
                ctx = await pw.chromium.launch_persistent_context(
                    str(folder / ".browser_profile"), channel="chrome", headless=False)
                try:
                    await asyncio.gather(*(analyze(ctx, game) for game in todo))
                finally:
                    await ctx.close()

        update()
        emit("[3/3] 导出综合报告、CSV、XLSX 和 JSON。")
        export(folder, state, games, show=not args.no_show, svg=getattr(args, "svg", False))
        done = sum(g.rating is not None for g in games)
        emit(f"评分 {done}/{len(games)} 局。报告目录：{folder}")
        return 0 if done == len(games) or args.history_only else 2
