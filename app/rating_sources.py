"""Read the public player page, an authorized API, or user-provided links."""

import asyncio
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, quote, urlsplit

from rating_review import ServicePause

SITE = "https://amae-koromo.sapk.ch"
API = "https://5-data.amae-koromo.com/api/v2"
HOSTS = {"5-data.amae-koromo.com", "1.data.amae-koromo.com",
         "2.data.amae-koromo.com", "4.data.amae-koromo.com"}
EARLIEST = 1262304000000
UUID = r"[0-9]{6}-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
REQUEST_INTERVAL = 1.25


def validate_game_rows(rows, modes):
    if not isinstance(rows, list):
        raise ValueError("对局清单格式无效。")
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("对局记录格式无效。")
        uuid, mode, seat = row.get("uuid"), row.get("mode_id"), row.get("seat")
        if not isinstance(uuid, str) or not re.fullmatch(UUID, uuid, re.I) or uuid.lower() in seen:
            raise ValueError("对局编号无效或重复。")
        if type(mode) is not int or mode not in modes:
            raise ValueError("对局房间与清单不符。")
        if seat is not None and (type(seat) is not int or not 0 <= seat < (3 if mode >= 21 else 4)):
            raise ValueError("对局座位无效。")
        seen.add(uuid.lower())


@contextmanager
def api_request_lock(path, paused):
    with path.open("a+b") as handle:
        deadline = time.monotonic() + 40
        while not paused():
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                if time.monotonic() >= deadline:
                    raise ServicePause("等待另一条牌谱屋请求超时。") from None
                time.sleep(.1)
            else:
                yield
                return  # Closing the handle releases the lock.
        raise ServicePause("已暂停取谱。")


def encoded_id(uid):
    return 1358437 + ((7 * uid + 1117113) ^ 86216345)


def replay_link(line, uid):
    url = urlsplit(line.strip())
    ids = parse_qs(url.query).get("paipu", [])
    if (url.scheme != "https" or url.netloc.casefold() not in {"game.maj-soul.com", "mahjongsoul.game.yo-star.com",
                                                               "game.mahjongsoul.com"}
            or len(ids) != 1):
        raise ValueError("请提供雀魂客户端分享的 HTTPS 牌谱链接。")
    match = re.fullmatch(f"({UUID})_a([0-9]+)", ids[0], re.IGNORECASE)
    if not match or int(match[2]) != encoded_id(uid):
        raise ValueError(f"导入链接须包含牌谱屋编号 {uid} 对应的分享视角。")
    path = url.path if url.path in ("/", "/1/") else "/1/"
    return match[1].lower(), f"https://{url.netloc.casefold()}{path}?paipu={ids[0]}"


def retry_seconds(header):
    if header:
        try:
            return max(0, int(header))
        except ValueError:
            try:
                return max(0, int(parsedate_to_datetime(header).timestamp() - time.time()))
            except (TypeError, ValueError, OverflowError):
                pass
    return None


