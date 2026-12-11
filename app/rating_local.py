"""Fetch full replays and run the Windows portable Mortal and mjai-reviewer."""

import hashlib
import json
import os
import re
import runpy
import subprocess
import time
from contextlib import ExitStack, suppress
from dataclasses import replace
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

from mahjong_rating import MODE_FULL, MODES, Game
from rating_paths import LEGACY_HISTORY, OUTPUTS, ROOT, RUNTIME, cache_child
from rating_review import apply_report
from rating_sources import UUID, read_json, replay_link, write_json

PORTABLE = RUNTIME / "portable"
MODEL_SHA = "bfb3a6c072aa0bfd4171a9cdc77cb6c02ae42cde920843f9e5784394f23447d8"
ONNX_SHA = "7813e2ad393b7c1c94e53bfd6d84f49f116f3ee0cbeae9cced890c0bab1937fc"
LOCAL_MODEL = f"voidshine-298k-{MODEL_SHA[:12]}"
LOCAL_LABEL = "Community · VoidShine-298k"
LOCAL_OUTPUTS = OUTPUTS / LOCAL_MODEL
FETCH_STATUS = LOCAL_OUTPUTS / "牌谱工房状态.json"
NATIVE_FETCH_STATUS = LOCAL_OUTPUTS / "雀魂取谱状态.json"
REPLAY_INTERVAL = 3.0
NATIVE_BACKOFF = 1800
BRIDGE_BACKOFF = 3600
REPLAY_LIMITS = {429, 540, "FETCH_PROTECTION", "RATE_LIMITED"}
ACCESS_ERRORS = {401, 403, 541, 1204, "FORBIDDEN", "ACCESS_DENIED"}
LOGIN_ERRORS = {1002, 1004, "LOGIN_REQUIRED", "SESSION_CLOSED"}


class ReplayFetchError(RuntimeError):
    def __init__(self, message, *, provider, stage, code=None, retry_at=None):
        super().__init__(message)
        self.provider = provider
        self.stage = stage
        self.code = code
        self.retry_at = retry_at


def last_local_task():
    from rating_workflow import load_checkpoint

    index = LOCAL_OUTPUTS / "上次任务.json"
    candidates = []
    with suppress(OSError, ValueError, KeyError, TypeError):
        candidates.append(Path(read_json(index)["folder"]))
    checkpoints = []
    for path in LOCAL_OUTPUTS.glob("*/results.json"):
        with suppress(OSError):
            checkpoints.append((path.stat().st_mtime_ns, path.parent))
    candidates.extend(folder for _, folder in sorted(checkpoints, reverse=True))
    for folder in dict.fromkeys(candidates):
        with suppress(OSError, ValueError):
            state, games = load_checkpoint(folder, LOCAL_MODEL)
            return folder, state, games
    return None


def check_fetch_cooldown(path, provider):
    if not path.is_file():
        return
    status = read_json(path)
    if time.time() < status["retry_at"]:
        raise ReplayFetchError(status["message"], provider=provider, stage="等待解除限制",
                               code=status.get("code", "FETCH_PROTECTION"), retry_at=status["retry_at"])


def retry_deadlines(retry_after, now):
    deadlines = []
    if isinstance(retry_after, str):
        with suppress(ValueError, OverflowError):
            deadlines.append(now + int(retry_after))
        with suppress(ValueError, TypeError, OverflowError):
            deadlines.append(parsedate_to_datetime(retry_after).timestamp())
    return [deadline for deadline in deadlines if deadline > now]


def native_pause(message, stage, code, retry_after):
    now = time.time()
    retry_at = max(retry_deadlines(retry_after, now), default=now + NATIVE_BACKOFF)
    try:
        until = datetime.fromtimestamp(retry_at, ZoneInfo("Asia/Shanghai")).strftime("%m-%d %H:%M:%S")
        message = f"{message} 最早可在北京时间 {until} 手动继续，实际恢复以服务端为准。"
    except (OSError, OverflowError, ValueError):
        message = f"{message} 已记录服务端的等待时间。"
    write_json(NATIVE_FETCH_STATUS, {"retry_at": retry_at, "message": message, "code": code})
    return ReplayFetchError(message, provider="雀魂国服", stage=stage, code=code, retry_at=retry_at)


