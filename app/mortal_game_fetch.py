"""Fetch shared CN replays through a single authorized Tensoul session."""

import asyncio
import json
import os
import sys
import time
from contextlib import redirect_stdout, suppress
from pathlib import Path


class ReplayError(Exception):
    pass


async def connect_authorized(upstream, fetcher, candidates):
    for endpoint, route_id in candidates:
        channel = upstream.LocalChannel(endpoint)
        try:
            async with asyncio.timeout(20):
                await channel.connect(upstream.MS_HOST)
                route = upstream.Route(channel)
                response = await route.request_connection(upstream.connection_request(route_id))
                upstream.check_response(response, "雀魂线路握手")
                if response.result != 1:
                    raise ReplayError("雀魂网关尚未开放此连接。")
                upstream.check_response(await route.heartbeat(upstream.pb.ReqHeartbeat(platform=11)), "雀魂线路保活")
        except asyncio.CancelledError:
            await upstream.close_channel(channel)
            raise
        except Exception as exc:
            await upstream.close_channel(channel)
            response = getattr(exc, "response", None)
            code = getattr(exc, "code", None) or getattr(exc, "status_code", None) or getattr(response, "status_code", None)
            if code in (401, 403, 429, 540, 541, 1002, 1004, 1204):
                error = upstream.upstream_error("雀魂线路握手", code)
                headers = getattr(response, "headers", None) or getattr(exc, "headers", None) or {}
                error.retry_after = headers.get("Retry-After")
                raise error from None
            continue
        fetcher.channel = channel
        fetcher.heartbeat = asyncio.create_task(fetcher.keepalive(route))
        return upstream.Lobby(channel)
    raise upstream.TensoulFetchError("连接雀魂网关", "无法建立雀魂网关连接。")


def game_metadata(head, uid):
    player = next((player for player in head.accounts if player.account_id == uid), None)
    if player is None:
        return None
    result = next((result for result in head.result.players if result.seat == player.seat), None)
    if result is None:
        return None
    level = player.level if len(head.result.players) == 4 else player.level3
    order = sorted(head.result.players, key=lambda p: (-p.part_point_1, p.seat))
    return {"uuid": head.uuid.lower(), "uid": uid, "seat": player.seat, "mode": int(head.config.meta.mode_id),
            "players": len(head.result.players),
            "score": result.part_point_1, "rank": next(i for i, p in enumerate(order, 1) if p.seat == player.seat),
            "nickname": player.nickname, "start_time": head.start_time,
            "level": {"id": level.id, "score": level.score},
            "pt_delta": result.grading_score if any(field.name == "grading_score"
                for field, _ in result.ListFields()) else None}


