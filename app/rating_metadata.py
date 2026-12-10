"""Keep verified replay settlement and profile snapshots independent of the AI model."""

import time
from rating_paths import OUTPUTS
from rating_sources import read_json, write_json

METADATA = OUTPUTS / "战绩缓存"


def load_metadata(uid):
    path = METADATA / f"{int(uid)}.json"
    return read_json(path) if path.exists() else {"profile": {}, "games": {}}


def refresh_matches(uid, games, login, emit=print, paused=lambda: False, engine=None, *, list_history=True):
    from rating_local import LocalMortal
    from rating_workflow import job_lock

    METADATA.mkdir(parents=True, exist_ok=True)
    path = METADATA / f"{int(uid)}.json"
    with job_lock(METADATA):
        result = load_metadata(uid)
        matching = {game.uuid: game for game in games}
        session = engine or LocalMortal()

        def accept(row):
            game = matching.get(row.get("uuid"))
            if (game is not None and row.get("uid") == uid and row.get("mode") == game.mode_id
                    and (game.seat is None or row.get("seat") == game.seat)
                    and (game.score is None or row.get("score") == game.score)):
                old = result["games"].get(game.uuid, {})
                delta = row.get("pt_delta")
                if type(delta) is int or type(old.get("pt_delta")) is not int:
                    result["games"][game.uuid] = row | {"source": "雀魂官方 grading_score"}

        def missing():
            return [uuid for uuid, game in matching.items() if game.pt_delta is None and
                    type(result["games"].get(uuid, {}).get("pt_delta")) is not int]

        def backoff():
            end = time.monotonic() + 3
            while not paused() and (remaining := end - time.monotonic()) > 0:
                time.sleep(min(remaining, 0.2))

        try:
            profile = session.open_session(login)
            if profile and profile.get("uid") == uid:
                result["profile"] = profile
                write_json(path, result)
                offset = 0
                while list_history and missing() and offset < 1000 and not paused():
                    page = session.request({"uid": uid, "list_start": offset})
                    for row in page["rows"]:
                        accept(row)
                    write_json(path, result)
                    offset += page["received"]
                    if not page["received"] or offset >= page["total"]:
                        break
                todo = missing()
                for i in range(0, len(todo), 8):
                    if paused():
                        break
                    page = session.request({"uid": uid, "metadata_uuids": todo[i:i + 8]})
                    for row in page["rows"]:
                        accept(row)
                    write_json(path, result)
                    emit(f"已核验 {len(games) - len(missing())}/{len(games)} 场真实 PT。")
                    if missing():
                        backoff()
            for uuid in missing():
                if paused():
                    break
                if uuid in result["games"]:
                    # An absent proto3 scalar is also how a real 0 is encoded. Keep it unverified.
                    continue
                row = session.request({"uuid": uuid, "uid": uid, "mode": matching[uuid].mode_id, "metadata_only": True})
                accept(row["metadata"])
                write_json(path, result)
                emit(f"已核验 {len(games) - len(missing())}/{len(games)} 场真实 PT。")
                backoff()
        except (RuntimeError, OSError, ValueError) as exc:
            result["last_error"] = str(exc)
            write_json(path, result)
            raise
        else:
            if not paused():
                result.pop("last_error", None)
                write_json(path, result)
        finally:
            if engine is None:
                session.close()
        available = sum(game.pt_delta is not None or result["games"].get(uuid, {}).get("pt_delta") is not None
                        for uuid, game in matching.items())
        emit(f"已核验 {available}/{len(games)} 场真实 PT。")
        return result
