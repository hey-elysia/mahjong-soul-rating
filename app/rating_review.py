"""Submit through the visible Mortal form and read the result it opens."""

import asyncio
import math
import re
from urllib.parse import parse_qs, urlsplit

FORM = "https://mjai.ekyu.moe/zh-cn.html"
MODEL = "4.1b"
TASK_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


class ServicePause(RuntimeError):
    """The service needs user action or has restricted the current request."""


async def review_game(ctx, game, paused, checkpoint, emit=print):
    from playwright.async_api import TimeoutError as BrowserTimeout

    page = await ctx.new_page()
    blocked = asyncio.Event()
    problem = ""
    challenge = False

    def check_response(response):
        nonlocal problem, challenge
        url = urlsplit(response.url)
        if url.hostname != "mjai.ekyu.moe":
            return
        is_main = response.request.is_navigation_request() and response.frame == page.main_frame
        is_submit = response.request.method == "POST"
        is_report = url.path.startswith("/report/")
        if is_main and response.headers.get("cf-mitigated") == "challenge":
            challenge = True
            return
        if ((is_main or is_submit) and response.status in (401, 403, 429)
                or is_report and response.status == 429):
            retry = response.headers.get("retry-after")
            problem = f"Mortal 返回 HTTP {response.status}（{url.path}）。" + (f"Retry-After {retry}。" if retry else "")
            blocked.set()

    page.on("response", check_response)
    try:
        if game.task_id:
            if not TASK_ID.fullmatch(game.task_id):
                raise ValueError("缓存中的 Mortal 任务号无效。")
            await page.goto(f"{FORM}?task={game.task_id}", wait_until="domcontentloaded", timeout=40_000)
        else:
            await page.goto(FORM, wait_until="domcontentloaded", timeout=40_000)
            if blocked.is_set():
                title = " ".join((await page.title()).split())
                raise ServicePause(f"{problem} {title}".strip())
            if challenge:
                emit("Mortal 页面要求人工验证，请在 Chrome 完成。")
                for _ in range(120):
                    if paused():
                        return None
                    if blocked.is_set():
                        raise ServicePause(problem)
                    if await page.locator('input[name="log-url"]').count():
                        break
                    await asyncio.sleep(1)
                else:
                    raise ServicePause("等待 Mortal 页面人工验证超时，尚未提交本局。")
            await page.locator('input[name="log-url"]').fill(game.record_url, timeout=12_000)
            await page.select_option('select[name="engine"]', "mortal")
            await page.select_option('select[name="mortal-model-tag"]', MODEL, timeout=8_000)
            await page.select_option('select[name="ui"]', "killerducky")
            if game.seat is not None:
                await page.select_option('select[name="player-id"]', str(game.seat))
            rating = page.locator('input[name="show-rating"]')
            await rating.evaluate("""el => {
                for (let p = el.parentElement; p; p = p.parentElement) {
                    if (p.tagName === 'DETAILS') p.open = true;
                }
            }""")
            await rating.check()
            button = page.locator('form[name="reviewForm"] button[type="submit"]')
            emit("Mortal 表单已打开。若 Chrome 显示人机验证，请在网页中手动完成。")
            for _ in range(120):
                if paused():
                    return None
                if blocked.is_set():
                    raise ServicePause(problem)
                if await button.is_enabled():
                    break
                await asyncio.sleep(1)
            else:
                raise ServicePause("等待 Mortal 人机验证超时，尚未提交本局。")
            await button.click(timeout=5_000)
            for _ in range(45):
                if blocked.is_set():
                    raise ServicePause(problem)
                task = parse_qs(urlsplit(page.url).query).get("task", [""])[0]
                if TASK_ID.fullmatch(task):
                    game.task_id = task
                    checkpoint()
                    emit("已保存 Mortal 任务号，等待评分。")
                    break
                await asyncio.sleep(1)
            else:
                body = " ".join((await page.locator("body").inner_text(timeout=2500)).split())
                raise ServicePause(f"Mortal 未返回任务号。{body[:200]}")

        for _ in range(70):
            if paused():
                return None
            if blocked.is_set():
                raise ServicePause(problem)
            data = await page.evaluate("() => window.MM?.GS?.fullData ?? null")
            if isinstance(data, dict) and isinstance(data.get("review"), dict):
                return data
            await asyncio.sleep(3)
        raise ServicePause("等待 Mortal 报告超时，已保存任务号。")
    except BrowserTimeout as exc:
        raise ServicePause(problem or "Mortal 页面或表单等待超时。") from exc
    finally:
        await page.close()


def bad_moves(review):
    """Count mismatches at <=5% and <=10% using Mortal's own softmax."""
    strict = loose = mismatches = 0
    kyokus = review.get("kyokus")
    if not isinstance(kyokus, list):
        return None
    for kyoku in kyokus:
        if not isinstance(kyoku, dict) or not isinstance(kyoku.get("entries"), list):
            return None
        for entry in kyoku["entries"]:
            if not isinstance(entry, dict):
                return None
            if entry.get("is_equal") is not False:
                continue
            try:
                index = entry["actual_index"]
                if type(index) is not int or index < 0:
                    return None
                p = entry["details"][index]["prob"]
                if not isinstance(p, (float, int)) or not 0 <= p <= 1:
                    return None
            except (KeyError, TypeError, IndexError):
                return None
            strict += p <= 0.05
            loose += p <= 0.10
            mismatches += 1
    if mismatches != review["total_reviewed"] - review["total_matches"]:
        return None
    return strict, loose


def apply_report(game, data, model=MODEL, *, require_decisions=False):
    review = data["review"]
    rating = review.get("rating")
    matches, total = review.get("total_matches"), review.get("total_reviewed")
    if (not isinstance(rating, (int, float)) or not math.isfinite(rating)
            or not 0 <= rating <= 1 or type(total) is not int or type(matches) is not int
            or total <= 0 or not 0 <= matches <= total):
        raise ValueError("Mortal 报告缺少有效的 Rating 或 AI 一致率。")
    tag = review.get("model_tag")
    if tag != model:
        raise ValueError(f"Mortal 报告模型为 {tag or '未知'}，本任务需要 {model}。")
    if game.seat is not None and data.get("player_id") != game.seat:
        raise ValueError("Mortal 报告的检讨目标与本局座位不符。")
    stats = bad_moves(review)
    if require_decisions and stats is None:
        raise ValueError("本地检讨缺少完整的逐决策数据。")
    game.rating = round(rating * 100, 1)
    game.accordance = matches / total
    game.accordance_detail = f"{matches}/{total}"
    if stats is not None:
        game.bad5, game.bad10 = stats
        game.reviewed = total