async def fetch_batch(writer):
    sys.path.append(os.environ["RATING_MORTAL_SOURCE"])
    import tensoul_fetcher as upstream

    fetcher = upstream.LocalFetcher()
    stage = "登录雀魂"
    def reply(**data):
        print(json.dumps(data, ensure_ascii=False), file=writer, flush=True)

    async def stop_on_http_limit(_session, _context, params):
        if params.response.status in (401, 403, 429, 540):
            # The discovery client retries its own transport exceptions across gateways.
            # Stop this authorized session immediately when a server denies access.
            error = ReplayError(f"{stage}失败（HTTP {params.response.status}）。")
            error.code = params.response.status
            error.retry_after = params.response.headers.get("Retry-After")
            raise error

    try:
        username, password = json.loads(sys.stdin.readline())
        timeout = upstream.aiohttp.ClientTimeout(total=20, connect=10, sock_read=10)
        trace = upstream.aiohttp.TraceConfig()
        trace.on_request_end.append(stop_on_http_limit)
        async with upstream.aiohttp.ClientSession(timeout=timeout, trust_env=True, trace_configs=[trace]) as http:
            async with asyncio.timeout(150):
                package, resource, candidates = await fetcher.discover(http)
                lobby = await connect_authorized(upstream, fetcher, candidates)
                version = f"WebGL_2022-{resource}"
                pb = upstream.pb
                login = pb.ReqLogin(
                    account=username,
                    password=upstream.hmac.new(b"lailai", password.encode(), upstream.hashlib.sha256).hexdigest(),
                    random_key=str(upstream.uuid4()), gen_access_token=True, reconnect=False,
                    client_version_string=version, currency_platforms=[1, 2, 5, 6, 8, 10, 11],
                    type=0, tag="cn",
                )
                login.device.CopyFrom(pb.ClientDeviceInfo(
                    platform="pc", hardware="pc", os="windows", os_version="win10", is_browser=True,
                    software="Chrome", sale_platform="web", screen_type=1))
                login.client_version.package = package
                login.client_version.resource = resource
                response = await lobby.login(login)
                del username, password, login
                upstream.check_response(response, "登录雀魂")
                if not response.account_id and not response.access_token:
                    raise ReplayError("雀魂未返回有效登录状态。")
                upstream.check_response(await lobby.login_beat(pb.ReqLoginBeat(
                    contract=upstream.LOGIN_BEAT_CONTRACT)), "确认登录")
                upstream.check_response(await lobby.login_success(pb.ReqCommon()), "确认登录")
            profile = {"uid": response.account_id or response.account.account_id, "region": "CN",
                       "nickname": response.account.nickname, "observed_at": int(time.time()),
                       "level4": {"id": response.account.level.id, "score": response.account.level.score},
                       "level3": {"id": response.account.level3.id, "score": response.account.level3.score}}
            del response
            reply(ok=True, profile=profile)

            converter = upstream.MajsoulPaipuDownloader()
            while line := await asyncio.to_thread(sys.stdin.readline):
                job = json.loads(line)
                async with asyncio.timeout(70):
                    if "metadata_uuids" in job:
                        stage = "批量获取雀魂官方结算"
                        if job["uid"] != profile["uid"]:
                            raise ReplayError("批量结算查询仅用于所登录账号本人的已保存牌谱。")
                        result = await lobby.fetch_game_records_detail(pb.ReqGameRecordsDetail(
                            uuid_list=job["metadata_uuids"]))
                        upstream.check_response(result, "批量获取雀魂官方结算")
                        rows = [data for head in result.record_list if (data := game_metadata(head, job["uid"]))]
                        reply(ok=True, rows=rows)
                        continue
                    if job.get("list_start") is not None:
                        stage = "获取雀魂历史列表"
                        if job["uid"] != profile["uid"]:
                            raise ReplayError("雀魂账号只能读取本人的对局列表。")
                        result = await lobby.fetch_game_record_list(pb.ReqGameRecordList(
                            start=job["list_start"], count=100, type=0))
                        upstream.check_response(result, "获取雀魂历史列表")
                        rows = [data for head in result.record_list if (data := game_metadata(head, job["uid"]))]
                        reply(ok=True, rows=rows, total=result.total_count, received=len(result.record_list))
                        continue
                    stage = "雀魂 fetchGameRecord"
                    record = await lobby.fetch_game_record(pb.ReqGameRecord(
                        game_uuid=job["uuid"], client_version_string=version))
                    if record.HasField("error") and record.error.code in (1203, 1204):
                        exc = upstream.upstream_error(stage, record.error.code)
                        reply(error=str(exc), stage=exc.stage, code=exc.code)
                        continue
                    upstream.check_response(record, stage)
                    if record.head.uuid.lower() != job["uuid"]:
                        raise ReplayError("雀魂返回了不同的牌谱编号。")
                    meta = game_metadata(record.head, job["uid"])
                    if meta is None or meta["mode"] != job["mode"] or (
                            job.get("seat") is not None and meta["seat"] != job["seat"]):
                        raise ReplayError("雀魂牌谱的房间或目标玩家不匹配。")
                    if job.get("metadata_only"):
                        reply(ok=True, metadata=meta)
                        continue
                    if not record.data and record.data_url:
                        stage = "下载牌谱数据"
                        record.data = await fetcher.fetch_bytes(http, record.data_url, "下载牌谱数据",
                                                                limit=upstream.MAX_RECORD_BYTES)
                    if not record.data:
                        raise ReplayError("雀魂没有返回完整牌谱。")
                    stage = "转换 Tenhou 6"
                    tenhou = converter._handle_game_record(record)
                tenhou["_target_actor"] = meta["seat"]
                tenhou["_rating_meta"] = meta
                target = Path(job["output"])
                temporary = target.with_suffix(".fetch.tmp")
                try:
                    temporary.write_text(json.dumps(tenhou, ensure_ascii=False), encoding="utf-8")
                    temporary.replace(target)
                finally:
                    temporary.unlink(missing_ok=True)
                reply(ok=True)
    except upstream.TensoulFetchError as exc:
        reply(error=str(exc), stage=exc.stage, code=exc.code, retry_after=getattr(exc, "retry_after", None))
    except ReplayError as exc:
        reply(error=str(exc), stage=stage, code=getattr(exc, "code", None),
              retry_after=getattr(exc, "retry_after", None))
    except Exception as exc:
        reply(error=f"雀魂取谱失败（{type(exc).__name__}）。", stage=stage)
    finally:
        if fetcher.heartbeat is not None:
            fetcher.heartbeat.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await fetcher.heartbeat
        await upstream.close_channel(fetcher.channel)


if __name__ == "__main__":
    output = sys.stdout
    with redirect_stdout(sys.stderr):
        asyncio.run(fetch_batch(output))