def write_json(path, data):
    encoded = json.dumps(data, ensure_ascii=False, indent=2)
    fd, temp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(encoded)
        os.replace(temp, path)
    finally:
        try:
            os.unlink(temp)
        except FileNotFoundError:
            pass


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Koromo:
    def __init__(self, modes, cooldown, credentials, paused, emit):
        self.modes = ".".join(map(str, modes))
        self.group = "pl3" if modes[0] >= 21 else "pl4"
        self.cooldown = cooldown
        self.request_state = cooldown.parent
        self.api_cooldown = self.request_state / "api-cooldown.json"
        self.headers = {"Accept": "application/json"}
        self.paused = paused
        self.emit = emit
        self.opener = urllib.request.build_opener(NoRedirect())
        if credentials:
            header, prefix, key = credentials
            if (header.lower() not in {"authorization", "x-api-key", "api-key", "x-koromo-api-key"}
                    and not re.fullmatch(r"x-[a-zA-Z0-9-]*api-key", header, re.IGNORECASE)):
                raise ValueError("请填写维护者指定的 API Key 请求头。")
            value = f"{prefix} {key}".strip()
            if not value.isascii() or not value.isprintable():
                raise ValueError("API Key 请求头包含无效字符。")
            self.headers[header] = value

    def check(self):
        if self.paused():
            raise ServicePause("已暂停取谱。")
        until = max((read_json(path).get("until", 0) for path in (self.cooldown, self.api_cooldown)
                     if path.is_file()), default=0)
        remaining = until - time.time()
        if remaining > 0:
            raise ServicePause(f"牌谱屋仍在 HTTP 429 冷却期，约 {int(remaining) + 1} 秒后再查询。可导入已有牌谱。")

    def failure(self, status, headers, body="", *, shared=False):
        delay = retry_seconds(headers.get("retry-after"))
        if status in (429, 503) and (delay is not None or status == 429):
            cooldown = 300 if delay is None else delay
            write_json(self.api_cooldown if shared else self.cooldown,
                       {"until": time.time() + cooldown, "http_status": status,
                        "source": "Retry-After" if delay is not None else "backoff",
                        "retry_after_seconds": delay})
        text = body.lower()
        if headers.get("cf-mitigated") == "challenge" or "captcha" in text or "x-cap-token" in text:
            detail = "网站要求人机验证。"
        elif status in (401, 403) or "api key" in text or "api_key" in text:
            detail = "请核对维护者签发的 API Key 与请求头，或手动导入。"
        else:
            detail = ""
        wait = f" 服务端要求等待 {delay} 秒。" if delay is not None else ""
        return ServicePause(f"牌谱屋返回 HTTP {status}。{wait}{detail}")

    async def get(self, path):
        def load():
            with api_request_lock(self.request_state / "koromo-api.lock", self.paused):
                self.check()
                rate = self.request_state / "koromo-rate.json"
                sent = read_json(rate).get("last_sent", 0) if rate.is_file() else 0
                wait = max(0, sent + REQUEST_INTERVAL - time.time())
                if wait > REQUEST_INTERVAL + 1:
                    raise ServicePause("牌谱屋限速记录的本机时间异常。")
                time.sleep(wait)
                self.check()
                req = urllib.request.Request(f"{API}/{self.group}/{path}", headers=self.headers)
                write_json(rate, {"last_sent": time.time()})
                try:
                    with self.opener.open(req, timeout=18) as result:
                        return json.load(result)
                except urllib.error.HTTPError as exc:
                    with exc:
                        body = exc.read(2048).decode("utf-8", errors="replace")
                        raise self.failure(exc.code, exc.headers, body, shared=True) from None
                except (urllib.error.URLError, TimeoutError, OSError):
                    raise ServicePause("连接牌谱屋 API 失败。可继续本地历史任务或导入已有清单。") from None
                except ValueError:
                    raise ServicePause("牌谱屋 API 响应格式无法读取。") from None
        return await asyncio.to_thread(load)

    async def resolve(self, ident):
        if ident.isascii() and ident.isdecimal():
            if int(ident) > 0:
                return int(ident), ident
            raise ValueError("牌谱屋 UID 须为正整数。")
        rows = await self.get(f"search_player/{quote(ident, safe='')}?limit=20&tag=all")
        exact = [row for row in rows if row.get("nickname") == ident and row.get("id")] if isinstance(rows, list) else []
        if len(exact) != 1:
            raise ValueError("牌谱屋未找到唯一的完整昵称，请输入玩家页面中的数字编号。")
        return int(exact[0]["id"]), ident

    async def records_api(self, uid, wanted):
        rows = []
        cursor = int(time.time() * 1000)
        while len(rows) < wanted:
            limit = min(150, wanted - len(rows))
            batch = await self.get(f"player_records/{uid}/{cursor}/{EARLIEST}?limit={limit}"
                                   f"&mode={self.modes}&descending=true")
            if not isinstance(batch, list):
                raise ServicePause("牌谱屋 API 未返回对局列表。")
            rows.extend(batch)
            if len(batch) < limit:
                break
            next_cursor = min(row["startTime"] for row in batch) * 1000 - 1
            if next_cursor >= cursor:
                break
            cursor = next_cursor
        return rows

    async def records_web(self, page, uid, wanted):
        self.check()
        terminal = None
        challenge = False
        rows = {}
        seen = asyncio.Event()

        async def received(response):
            nonlocal terminal, challenge
            url = urlsplit(response.url)
            if url.hostname not in HOSTS or f"/player_records/{uid}/" not in url.path:
                return
            if response.status == 200:
                try:
                    data = await response.json()
                    if isinstance(data, list):
                        rows.update((row.get("_id") or row.get("uuid"), row) for row in data)
                        seen.set()
                except Exception:
                    return
            elif response.status in (401, 403, 429, 503):
                headers = response.headers
                auth = headers.get("cf-mitigated") == "challenge" or any(
                    name.startswith("x-cap-token") for name in headers)
                if response.status != 429 and auth and "retry-after" not in headers:
                    if not challenge:
                        self.emit("牌谱屋要求人工验证，请在 Chrome 网页处理。")
                        challenge = True
                else:
                    terminal = self.failure(response.status, headers)
                    seen.set()

        page.on("response", received)
        response = await page.goto(f"{SITE}/player/{uid}/{self.modes}", wait_until="domcontentloaded",
                                   timeout=45_000)
        if response and response.status >= 400 and response.headers.get("cf-mitigated") != "challenge":
            raise self.failure(response.status, response.headers)
        if response and response.headers.get("cf-mitigated") == "challenge":
            challenge = True
            self.emit("牌谱屋要求人工验证，请在 Chrome 网页处理。")
        for tick in range(120):
            if terminal is not None:
                raise terminal
            if self.paused():
                raise ServicePause("已暂停取谱。")
            if seen.is_set():
                break
            if tick >= 35 and not challenge:
                break
            await asyncio.sleep(1)
        if not seen.is_set():
            raise ServicePause("牌谱屋网页未返回对局列表。可完成人工验证、使用授权 API Key 或导入链接。")

        while 0 < len(rows) < wanted:
            self.check()
            before = len(rows)
            seen.clear()
            await page.locator("body").press("End")
            try:
                await asyncio.wait_for(seen.wait(), timeout=8)
            except TimeoutError:
                break
            if terminal is not None:
                raise terminal
            if len(rows) == before:
                break
        return list(rows.values())

    async def overview(self, uid, since, compact=False):
        now = int(time.time() * 1000)
        day = 86400000
        ranges = [("all", False, EARLIEST), ("allExt", True, EARLIEST),
                  ("recent", False, since), ("recentExt", True, since),
                  ("d1", False, now - day), ("d7", False, now - 7 * day),
                  ("d30", False, now - 30 * day)]
        result = {"now": now}
        for name, detail, start in (ranges[:1] if compact else ranges):
            stats = "player_extended_stats" if detail else "player_stats"
            try:
                result[name] = await self.get(f"{stats}/{uid}/{start}/{now}?mode={self.modes}")
            except ServicePause as exc:
                self.emit(f"战绩概览仅显示已取得的字段。{exc}")
                break
        return result