def bridge_pause(message, stage, code, retry_after=None):
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    deadlines = retry_deadlines(retry_after, now.timestamp())
    displayed = re.search(r"(\d{2}-\d{2} \d{2}:\d{2}:\d{2})", message)
    if displayed:
        with suppress(ValueError):
            moment = datetime.strptime(f"{now.year}-{displayed[1]}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=now.tzinfo)
            if (now - moment).days > 180:
                moment = moment.replace(year=now.year + 1)
            deadlines.append(moment.timestamp())
    retry_at = max((deadline for deadline in deadlines if deadline > now.timestamp()),
                   default=now.timestamp() + BRIDGE_BACKOFF)
    try:
        until = datetime.fromtimestamp(retry_at, now.tzinfo).strftime("%m-%d %H:%M:%S")
        status = f"{message} 最早可在北京时间 {until} 手动继续，实际恢复以服务端为准。"
    except (OSError, OverflowError, ValueError):
        status = f"{message} 已记录服务端的等待时间。"
    write_json(FETCH_STATUS, {"retry_at": retry_at, "message": status, "code": code})
    return ReplayFetchError(status, provider="牌谱工房", stage=stage, code=code, retry_at=retry_at)


def guard_bridge_transport(fetcher):
    # The portable client's generic retry loop retries 429/5xx and caps Retry-After.
    # Stop at the first throttling response and preserve the full server cooldown.
    namespace = fetcher["fetch_remote_tenhou"].__globals__
    open_url = namespace["_open_url"]

    def open_unless_limited(request, timeout):
        try:
            return open_url(request, timeout)
        except HTTPError as exc:
            if exc.code not in REPLAY_LIMITS:
                raise
            with exc:
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                payload = {}
                with suppress(ValueError, OSError, fetcher["RemoteServiceError"]):
                    payload = json.loads(namespace["_read_limited"](exc, namespace["MAX_METADATA_BYTES"]))
                info = payload.get("error") if isinstance(payload, dict) else None
                code = info.get("code") if isinstance(info, dict) else None
                code = code if isinstance(code, str) and code in REPLAY_LIMITS else exc.code
                detail = namespace["_safe_error_message"](exc.code, payload)
                authorization = request.get_header("Authorization", "").partition(" ")[2]
                detail = namespace["_redact_secret"](detail, authorization)
            stage = "提交取谱任务" if request.get_method() == "POST" else (
                "下载取谱结果" if request.selector.endswith("/result") else "取谱任务状态")
            raise bridge_pause(detail, stage, code, retry_after) from None

    namespace["_open_url"] = open_unless_limited


def file_sha256(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def cached_games(ident, modes, count, *, allow_partial=False):
    if LEGACY_HISTORY is None:
        raise ValueError("未指定旧版历史清单位置。")
    candidates = {}
    for path in (LEGACY_HISTORY / "state" / "jobs").glob("*.json"):
        job = read_json(path)
        for group in job.get("groups", {}).values():
            uid, name = group.get("account"), group.get("name")
            if ident not in (str(uid), name) or not group.get("selection_verified"):
                continue
            entry = candidates.setdefault(uid, (name, {}))
            for item in group["tasks"]:
                if item["mode"] not in modes:
                    continue
                uuid, url = replay_link(item["paipu_url"], uid)
                if uuid != item["uuid"].lower():
                    raise ValueError("历史清单的牌谱编号与链接不一致。")
                stamp = int(datetime.fromisoformat(item["start_time"]).timestamp())
                game = Game(uuid, item["mode"], stamp, None, item.get("rank"), item.get("score"), url,
                            item.get("pt_delta"))
                previous = entry[1].get(uuid)
                seat_scores = item.get("seat_scores")
                if previous is None or (seat_scores and not previous[1]):
                    entry[1][uuid] = game, seat_scores
    if len(candidates) != 1:
        raise ValueError("历史清单无法唯一确认该玩家。请填写牌谱屋 UID，或导入对应的分享链接 TXT。")
    uid, (name, records) = next(iter(candidates.items()))
    ordered = sorted(records.values(), key=lambda item: (item[0].start_time, item[0].uuid), reverse=True)
    if len(ordered) < count and not allow_partial:
        raise ValueError(f"这组房间只有 {len(ordered)} 场已核验历史牌谱，请调整局数或导入完整清单。")
    games = [game for game, _ in ordered[:count]]
    scores = {game.uuid: seats for game, seats in ordered[:count] if seats}
    return uid, name, games, scores


def event_final_scores(events):
    scores = None
    if not events or events[0].get("type") != "start_game" or events[-1].get("type") != "end_game":
        raise ValueError("事件序列缺少完整的开场或终局。")
    for event in events:
        kind = event["type"]
        if kind == "start_kyoku":
            scores = event["scores"].copy()
        elif kind == "reach_accepted":
            scores[event["actor"]] -= 1000
        elif kind in ("hora", "ryukyoku") and event.get("deltas") is not None:
            scores = [score + delta for score, delta in zip(scores, event["deltas"], strict=True)]
    if scores is None or len(scores) != 4:
        raise ValueError("无法从事件核对四人终局点数。")
    return scores


def settled_final_scores(events, tenhou):
    scores = event_final_scores(events)
    settlement = tenhou.get("sc")
    if settlement is None:
        return scores
    official = settlement[::2]
    if len(official) != 4 or any(type(score) is not int for score in official):
        raise ValueError("完整牌谱的终局结算格式有误。")
    if official == scores:
        return scores

    last_result = next(event["type"] for event in reversed(events) if event["type"] in ("hora", "ryukyoku"))
    start = next(event["scores"] for event in events if event["type"] == "start_kyoku")
    pot = sum(start) - sum(scores)
    changes = [final - reconstructed for final, reconstructed in zip(official, scores, strict=True)]
    # MJAI ends at the last hand; Mahjong Soul awards unclaimed riichi sticks at match settlement.
    if (last_result == "ryukyoku" and pot > 0 and pot % 1000 == 0 and sorted(changes) == [0, 0, 0, pot]
            and scores[changes.index(pot)] == max(scores)):
        return official
    raise ValueError("完整牌谱中的终局结算与 MJAI 事件未能核对。")


def saved_replay(game, uid, known_scores):
    """Recover input events only from a report previously linked to this UUID."""
    from rating_sources import encoded_id

    if LEGACY_HISTORY is None or not known_scores:
        return None
    path = cache_child(LEGACY_HISTORY, "results", "majsoul", f"a{encoded_id(uid)}", "4.1b",
                       f"mode_{game.mode_id}", f"{game.uuid}.json")
    if not path.is_file():
        return None
    cached = read_json(path)
    hands = cached.get("split_logs") or []
    actor = cached.get("player_id")
    if not (hands and len(hands) > 1 and type(actor) is int and actor in range(4)):
        return None
    scores = event_final_scores(cached.get("mjai_log"))
    if scores != known_scores or game.score is None or scores[actor] != game.score or scores.count(game.score) != 1:
        raise ValueError("历史报告中的原始牌谱与所选对局的记录或视角不一致。")
    tenhou = hands[0] | {"log": [hand for part in hands for hand in part["log"]],
                         "ver": "2.3", "ref": game.uuid, "_target_actor": actor}
    return tenhou


class LocalMortal:
    def __init__(self):
        self.python = PORTABLE / "runtime" / "python.exe"
        self.reviewer = PORTABLE / ".tools" / "mjai-reviewer" / "target" / "release" / "mjai-reviewer.exe"
        self.weights = RUNTIME / "mortal_298k.pth"
        if not all(path.is_file() for path in (self.python, self.reviewer, self.weights)):
            raise ValueError("缺少本地 Mortal 运行环境或 VoidShine-298k 权重。请查看 README 的部署位置。")
        if file_sha256(self.weights) != MODEL_SHA:
            raise ValueError("VoidShine-298k 权重校验失败。")
        runtime_vars = {
            "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOMEDRIVE", "HOMEPATH",
            "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "PATH", "TEMP", "TMP",
            "MAJSOUL_RATING_DIRECTML_PACKAGES", "RATING_MORTAL_DEVICE", "RATING_MORTAL_ORT_PROFILE",
        }
        self.env = {key: value for key, value in os.environ.items() if key.upper() in runtime_vars}
        library = self.python.parent / "Library" / "bin"
        self.env.update(RATING_MORTAL_PYTHON=str(self.python), RATING_MORTAL_WEIGHTS=str(self.weights),
                        RATING_MORTAL_TAG=LOCAL_MODEL, RATING_MORTAL_SOURCE=str(PORTABLE / "mortal"),
                        PATH=os.pathsep.join((str(library), str(self.python.parent), self.env.get("PATH", ""))))
        onnx = Path(os.environ.get("MAJSOUL_RATING_ONNX") or RUNTIME / f"{LOCAL_MODEL}.onnx")
        if onnx.is_file() and file_sha256(onnx) == ONNX_SHA:
            self.env["RATING_MORTAL_ONNX"] = str(onnx)
        else:
            self.env.pop("RATING_MORTAL_ONNX", None)
        self.fetcher = None
        self.session = None
        self.profile = None
        self.login_error = None
        self.last_replay_request = float("-inf")

    def close(self):
        if self.session is not None:
            session, self.session = self.session, None
            with suppress(OSError):
                session.stdin.close()
            try:
                session.wait(timeout=8)
            except subprocess.TimeoutExpired:
                session.kill()
                session.wait()
            session.stdout.close()

    def open_session(self, login):
        check_fetch_cooldown(NATIVE_FETCH_STATUS, "雀魂国服")
        if self.login_error is not None:
            raise self.login_error
        if self.session is None:
            network_vars = {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "WS_PROXY", "WSS_PROXY", "NO_PROXY",
                            "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"}
            transport_env = self.env | {key: value for key, value in os.environ.items()
                                        if key.upper() in network_vars}
            self.session = subprocess.Popen([self.python, "-I", "-B", "-X", "utf8", ROOT / "mortal_game_fetch.py"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding="utf-8", env=transport_env, creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                self.profile = self.request(login)["profile"]
            except RuntimeError as exc:
                self.login_error = exc
                self.close()
                raise
        return self.profile

    def fetch_authenticated(self, game, path, uid, login):
        self.open_session(login)
        self.request({"uuid": game.uuid, "uid": uid, "mode": game.mode_id, "seat": game.seat, "output": str(path)})

    def request(self, payload):
        check_fetch_cooldown(NATIVE_FETCH_STATUS, "雀魂国服")
        if isinstance(payload, dict):
            time.sleep(max(0, REPLAY_INTERVAL - (time.monotonic() - self.last_replay_request)))
            self.last_replay_request = time.monotonic()
        try:
            self.session.stdin.write(json.dumps(payload) + "\n")
            self.session.stdin.flush()
            response = json.loads(self.session.stdout.readline())
        except (OSError, ValueError):
            raise ReplayFetchError("雀魂国服取谱会话已结束。请在本机重新登录后继续。",
                                   provider="雀魂国服", stage="连接雀魂", code="SESSION_CLOSED") from None
        if not response.get("ok"):
            stage = response.get("stage", "连接雀魂")
            code = response.get("code")
            if code in REPLAY_LIMITS or (code in ACCESS_ERRORS and response.get("retry_after")):
                raise native_pause(response["error"], stage, code, response.get("retry_after"))
            raise ReplayFetchError(response["error"], provider="雀魂国服", stage=stage, code=code)
        return response

    def fetch(self, game, path, uid, login, *, batch=False):
        uuid, url = replay_link(game.record_url, uid)
        if uuid != game.uuid:
            raise ValueError("牌谱 UUID 与分享链接不匹配。")
        provider = "雀魂国服" if login else "牌谱工房"
        check_fetch_cooldown(NATIVE_FETCH_STATUS if login else FETCH_STATUS, provider)
        if login:
            self.fetch_authenticated(game, path, uid, login)
            return
        if self.fetcher is None:
            self.fetcher = runpy.run_path(str(PORTABLE / "tools" / "paipu_server" / "remote_service_fetcher.py"))
            guard_bridge_transport(self.fetcher)
        if batch and not self.fetcher["load_remote_service_config"]().api_key:
            raise ReplayFetchError("牌谱工房公开入口限单份转换。批量任务需要服务方授权的接口，或导入完整 Tenhou 6 文件。",
                                   provider=provider, stage="检查取谱授权", code="BATCH_ACCESS_REQUIRED")
        time.sleep(max(0, REPLAY_INTERVAL - (time.monotonic() - self.last_replay_request)))
        self.last_replay_request = time.monotonic()
        service_stage = "提交取谱任务"

        def report_stage(status):
            nonlocal service_stage
            service_stage = "下载取谱结果" if status == "ready" else "取谱任务状态"

        try:
            self.fetcher["fetch_remote_tenhou"](url, path, max_wait_seconds=120,
                                               status_callback=report_stage)
        except self.fetcher["RemoteServiceError"] as exc:
            message = f"牌谱工房取谱失败。{exc}"
            limited = re.search(r"\b(FETCH_PROTECTION|RATE_LIMITED)\b", message)
            if limited:
                raise bridge_pause(message, service_stage, limited[1]) from None
            raise ReplayFetchError(message, provider=provider, stage=service_stage) from None

    def review(self, raw, actor, folder, uuid):
        review_path = cache_child(folder, f"{uuid}.json")
        profile_path = cache_child(folder, f"{uuid}.profile.json")
        mjai_path = cache_child(folder, f"{uuid}.mjai.jsonl")
        temp_review = cache_child(folder, f"{uuid}.review.tmp")
        temp_events = cache_child(folder, f"{uuid}.mjai.tmp")
        command = [self.reviewer, "--engine", "mortal", "--in-file", raw, "--player-id", str(actor),
                   "--mortal-exe", ROOT / "mortal_engine.cmd", "--mortal-cfg", RUNTIME / "model-config.toml",
                   "--json", "--show-rating", "--no-open",
                   "--temperature", "0.1", "--without-log-viewer", "--mjai-out", temp_events,
                   "--out-file", temp_review]
        started = time.perf_counter()
        try:
            with cache_child(folder, f"{uuid}.log").open("wb") as log:
                result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=log,
                                        env=self.env | {"RATING_MORTAL_PROFILE": str(profile_path)},
                                        creationflags=subprocess.CREATE_NO_WINDOW, timeout=300)
            if result.returncode:
                raise ValueError(f"mjai-reviewer 退出码 {result.returncode}。详细信息保存在本机检讨日志。")
            data = read_json(temp_review)
            del data["review"]["relative_phi_matrix"]
            profile = read_json(profile_path)
            profile["review_wall_seconds"] = time.perf_counter() - started
            write_json(profile_path, profile)
            temp_events.replace(mjai_path)
            return data, review_path, profile
        finally:
            temp_events.unlink(missing_ok=True)
            temp_review.unlink(missing_ok=True)


def target_seat(tenhou, game, nickname):
    names = tenhou.get("name", [])
    if len(names) != 4 or not tenhou.get("log"):
        raise ValueError("取回的数据缺少四家姓名或完整对局事件。")
    ref = tenhou.get("ref")
    if isinstance(ref, str) and re.fullmatch(UUID, ref, re.I) and game.uuid != ref.lower():
        raise ValueError("完整牌谱中的编号与任务不匹配。")
    actor = tenhou.get("_target_actor")
    name_matches = [i for i, name in enumerate(names) if name == nickname]
    seats = [seat for seat in (game.seat, actor, *name_matches) if seat is not None]
    if len(set(seats)) != 1 or type(seats[0]) is not int or seats[0] not in range(4):
        raise ValueError("无法从分享视角或唯一昵称确认座位，或两个来源不一致。")
    return seats[0]


def run_local(args, emit, progress, paused, credentials=None, phases=lambda *_: None):
    with ExitStack() as resources:
        instance = None

        def engine():
            nonlocal instance
            if instance is None:
                instance = LocalMortal()
                resources.callback(instance.close)
            return instance

        return run_job(args, emit, progress, paused, credentials, engine, phases)


def run_job(args, emit, progress, paused, credentials, engine, phases=lambda *_: None):
    from rating_catalog import official_profile, official_selection, select_player
    from rating_metadata import refresh_matches
    from rating_workflow import CheckpointError, SOUTH_ROOMS, export, import_games, job_lock, load_checkpoint, save

    LOCAL_OUTPUTS.mkdir(parents=True, exist_ok=True)
    ident = str(getattr(args, "id", None) or getattr(args, "name", None) or "").strip()
    import_file = getattr(args, "import_file", None)
    report_only = getattr(args, "report_only", False)
    login = getattr(args, "majsoul_login", None)
    official_status = getattr(args, "official_status", None)
    official = official_status is not None
    authorized_bridge = getattr(args, "authorized_bridge", False)
    replay_imports = getattr(args, "replay_imports", ())
    expected_uid = getattr(args, "expected_uid", None)
    if not args.resume:
        modes = sorted({int(mode) if str(mode).isdigit() else MODES.get(mode, 0) for mode in args.mode})
        wanted = args.games
        phases(0, wanted, 0, 0, 0)
        if not modes or not set(modes) <= MODE_FULL.keys() or wanted < 1 or min(modes) < 21 <= max(modes):
            raise ValueError("请填写正整数场数，并分别分析四麻房间和三麻房间。")
        stats = {}
        if official:
            if not set(modes) <= SOUTH_ROOMS:
                raise ValueError("本地 Rating 查询支持四麻金南、玉南和王座南。")
            uid, nickname, games, stats, source, known_scores = official_selection(
                engine(), login, modes, wanted, expected_uid, official_status, emit, paused)
        elif import_file:
            if not ident.isascii() or not ident.isdecimal() or int(ident) < 1 or len(modes) != 1:
                raise ValueError("导入链接请填写数字 UID 并选择一个房间。")
            uid, nickname = int(ident), ident
            games = import_games(import_file, uid, modes[0], wanted)
            known_scores = {}
            source = "链接导入"
        else:
            uid, nickname, games, stats, source, known_scores = select_player(
                ident, modes, wanted, fresh=getattr(args, "refresh_history", False), offline=report_only,
                login=login, engine=engine, credentials=credentials, emit=emit, paused=paused)
        if not games:
            raise ValueError("没有可用牌谱。")
        identity = f"{uid}-{'.'.join(map(str, modes))}-{wanted}"
        if import_file:
            identity += "-" + hashlib.sha256("\n".join(g.uuid for g in games).encode()).hexdigest()[:10]

    folder = Path(args.out).resolve() if args.out else LOCAL_OUTPUTS / identity
    if official and not args.resume and not args.out:
        selected_uuids = sorted(game.uuid for game in games)
        candidates = [folder, *sorted(LOCAL_OUTPUTS.glob(f"{identity}-*"))]
        for candidate in candidates:
            if not (candidate / "results.json").is_file():
                continue
            with suppress(OSError, ValueError, KeyError, TypeError):
                candidate_state, candidate_games = load_checkpoint(candidate, LOCAL_MODEL)
                if (candidate_state["uid"], candidate_state["modes"], candidate_state["wanted"],
                    sorted(game.uuid for game in candidate_games)) == (uid, modes, wanted, selected_uuids):
                    folder = candidate
                    break
    if not args.resume and not args.out and (folder / "results.json").exists():
        old = read_json(folder / "results.json")
        previous = [g["uuid"] for g in old["games"]]
        selected = [g.uuid for g in games]
        same_sample = sorted(previous) == sorted(selected) if official else previous == selected
        if not same_sample:
            fingerprint = hashlib.sha256("\n".join(g.uuid for g in games).encode()).hexdigest()[:10]
            folder = LOCAL_OUTPUTS / f"{identity}-{fingerprint}"
    if folder in (LOCAL_OUTPUTS, OUTPUTS):
        raise ValueError("请指定独立的任务子目录。")
    folder.mkdir(parents=True, exist_ok=True)
    with job_lock(LOCAL_OUTPUTS), job_lock(folder):
        checkpoint = folder / "results.json"
        if args.resume or checkpoint.exists():
            state, saved_games = load_checkpoint(folder, LOCAL_MODEL)
            if official and args.resume:
                games = saved_games
                if expected_uid is not None and expected_uid != state["uid"]:
                    raise ReplayFetchError("指定 UID 与检查点不一致。", provider="雀魂国服",
                                           stage="核对账号", code="PROFILE_MISMATCH")
                if authorized_bridge:
                    if not state["source"].startswith("雀魂官方"):
                        raise ValueError("批量授权取谱需要已锁定的雀魂官方清单。")
                    check_fetch_cooldown(NATIVE_FETCH_STATUS, "雀魂国服")
                elif not replay_imports and not report_only:
                    profile = official_profile(engine(), login, state["uid"], official_status, emit)
                    state["nickname"] = profile["nickname"]
                    state["stats"] = {"all": {"level": profile["level4"]}, "now": profile["observed_at"] * 1000}
            elif official:
                if (state["uid"], state["modes"], state["wanted"], sorted(g.uuid for g in saved_games)) != (
                        uid, modes, wanted, sorted(g.uuid for g in games)):
                    raise ValueError("该目录已有另一组牌谱。")
                previous = {g.uuid: g for g in saved_games}
                for game in games:
                    cached = previous[game.uuid]
                    if cached.rating is not None and (cached.mode_id, cached.seat, cached.score) == (
                            game.mode_id, game.seat, game.score):
                        game.rating, game.accordance = cached.rating, cached.accordance
                        game.accordance_detail = cached.accordance_detail
                        game.bad5, game.bad10, game.reviewed = cached.bad5, cached.bad10, cached.reviewed
                state["nickname"] = nickname
            elif not args.resume and (state["uid"], state["modes"], state["wanted"],
                                    [g.uuid for g in saved_games]) != (uid, modes, wanted, [g.uuid for g in games]):
                raise ValueError("该目录已有另一组牌谱，请指定新目录。")
            if not official and (not getattr(args, "fresh", False) or args.resume):
                new_games = {game.uuid: game for game in games} if not args.resume else {}
                for game in saved_games:
                    newer = new_games.get(game.uuid)
                    if newer is not None and newer.pt_delta is not None:
                        game.pt_delta = newer.pt_delta
                games = saved_games
            if not args.resume and stats:
                state["stats"] = stats
                state["source"] = source
        else:
            state = {"uid": uid, "nickname": nickname, "modes": modes, "model": LOCAL_MODEL,
                     "model_label": LOCAL_LABEL, "wanted": wanted, "stats": stats, "known_scores": known_scores,
                     "source": source}

        eligible = [game for game in games if game.mode_id in SOUTH_ROOMS]
        uid = state["uid"]
        raws = cache_child(LOCAL_OUTPUTS, "牌谱", str(uid))
        if replay_imports:
            raws.mkdir(parents=True, exist_ok=True)
            import_full_replays(replay_imports, eligible, state, raws, emit)
        raw_ready = set()
        for game in eligible:
            raw = cache_child(raws, f"{game.uuid}.json")
            if raw.is_file():
                try:
                    validate_replay(read_json(raw), game, state)
                except (ValueError, OSError, KeyError, TypeError) as exc:
                    emit(f"完整牌谱缓存校验失败 · {game.uuid} · {exc}")
                else:
                    raw_ready.add(game.uuid)
        stage_path = cache_child(folder, "replay_progress.json")
        try:
            fetch_stage = read_json(stage_path) if stage_path.exists() else {}
            errors = fetch_stage.get("errors", {}) if isinstance(fetch_stage, dict) else None
            if not isinstance(errors, dict) or any(not isinstance(error, dict) for error in errors.values()):
                raise ValueError("取谱进度格式无效")
        except (OSError, ValueError) as exc:
            raise CheckpointError(f"取谱进度文件读取失败（{exc}）。完整牌谱和评分保存在原任务。") from None
        fetch_errors = {uuid: error for uuid, error in errors.items() if uuid not in raw_ready}
        last_blocker = fetch_stage.get("blocker")
        transport = None
        if not report_only and not args.history_only and not replay_imports:
            requested_transport = getattr(args, "replay_transport", None)
            if official:
                transport = "bridge" if authorized_bridge else "native"
            elif requested_transport == "bridge":
                transport = "bridge"
            elif (login or requested_transport == "native" or state.get("replay_transport") == "native"
                  or any(error.get("provider") == "雀魂国服" for error in fetch_errors.values())):
                transport = "native"
            if transport is not None:
                state["replay_transport"] = transport

        def update():
            save(folder, state, games)
            write_json(stage_path, {"uid": uid, "model": LOCAL_MODEL, "complete": sorted(raw_ready),
                                    "errors": fetch_errors, "blocker": last_blocker})
            scored = sum(g.rating is not None for g in games)
            progress(scored, len(eligible))
            phases(len(games), state["wanted"], len(raw_ready), len(eligible), scored)

        update()
        if official:
            write_json(official_status, read_json(official_status) | {"stage": "清单已锁定",
                       "folder": str(folder), "uid": uid, "nickname": state["nickname"], "wanted": state["wanted"],
                       "games": len(games), "checkpoint_ratings": sum(g.rating is not None for g in games)})
        if not report_only:
            write_json(LOCAL_OUTPUTS / "上次任务.json", {"folder": str(folder)})
        emit(f"Mortal {LOCAL_LABEL} · {state['nickname']} · {len(games)} 局 · {state['source']}")
        emit(f"任务目录：{folder}")
        blocked = None
        if not args.history_only and not paused() and any(g.rating is None for g in eligible):
            if (transport is None and not report_only and not replay_imports
                    and any(g.rating is None and g.uuid not in raw_ready for g in eligible)):
                emit("缺少完整牌谱。请导入牌谱、登录雀魂，或明确选择牌谱工房后继续。")
            blocked = analyze_games(engine, state, eligible, emit, update, paused, raw_ready, fetch_errors,
                                    cache_only=report_only, reanalyze=getattr(args, "fresh", False) and not report_only,
                                    login=login if transport == "native" else None,
                                    require_login=transport == "native", offline_download=bool(replay_imports) or transport is None,
                                    verify_first_download=official, authorized_bridge=authorized_bridge)
            if not report_only and not replay_imports:
                last_blocker = blocked
                update()
        if login and getattr(args, "refresh_metadata", False) and not paused() and not report_only and not blocked:
            try:
                refresh_matches(state["uid"], games, login, emit, paused, engine=engine())
            except (RuntimeError, OSError, ValueError) as exc:
                emit(f"战绩补取已停止，继续使用已保存的字段。{exc}")
        export(folder, state, games, show=not args.no_show, comprehensive_only=report_only,
               svg=getattr(args, "svg", False))
        done = sum(g.rating is not None for g in games)
        if official:
            audit = {"stage": "报告已导出", "scored": done,
                     "complete_replays": len(raw_ready), "blocker": blocked}
            write_json(official_status, read_json(official_status) | audit)
        emit(f"评分 {done}/{len(games)} 局。")
        if len(eligible) < len(games):
            emit("本地 VoidShine 模型为四人南场评分，其余场次显示可用战绩。")
        if blocked and (blocked.get("code") in REPLAY_LIMITS or blocked.get("code") in ACCESS_ERRORS):
            emit("完整牌谱下载因取谱限制暂停。限制解除后请点击「继续历史任务」。")
            return 3
        if blocked and blocked.get("code") == "BATCH_ACCESS_REQUIRED":
            return 5
        if blocked and (blocked.get("code") in LOGIN_ERRORS or blocked.get("stage") == "登录雀魂"):
            return 6
        if len(games) < state["wanted"] and not args.history_only and not report_only:
            emit(f"历史对局清单目前只有 {len(games)}/{state['wanted']} 场。可通过「刷新战绩」补取。")
            if all(g.rating is not None for g in eligible):
                return 4
        return 0 if (all(g.rating is not None for g in eligible) or args.history_only or report_only) else 2


def validate_replay(tenhou, game, state):
    if not isinstance(tenhou, dict):
        raise ValueError("完整牌谱必须是 Tenhou 6 JSON 对象。")
    hands = tenhou.get("log")
    if not isinstance(hands, list) or not hands or any(not isinstance(hand, list) or len(hand) != 17
            or not isinstance(hand[16], list) or not hand[16] for hand in hands):
        raise ValueError("完整牌谱缺少四麻对局的手牌事件或结算。")
    official = tenhou.get("_rating_meta") or {}
    if official and (official.get("uuid"), official.get("uid"), official.get("mode"),
                     official.get("seat")) != (game.uuid, state["uid"], game.mode_id, tenhou.get("_target_actor")):
        raise ValueError("完整牌谱的编号、房间或玩家视角与任务不符。")
    actor = target_seat(tenhou, game, None if official else state["nickname"])
    points = tenhou.get("sc")
    if points is not None:
        scores = points[::2]
        if len(scores) != 4 or any(type(score) is not int for score in scores) or (game.score is not None and scores[actor] != game.score):
            raise ValueError("完整牌谱的目标座位终局点数与战绩不符。")
        known_scores = state["known_scores"].get(game.uuid)
        if known_scores and scores != known_scores:
            raise ValueError("完整牌谱的四家终局点数与战绩不符。")
    return tenhou, actor


def import_full_replays(paths, games, state, raws, emit):
    selection = {game.uuid: game for game in games}
    for path in paths:
        path = Path(path)
        try:
            if path.stat().st_size > 64 * 1024 * 1024:
                raise ValueError("牌谱文件过大。")
            tenhou = read_json(path)
            if not isinstance(tenhou, dict) or not isinstance(tenhou.get("ref"), str):
                raise ValueError("缺少 Tenhou 6 牌谱编号。")
            game = selection.get(tenhou["ref"].lower())
            if game is None:
                raise ValueError("牌谱编号不在本任务的四麻南场清单中。")
            raw = cache_child(raws, f"{game.uuid}.json")
            if raw.exists():
                emit(f"{path.name} · 已有完整牌谱缓存")
                continue
            tenhou.pop("_rating_meta", None)
            tenhou.pop("_target_actor", None)
            if tenhou.get("sc") is None:
                raise ValueError("导入的牌谱缺少终局点数。")
            _, actor = validate_replay(tenhou, game, state)
            tenhou["_target_actor"] = actor
            write_json(raw, tenhou)
            emit(f"{path.name} · 完整牌谱已导入 · 目标座位 {actor}")
        except (ValueError, OSError, KeyError, TypeError) as exc:
            emit(f"{path.name} · 完整牌谱导入失败 · {exc}")


def score_replay(engine, raw, game, state, reviews, *, cache_only, reanalyze):
    report_path = reviews / raw.name
    if cache_only and not report_path.is_file():
        return None
    tenhou, actor = validate_replay(read_json(raw), game, state)
    profile = None
    if report_path.is_file() and not reanalyze:
        data = read_json(report_path)
    else:
        data, report_path, profile = engine().review(raw, actor, reviews, game.uuid)
    if data.get("player_id") != actor:
        raise ValueError("检讨报告的目标座位与原始牌谱不符。")
    scores = settled_final_scores(data["mjai_log"], tenhou)
    known_scores = state["known_scores"].get(game.uuid)
    if known_scores and scores != known_scores:
        raise ValueError("检讨转换后的四家终局点数与历史清单不一致。")
    order = sorted(range(4), key=lambda seat: (-scores[seat], seat))
    if game.score is not None and scores[actor] != game.score:
        raise ValueError("目标座位的终局点数与历史清单不一致。")
    if game.rank is not None and len(set(scores)) == 4 and order.index(actor) + 1 != game.rank:
        raise ValueError("目标座位的顺位与历史清单不一致。")
    scored = replace(game, seat=actor, error="")
    apply_report(scored, data, LOCAL_MODEL, require_decisions=True)
    if profile is not None:
        write_json(report_path, data)
    if scored.score is None:
        scored.score = scores[actor]
    if scored.rank is None and len(set(scores)) == 4:
        scored.rank = order.index(actor) + 1
    vars(game).update(vars(scored))
    return f" · {profile['device']} {profile['review_wall_seconds']:.1f} 秒" if profile else " · 本地缓存"


def analyze_games(engine, state, games, emit, update, paused, raw_ready, fetch_errors, *, cache_only, reanalyze, login,
                  require_login=False, offline_download=False, verify_first_download=False, authorized_bridge=False):
    uid = state["uid"]
    raws = cache_child(LOCAL_OUTPUTS, "牌谱", str(uid))
    reviews = cache_child(LOCAL_OUTPUTS, "逐局检讨", str(uid))
    raws.mkdir(parents=True, exist_ok=True)
    reviews.mkdir(parents=True, exist_ok=True)
    blocked = None
    batch = authorized_bridge or sum(game.rating is None and game.uuid not in raw_ready for game in games) > 1
    for game in games:
        if paused():
            break
        raw = cache_child(raws, f"{game.uuid}.json")
        label = game.when or game.uuid
        downloaded_now = False
        if game.uuid not in raw_ready and not cache_only and game.rating is None:
            candidate = cache_child(raws, f"{game.uuid}.pending.json")
            try:
                recovered = None if candidate.exists() else saved_replay(game, uid, state["known_scores"].get(game.uuid))
                if candidate.is_file():
                    emit(f"{label}  校验上次已下载的完整牌谱")
                elif recovered is not None:
                    emit(f"{label}  恢复已保存的完整牌谱")
                    write_json(candidate, recovered)
                elif not blocked and not offline_download:
                    if require_login and not login:
                        raise ReplayFetchError("此任务使用雀魂国服登录取谱。请在本机重新登录，再继续原任务。",
                                               provider="雀魂国服", stage="检查登录状态", code="LOGIN_REQUIRED")
                    provider = "雀魂国服 fetchGameRecord" if login else "牌谱工房"
                    emit(f"{label}  完整牌谱下载 · {provider}")
                    engine().fetch(game, candidate, uid, login, batch=batch)
                    downloaded_now = True
                else:
                    continue
                tenhou, actor = validate_replay(read_json(candidate), game, state)
                if downloaded_now and authorized_bridge and str(tenhou.get("ref") or "").lower() != game.uuid:
                    raise ValueError("牌谱工房返回的完整牌谱缺少与任务一致的 UUID。")
                if raw.is_file():
                    raw.rename(raw.with_suffix(f".{time.time_ns()}.invalid.json"))
                candidate.replace(raw)
                game.seat = actor
                meta = tenhou.get("_rating_meta") or {}
                if state["nickname"] == str(uid) and meta.get("nickname"):
                    state["nickname"] = meta["nickname"]
                raw_ready.add(game.uuid)
                fetch_errors.pop(game.uuid, None)
                game.error = ""
                update()
                emit(f"{label}  完整牌谱已保存 · 目标座位 {actor}")
            except (RuntimeError, ValueError, OSError, KeyError, TypeError) as exc:
                error = {"provider": getattr(exc, "provider", None), "stage": getattr(exc, "stage", "读取或校验完整牌谱"),
                         "code": getattr(exc, "code", None), "retry_at": getattr(exc, "retry_at", None),
                         "message": str(exc)}
                preflight = {"等待解除限制", "检查登录状态", "检查取谱授权"}
                if error["stage"] not in preflight or game.uuid not in fetch_errors:
                    fetch_errors[game.uuid] = error
                game.error = f"完整牌谱下载 · {error['stage']} · {exc}"
                emit(f"{label}  {game.error}")
                if isinstance(exc, RuntimeError) and error["code"] not in (1203, 1204):
                    blocked = error
                if (require_login or authorized_bridge) and error["code"] in ACCESS_ERRORS:
                    blocked = error
                if verify_first_download and (downloaded_now or error["code"] == 1203):
                    blocked = error
                if candidate.is_file() and isinstance(exc, (ValueError, KeyError, TypeError)):
                    archived = candidate.with_suffix(f".{time.time_ns()}.invalid.json")
                    try:
                        candidate.rename(archived)
                    except OSError as archive_error:
                        emit(f"原始下载已保留，暂时无法归档。{archive_error}")
                update()
                continue
        if paused():
            break
        if game.rating is not None or game.uuid not in raw_ready:
            continue
        try:
            timing = score_replay(engine, raw, game, state, reviews, cache_only=cache_only,
                                  reanalyze=reanalyze or (downloaded_now and verify_first_download))
            if timing is not None:
                emit(f"{label}  Rating {game.rating:.1f}  一致率 {game.accordance:.1%}{timing}")
                if downloaded_now and verify_first_download:
                    emit(f"首份完整牌谱评分已核对 · {game.uuid} · 房间 {game.mode_id} · 座位 {game.seat}")
                    verify_first_download = False
        except (RuntimeError, ValueError, OSError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
            game.error = f"本地 Mortal 评分 · {exc}"
            emit(f"{label}  {game.error}")
            if downloaded_now and verify_first_download:
                blocked = {"provider": "本地 Mortal", "stage": "首份新牌谱评分", "code": None,
                           "retry_at": None, "message": str(exc)}
        finally:
            update()
    return blocked
