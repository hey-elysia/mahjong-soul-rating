"""雀魂 rating 批量跑谱 + 折线图工具.

流程:
  1. 从雀魂牌谱屋 (amae-koromo) 取该玩家最近的对局列表 (可按场次类型筛选) + 一份战绩概览
  2. 逐局提交到 mjai.ekyu.moe, 用 Mortal 4.1b 跑谱, 取回分数(rating) 与 AI 一致率
  3. 输出 CSV 明细 + PNG 图 (上图 rating/AI一致率, 下图 每局 pt 与段位分走势)

用法:
    python mahjong_rating.py --id 12345678 --games 20 --mode 玉
    python mahjong_rating.py --name 示例玩家 --games 30 --mode 玉 --mode 玉东

依赖: requirements.txt (playwright + matplotlib), 以及本机安装的 Edge / Chrome.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import os
import pathlib
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from itertools import accumulate
from typing import Any
from zoneinfo import ZoneInfo

# --------------------------------------------------------------------------------------
# 常量
# --------------------------------------------------------------------------------------

from rating_review import MODEL as MODEL_TAG
from rating_sources import encoded_id

CHINA = ZoneInfo("Asia/Shanghai")

# GameMode 常量, 取自 amae-koromo: src/data/types/gameMode.ts
MODES: dict[str, int] = {
    "王座": 16, "玉": 12, "金": 9,
    "王东": 15, "玉东": 11, "金东": 8,
    "三王座": 26, "三玉": 24, "三金": 22,
    "三王东": 25, "三玉东": 23, "三金东": 21,
}
MODE_BY_ID = {v: k for k, v in MODES.items()}
# 概览文字里用的完整场次名
MODE_FULL = {16: "王座之间", 12: "玉之间", 9: "金之间", 15: "王东", 11: "玉东", 8: "金东",
             26: "三王座", 24: "三玉之间", 22: "三金之间", 25: "三王东", 23: "三玉东",
             21: "三金东"}

# 段位: 取自 amae-koromo: src/data/types/level.ts 的 LEVEL_MAX_POINTS
# 索引 = (大段位 - 1) * 3 + (小段位 - 1); 雀豪1 -> 9 -> 2800, 雀豪3 -> 11 -> 3600
LEVEL_MAX_POINTS = [20, 80, 200, 600, 800, 1000, 1200, 1400, 2000, 2800, 3200, 3600, 4000, 6000, 9000]
KONTEN_MAX_POINTS = 2000
RANK_SHORT = {1: "初心", 2: "雀士", 3: "雀杰", 4: "豪", 5: "圣", 6: "魂天", 7: "魂天"}

def level_info(level_id: int | None) -> tuple[str, int]:
    """段位 id -> (名称, 该段位分数上限), 例如 10401 -> ("豪1", 2800)."""
    if not level_id:
        return "-", 0
    real = level_id % 10000
    major, minor = real // 100, real % 100
    name = RANK_SHORT.get(major, f"?{major}")
    if major >= 6:
        return name, KONTEN_MAX_POINTS
    idx = (major - 1) * 3 + (minor - 1)
    cap = LEVEL_MAX_POINTS[idx] if 0 <= idx < len(LEVEL_MAX_POINTS) else KONTEN_MAX_POINTS
    return f"{name}{minor}", cap


# --------------------------------------------------------------------------------------
# 数据模型
# --------------------------------------------------------------------------------------


@dataclass
class Game:
    uuid: str
    mode_id: int
    start_time: int | None
    seat: int | None
    rank: int | None
    score: int | None
    record_url: str
    pt_delta: int | None = None       # 该局段位分变化 (±pt)
    rating: float | None = None       # 0-100, 页面上显示的"分数"
    accordance: float | None = None   # 0-1, AI 一致率
    accordance_detail: str = ""       # 形如 "34/45"
    task_id: str = ""                 # mjai 任务号, 存下来以便中断后直接取结果
    error: str = ""
    bad5: int | None = None
    bad10: int | None = None
    reviewed: int | None = None

    @property
    def when(self) -> str:
        return datetime.fromtimestamp(self.start_time, CHINA).strftime("%Y-%m-%d %H:%M") if self.start_time else ""


# --------------------------------------------------------------------------------------
# 对局与战绩
# --------------------------------------------------------------------------------------

def to_game(raw: dict[str, Any], uid: int) -> Game | None:
    players = raw.get("players") or []
    seat = next((i for i, p in enumerate(players) if str(p.get("accountId")) == str(uid)), None)
    if seat is None:
        return None
    scores = [p.get("score", 0) for p in players]
    my_score = players[seat].get("score", 0)
    # 同点雀魂按起家顺序排名, players 数组就是起家顺序
    rank = 1 + sum(1 for i, s in enumerate(scores)
                   if s > my_score or (s == my_score and i < seat))
    return Game(
        uuid=raw["uuid"],
        mode_id=raw.get("modeId", 0),
        start_time=raw.get("startTime", 0),
        seat=seat,
        rank=rank,
        score=my_score,
        record_url=f"https://game.maj-soul.com/1/?paipu={raw['uuid']}_a{encoded_id(uid)}",
        pt_delta=players[seat].get("gradingScore"),
    )


def pct(x: float | None) -> str:
    return "-" if x is None else f"{x * 100:.1f}%"


def ago(now_s: int, then_s: int) -> str:
    d = max(0, now_s - then_s)
    if d < 3600:
        return f"{d // 60}分前"
    if d < 86400:
        return f"{d // 3600}时前"
    return f"{d // 86400}日前"


def format_overview(ov: dict[str, Any], games: list[Game], mode_names: str, uid: int) -> list[str]:
    """拼出概览文本: 玩家信息 + 「最近 N 场 / 总体」两列完整统计 + 安定段."""
    stats = ov.get("all") or {}
    recent = ov.get("recent") or {}
    all_ext = ov.get("allExt") or {}
    recent_ext = ov.get("recentExt") or {}
    now_s = int((ov.get("now") or time.time() * 1000) / 1000)

    nick = stats.get("nickname") or ov.get("nickname") or str(uid)
    lv_name, lv_cap = level_info((stats.get("level") or {}).get("id"))
    lv_score = (stats.get("level") or {}).get("score")
    mx_name, mx_cap = level_info((stats.get("max_level") or {}).get("id"))
    mx_score = (stats.get("max_level") or {}).get("score")

    n_recent = recent.get("count") or len(games)
    col_a, col_b = f"最近 {n_recent} 场", "总体"
    w_label, w_a = 12, 26

    def pad(s: str, width: int) -> str:
        return s + " " * max(0, width - disp_len(s))

    def rates(d: dict[str, Any]) -> str:
        rr = d.get("rank_rates") or []
        return "/".join(f"{x * 100:.1f}" for x in rr[:4]) if rr else "-"

    def val(d: dict[str, Any], key: str, fmt: str = "{:.1f}") -> str:
        v = d.get(key)
        return fmt.format(v) if isinstance(v, (int, float)) else "-"

    def cnt(key: str) -> str:
        return str((ov.get(key) or {}).get("count", "-"))

    def row(label: str, a: str, b: str) -> str:
        return pad(label, w_label) + pad(a, w_a) + b

    rows: list[tuple[str, str, str]] = [
        ("场数", str(recent.get("count", "-")), str(stats.get("count", "-"))),
        ("1~4位 %", rates(recent), rates(stats)),
        ("平均顺位", val(recent, "avg_rank", "{:.3f}"), val(stats, "avg_rank", "{:.3f}")),
        ("和牌率", pct(recent_ext.get("和牌率")), pct(all_ext.get("和牌率"))),
        ("放铳率", pct(recent_ext.get("放铳率")), pct(all_ext.get("放铳率"))),
        ("自摸率", pct(recent_ext.get("自摸率")), pct(all_ext.get("自摸率"))),
        ("默听率", pct(recent_ext.get("默听率")), pct(all_ext.get("默听率"))),
        ("流局率", pct(recent_ext.get("流局率")), pct(all_ext.get("流局率"))),
        ("流听率", pct(recent_ext.get("流听率")), pct(all_ext.get("流听率"))),
        ("副露率", pct(recent_ext.get("副露率")), pct(all_ext.get("副露率"))),
        ("立直率", pct(recent_ext.get("立直率")), pct(all_ext.get("立直率"))),
        ("和了巡数", val(recent_ext, "和了巡数", "{:.2f}"), val(all_ext, "和了巡数", "{:.2f}")),
        ("平均打点", val(recent_ext, "平均打点", "{:.0f}"), val(all_ext, "平均打点", "{:.0f}")),
        ("平均铳点", val(recent_ext, "平均铳点", "{:.0f}"), val(all_ext, "平均铳点", "{:.0f}")),
        ("被飞率", pct(recent.get("negative_rate")), pct(stats.get("negative_rate"))),
    ]

    rated = [g.rating for g in games if g.rating is not None]
    accs = [g.accordance for g in games if g.accordance is not None]
    deltas = [g.pt_delta for g in games if g.pt_delta is not None]

    lines = [
        f"{nick} (UID {uid})",
        f"{lv_name} {lv_score if lv_score is not None else '-'}/{lv_cap or '-'}   最高段位 {mx_name} {mx_score if mx_score is not None else '-'}/{mx_cap or '-'}",
        f"{mode_names}   对战数 {stats.get('count', '-')}   "
        f"近1日/周/月 {cnt('d1')}/{cnt('d7')}/{cnt('d30')}",
        f"最近对战 {ago(now_s, games[0].start_time) if games and games[0].start_time else '-'}   "
        "最近战绩 ["
        + "".join(str(g.rank or "-") for g in sorted(games, key=lambda g: g.start_time or 0)[-10:]) + "]",
        "",
        pad("", w_label) + pad(col_a, w_a) + col_b,
        pad("-" * 10, w_label) + pad("-" * 18, w_a) + "-" * 12,
    ]
    lines += [row(label, a, b) for label, a, b in rows]
    lines.append("")
    if rated:
        n_fail = len(games) - len(rated)
        tail = f"，未取得评分 {n_fail} 局" if n_fail else ""
        lines.append(f"跑谱成功 {len(rated)}/{len(games)} 局{tail}")
        lines.append(f"Rating 均 {statistics.fmean(rated):.1f}")
    else:
        lines.append(f"已评分 0/{len(games)} 局")
    if accs:
        lines.append(f"AI 一致率 均 {statistics.fmean(accs) * 100:.1f}%")
    if deltas:
        lines.append(f"pt 合计 {sum(deltas):+d} (均 {statistics.fmean(deltas):+.1f}/局)")
    lines.append("")
    lines += stability_lines(deltas, lv_cap, lv_score, lv_name)
    return lines


def stability_lines(deltas: list[int], cap: int, score: int | None, lv_name: str) -> list[str]:
    """安定段 / 预计升段 (按最近 N 局实测 pt 的简易估算, 与牌谱屋统计口径不同)."""
    if not deltas:
        return ["安定段    -"]
    avg = statistics.fmean(deltas)
    if avg > 0.5:
        trend = "走势向上"
    elif avg < -0.5:
        trend = "走势向下, 注意掉段"
    else:
        trend = "基本持平"
    out = [f"安定段    {lv_name}", f"近{len(deltas)}局均 {avg:+.1f}pt/局, {trend}"]
    if avg > 0 and isinstance(score, int) and cap:
        need = max(0, cap - score)
        out.append(f"预计 {int(need / avg) + 1} 战后升段" if need else "已满段分")
    return out


def disp_len(s: str) -> int:
    """中文按 2 列宽计算, 让边框对得齐."""
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def print_overview(lines: list[str]) -> None:
    width = max(disp_len(x) for x in lines) + 2
    bar = "+" + "-" * (width + 2) + "+"
    print("    " + bar)
    for ln in lines:
        print("    | " + ln + " " * (width - disp_len(ln)) + " |")
    print("    " + bar)


# --------------------------------------------------------------------------------------
# 阶段三: 输出
# --------------------------------------------------------------------------------------


def cumulative_pt(done: list[Game], score_now: int | None, cap: int) -> list[float | None]:
    """从当前段位分往前反推每局结束时的段位分; 跨段(越界)处断开为 None."""
    if score_now is None:
        return [None] * len(done)
    series: list[float | None] = [None] * len(done)
    cur: float | None = float(score_now)
    for i in range(len(done) - 1, -1, -1):
        if cur is None:
            break
        if cur < 0 or (cap and cur > cap):  # 说明这几局里升/降过段, 分数被重置了
            break
        series[i] = cur
        d = done[i].pt_delta
        if d is None:
            cur = None
        else:
            cur -= d
    return series


def draw_chart(games: list[Game], uid: int | None, nickname: str, overview: list[str],
               level_score: int | None, level_cap: int, out_png: pathlib.Path, model: str = MODEL_TAG) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    matplotlib.rcParams["font.sans-serif"] = [
        "Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Source Han Sans SC", "DejaVu Sans"]
    matplotlib.rcParams["axes.unicode_minus"] = False

    done = sorted(games, key=lambda g: g.start_time or 0)  # 全部对局(失败的也留个位置)
    ok_ratings = [g.rating for g in done if g.rating is not None]

    xs = list(range(1, len(done) + 1))
    ratings = [g.rating for g in done]
    failed = [x for x, r in zip(xs, ratings) if r is None]
    plot_r = [r if r is not None else float("nan") for r in ratings]
    accs = [g.accordance * 100 if g.accordance is not None else None for g in done]
    deltas = [g.pt_delta for g in done]
    lab_size = 7 if len(xs) <= 24 else 6

    # 左: 两张图; 右: 概览文字
    fig = plt.figure(figsize=(15, 9.5), dpi=130)
    ax = fig.add_axes([0.058, 0.545, 0.585, 0.365])
    ax_pt = fig.add_axes([0.058, 0.085, 0.585, 0.33], sharex=ax)

    # ---------------- 上图: rating + AI 一致率 ----------------
    if ok_ratings:
        ax.plot(xs, plot_r, marker="o", lw=2, color="#1f77b4", label="Rating (分数)")
        avg = statistics.fmean(ok_ratings)
        ax.axhline(avg, ls="--", lw=1.8, color="#d62728", label=f"平均 Rating = {avg:.1f}")
    else:
        ax.text(0.5, 0.5, "暂无 Mortal 评分", ha="center", va="center", transform=ax.transAxes)
    lo, hi = min(ok_ratings, default=0), max(ok_ratings, default=100)
    annotation_step = max(1, (len(xs) + 24) // 25)
    for x, y in zip(xs, ratings):
        if y is None:  # 这一局没跑出来, 跳过标注
            continue
        if (x - 1) % annotation_step and x != len(xs) and y != lo:
            continue
        ax.annotate(f"{y:.1f}", (x, y), textcoords="offset points", xytext=(0, 9),
                    ha="center", fontsize=lab_size, color="#1f77b4",
                    bbox=dict(boxstyle="round,pad=0.12", fc="white", ec="none", alpha=0.75))
    ax.set_ylabel("Rating", color="#1f77b4")
    ax.tick_params(axis="y", labelcolor="#1f77b4")
    pad = max(2.0, (hi - lo) * 0.2)
    ax.set_ylim(lo - pad, hi + pad)
    if failed:  # 跑谱失败的局: 在底部打灰叉, 并写进图例
        ax.plot(failed, [lo - pad * 0.55] * len(failed), marker="x", ms=9, mew=2.2,
                color="#7f7f7f", ls="none", label=f"未取得评分 {len(failed)} 局")
    ax.grid(alpha=0.25)

    pts = [(x, a) for x, a in zip(xs, accs) if a is not None]
    h1, l1 = ax.get_legend_handles_labels()
    if pts:
        ax_acc = ax.twinx()
        ax_acc.plot([p[0] for p in pts], [p[1] for p in pts], marker="s", ms=4, lw=1.5,
                    color="#2ca02c", alpha=0.85, label="AI 一致率 (%)")
        ax_acc.set_ylabel("AI 一致率 (%)", color="#2ca02c")
        ax_acc.tick_params(axis="y", labelcolor="#2ca02c")
        ax_acc.set_ylim(0, 100)
        h2, l2 = ax_acc.get_legend_handles_labels()
        h1, l1 = h1 + h2, l1 + l2
    if h1:
        ax.legend(h1, l1, loc="upper left", bbox_to_anchor=(0, -0.095), ncol=2, framealpha=0.92)

    # ---------------- 下图: 每局 pt 变化 + 段位分走势 ----------------
    deltas_f = [d if d is not None else 0 for d in deltas]
    known = [(x, d) for x, d in zip(xs, deltas) if d is not None]
    if not known:
        ax_pt.text(0.5, 0.55, "暂无段位分变化数据", ha="center", transform=ax_pt.transAxes)
        ax_pt.set_yticks([])
    ax_pt.bar([x for x, _ in known], [d for _, d in known], color=["#2ca02c" if d >= 0 else "#d62728" for _, d in known],
              alpha=0.75, width=0.62, label="每局段位分变化 (±pt)")
    ax_pt.axhline(0, color="#888", lw=1)
    for x, d in zip(xs, deltas):
        if not d:  # None 或 0 就不用标了
            continue
        up = d > 0
        ax_pt.annotate(f"{d:+d}", (x, d), textcoords="offset points",
                       xytext=(0, 4 if up else -4), ha="center",
                       va="bottom" if up else "top", fontsize=lab_size,
                       color="#2ca02c" if up else "#d62728")
    ax_pt.set_ylabel("段位分变化 (pt)")
    if any(d is not None for d in deltas):
        span = max(abs(d) for d in deltas_f) or 1
        ax_pt.set_ylim(-span * 1.6, span * 1.6)
    ax_pt.grid(alpha=0.25)

    cum = cumulative_pt(done, level_score, level_cap)
    cumulative_label = "段位分走势"
    if level_score is None and len(known) == len(done):
        cum = list(accumulate(d for _, d in known))
        cumulative_label = "所选对局累计净增减"
    cum_pts = [(x, c) for x, c in zip(xs, cum) if c is not None]
    if len(cum_pts) >= 2:
        ax_cum = ax_pt.twinx()
        ax_cum.plot([p[0] for p in cum_pts], [p[1] for p in cum_pts], marker="D", ms=4,
                    lw=1.8, color="#9467bd", label=cumulative_label)
        ax_cum.set_ylabel(cumulative_label, color="#9467bd")
        ax_cum.tick_params(axis="y", labelcolor="#9467bd")
        ax_cum.margins(y=0.12)
        if len(cum_pts) < len(xs):
            ax_cum.set_title("（段位分走势在升/降段处断开）", fontsize=8, color="#888")

        # 标出最高 / 最低 / 最近那一场
        hi_x, hi_y = max(cum_pts, key=lambda p: p[1])
        lo_x, lo_y = min(cum_pts, key=lambda p: p[1])
        last_x, last_y = cum_pts[-1]
        marks = [
            (hi_x, hi_y, f"最高 {hi_y:.0f}", "#d62728", (0, 13), "^"),
            (lo_x, lo_y, f"最低 {lo_y:.0f}", "#2ca02c", (0, -19), "v"),
            (last_x, last_y, f"最近 {last_y:.0f}", "#ff7f0e",
             (0, 27) if last_x == hi_x else (0, 13), "o"),
        ]
        for mx, my, text, color, off, mk in marks:
            ax_cum.plot([mx], [my], marker=mk, ms=7, color=color, ls="none", zorder=5)
            ax_cum.annotate(text, (mx, my), textcoords="offset points", xytext=off,
                            ha="center", fontsize=7.5, color=color, weight="bold", zorder=6,
                            bbox=dict(boxstyle="round,pad=0.18", fc="white", ec=color,
                                      lw=0.8, alpha=0.9))

        h3, l3 = ax_pt.get_legend_handles_labels()
        h4, l4 = ax_cum.get_legend_handles_labels()
        ax_pt.legend(h3 + h4, l3 + l4, loc="lower left", framealpha=0.92)
    elif known:
        ax_pt.legend(loc="lower left", framealpha=0.92)

    ax_pt.set_xlabel("最近对局 (由旧到新)")
    step = max(1, (len(xs) + 24) // 25)  # 刻度最多 25 个, 局数多了隔几个标一个
    ax_pt.set_xticks(xs[::step])
    ax_pt.set_xlim(0.5, len(xs) + 0.5)

    modes = ", ".join(sorted({MODE_FULL.get(g.mode_id, str(g.mode_id)) for g in done if g.mode_id}))
    player = nickname if uid is None or nickname == str(uid) else f"{nickname} ({uid})"
    room = f" [{modes}]" if modes else ""
    coverage = f"{len(done)} 场" if len(ok_ratings) == len(done) else f"已评分 {len(ok_ratings)}/{len(done)} 场"
    ax.set_title(f"{player}   Mortal {model}   {coverage}{room}", fontsize=12)

    # ---------------- 右侧: 概览文字 ----------------
    fig.text(0.708, 0.955, "\n".join(overview), va="top", ha="left",
             fontsize=9, linespacing=1.58, family="Microsoft YaHei")

    # 右下角的空白处放个吉祥物 (有 turtle.png 才画, 没有就当无事发生)
    icon = pathlib.Path(__file__).with_name("turtle.png")
    if icon.exists():
        try:
            from matplotlib.offsetbox import AnnotationBbox, OffsetImage
            ab = AnnotationBbox(OffsetImage(plt.imread(str(icon)), zoom=0.34),
                                (0.94, 0.06), xycoords="figure fraction",
                                frameon=False, box_alignment=(0.5, 0.5))
            fig.add_artist(ab)
        except Exception:  # noqa: BLE001
            pass

    fig.savefig(out_png)
    plt.close(fig)
    print(f"  [OK] 图 (rating + pt): {out_png}")


def open_file(path: pathlib.Path) -> None:
    """用系统默认程序打开文件 (跑完直接把图弹出来看)."""
    try:
        if sys.platform == "win32":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception as exc:  # noqa: BLE001
        print(f"  ! 打不开图片查看器 ({exc}), 图片在: {path}")


def write_csv(games: list[Game], path: pathlib.Path) -> None:
    rows = sorted(games, key=lambda g: g.start_time or 0)
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["时间", "场次", "顺位", "点数", "段位分变化", "分数(rating)", "AI一致率",
                    "一致率明细", "5% 恶手率", "10% 恶手率", "恶手统计分母", "牌谱", "备注"])
        for g in rows:
            w.writerow([
                g.when, MODE_BY_ID.get(g.mode_id, g.mode_id or ""), g.rank, g.score,
                "" if g.pt_delta is None else g.pt_delta,
                "" if g.rating is None else g.rating,
                "" if g.accordance is None else f"{g.accordance * 100:.1f}%",
                g.accordance_detail, pct(g.bad5 / g.reviewed) if g.reviewed else "",
                pct(g.bad10 / g.reviewed) if g.reviewed else "", g.reviewed, g.record_url, g.error,
            ])
    print(f"  [OK] 明细 CSV: {path}")


# --------------------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------------------


def main() -> int:
    from rating_workflow import run

    for stream in (sys.stdout, sys.stderr):  # 别让 Windows 控制台编码把程序搞崩
        try:
            stream.reconfigure(errors="replace")  # type: ignore[union-attr]
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(description="雀魂批量跑谱和 Rating / 段位分趋势图")
    who = ap.add_mutually_exclusive_group()
    who.add_argument("--id", help="雀魂 UID")
    who.add_argument("--name", help="雀魂昵称")
    ap.add_argument("--games", type=int, default=50, help="跑最近多少局 (默认 50)")
    ap.add_argument("--mode", action="append", default=None,
                    help=f"场次类型, 可重复使用: {' / '.join(MODES)} (默认 玉)")
    ap.add_argument("--concurrency", type=int, default=1,
                    help="同时运行的 Mortal 任务数 (默认 1)")
    ap.add_argument("--backend", choices=("local", "web"), default="local", help="分析后端，默认 local")
    ap.add_argument("--out", help="输出目录（本地任务默认按模型和对局数保存）")
    ap.add_argument("--no-show", action="store_true", help="跑完不自动弹出图片窗口")
    ap.add_argument("--fresh", action="store_true",
                    help="连跑谱缓存一起清掉, 全部重新跑 (默认保留缓存以便断点续跑)")
    ap.add_argument("--import-file", help="逐行导入雀魂分享链接，须同时提供 --id")
    ap.add_argument("--resume", action="store_true", help="继续指定输出目录中的已保存任务")
    ap.add_argument("--history-only", action="store_true", help="只查询或导入牌谱并输出战绩")
    ap.add_argument("--report-only", action="store_true", help="基于本机缓存重绘综合报告")
    ap.add_argument("--refresh-history", action="store_true", help="尝试刷新牌谱清单")
    ap.add_argument("--svg", action="store_true", help="附加导出综合图 SVG")
    args = ap.parse_args()
    if not args.resume and not (args.id or args.name):
        ap.error("请提供 --id 或 --name，或者使用 --resume。")
    if args.resume and not args.out:
        ap.error("继续历史任务时请提供 --out。")
    if args.backend == "web" and not args.out:
        args.out = "rating_out"
    args.mode = args.mode or ["玉"]
    try:
        return asyncio.run(run(args))
    except (RuntimeError, ValueError) as exc:
        print(f"任务停止：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已中断 (进度保存在 results.json, 重跑会自动续上)")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
