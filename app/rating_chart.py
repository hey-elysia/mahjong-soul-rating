"""Render the reusable, static Chinese Rating dashboard."""

import math
from statistics import fmean

from rating_report import beijing, display
from rating_stats import TECH_METRICS

INK = "#183048"
MUTED = "#556b80"
GRID = "#e2ebf2"
BLUE = "#145c9e"
TEAL = "#087970"
PURPLE = "#6955a1"
RED = "#ae5249"


def render_dashboard(report, output):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.patches import FancyBboxPatch, Rectangle

    installed = {font.name for font in font_manager.fontManager.ttflist}
    family = next((name for name in ("Microsoft YaHei", "Noto Sans CJK SC", "SimHei") if name in installed), "DejaVu Sans")
    with plt.rc_context({"font.family": family,
                         "axes.unicode_minus": False, "svg.fonttype": "path"}):
        fig = plt.figure(figsize=(16, 10.5), dpi=150, facecolor="#f2f6f9")
        fig.add_artist(Rectangle((0, .879), 1, .121, transform=fig.transFigure, facecolor=INK, zorder=-2))
        for bounds in ((.031, .475, .627, .271), (.676, .475, .293, .271),
                       (.031, .082, .627, .373), (.676, .082, .293, .373)):
            fig.add_artist(FancyBboxPatch(bounds[:2], *bounds[2:], boxstyle="round,pad=.006,rounding_size=.013",
                                         transform=fig.transFigure, facecolor="white", edgecolor=GRID, zorder=-1))
        draw_header(fig, report)
        draw_trend(fig, report)
        draw_technical(fig, report)
        draw_settlement(fig, report)
        draw_comparison(fig, report)
        n = report["overview"]
        fig.text(.042, .048, f"数据覆盖  |  {n['scored']}/{n['matches']} 场评分    "
                 f"{n['hands_matches']}/{n['matches']} 场手牌事件    {n['pt_count']}/{n['matches']} 场段位分",
                 fontsize=9, color=MUTED)
        fig.text(.958, .048, "顺序由早到晚  /  时间采用北京时间", ha="right", fontsize=9, color=MUTED)
        fig.savefig(output, facecolor=fig.get_facecolor())
        plt.close(fig)


def draw_header(fig, report):
    latest, data, profile = report["latest"], report["overview"], report["profile"]
    title = "雀魂近期 Rating 分析" if data["scored"] else "雀魂战绩统计"
    if 0 < data["scored"] < data["matches"]:
        title += f" · 已评分 {data['scored']}/{data['matches']} 场"
    fig.text(.04, .959, title, fontsize=11, color="#bfdae9", weight="bold")
    fig.text(.04, .918, report["nickname"], fontsize=27, color="white", weight="bold")
    fig.text(.46, .950, f"UID {report['uid']}    /    {'、'.join(report['rooms'])}    /    {data['matches']} 场",
             fontsize=12, color="white", weight="bold")
    fig.text(.46, .920, report["model"] if data["scored"] else "本批暂无真实 Rating", color="#bfdae9", fontsize=11)
    fig.text(.04, .895, f"样本  {beijing(report['first_time'], '%Y-%m-%d')} 至 {beijing(report['last_time'], '%Y-%m-%d')}  ·  "
             f"最近一场 {beijing(latest['start_time'] if latest else None)}", color="#e0edf3", fontsize=10)
    rank = "当前段位未获取"
    if profile.get("label"):
        points = f"  {profile['score']:,} PT" if type(profile.get("score")) is int else "  PT 未获取"
        rank = f"{profile['label']}{points}"
        if profile.get("current"):
            rank += f"  /  {beijing(profile.get('observed_at'), '%m-%d')} 查询"
        else:
            rank += "  /  历史档案"
    fig.text(.958, .896, rank, color="#e0edf3", ha="right", fontsize=10)
    for i, (label, value, color) in enumerate((
        ("平均 Rating", display(data["rating"]), BLUE), ("平均 AI 一致率", display(data["agreement"], ".1%"), TEAL),
        ("5% 恶手率", display(data["bad5_rate"], ".2%"), RED), ("10% 恶手率", display(data["bad10_rate"], ".2%"), RED),
        ("平均顺位", display(data["avg_rank"], ".2f"), PURPLE), ("有效决策", f"{data['decision_count']:,}" if data["decision_count"] else "暂缺", INK),
    )):
        x = .046 + i * .155
        fig.text(x, .836, value, weight="bold", color=color, fontsize=22)
        fig.text(x, .808, label, color=MUTED, fontsize=10)


def axes(fig, bounds):
    ax = fig.add_axes(bounds)
    ax.grid(axis="y", color=GRID, linewidth=.8, zorder=0)
    ax.tick_params(labelsize=8, colors=MUTED, length=0, pad=5)
    for side in ax.spines.values():
        side.set_visible(False)
    return ax


def game_ticks(ax, count):
    step = max(1, math.ceil(count / 10))
    ticks = sorted({1, count, *range(step, count - step // 2, step)}) if count else []
    ax.set(xlim=(.25, max(count, 1) + .75), xticks=ticks)


def draw_trend(fig, report):
    from matplotlib.lines import Line2D
    from matplotlib.ticker import PercentFormatter

    data, rows = report["overview"], report["games"]
    fig.text(.049, .720, "Rating 与 AI 一致率", weight="bold", color=INK, fontsize=15)
    ax = axes(fig, (.071, .515, .544, .166))
    acc = ax.twinx()
    acc.tick_params(labelsize=8, colors=TEAL, length=0, pad=5)
    for spine in acc.spines.values():
        spine.set_visible(False)
    acc.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    acc.set_ylim(0, 1.07)
    ax.tick_params(axis="y", colors=BLUE)
    x = list(range(1, len(rows) + 1))
    ratings = [row["rating"] if row["rating"] is not None else math.nan for row in rows]
    agreement = [row["accordance"] if row["accordance"] is not None else math.nan for row in rows]
    points = [(pos, y) for pos, y in zip(x, ratings) if not math.isnan(y)]
    game_ticks(ax, len(rows))
    if not points:
        ax.set_yticks([])
        acc.set_yticks([])
        ax.text(.5, .54, "本批对局尚无 AI 评分", transform=ax.transAxes, ha="center", color=MUTED, fontsize=12)
        return
    low, high = min(points, key=lambda p: p[1]), max(points, key=lambda p: p[1])
    ax.set_ylim(max(0, low[1] - max(5, (high[1] - low[1]) / 8)), min(109, max(12, high[1] + 6)))
    ax.plot(x, ratings, color=BLUE, linewidth=2.05, marker="o", markersize=3.1)
    ax.axhline(data["rating"], color=BLUE, linewidth=1.05, linestyle=(0, (3, 4)), alpha=.70)
    acc.plot(x, agreement, color=TEAL, linewidth=1.25, alpha=.67, marker="s", markersize=2.3)
    handles = [Line2D([], [], color=BLUE, label="Rating"),
               Line2D([], [], color=TEAL, label="AI 一致率"),
               Line2D([], [], color=BLUE, linestyle="--", label=f"平均 {data['rating']:.1f}")]
    if len(rows) >= 10:
        moving = [fmean(ratings[i - 4:i + 1]) if i >= 4 else math.nan for i in range(len(rows))]
        if any(not math.isnan(value) for value in moving):
            ax.plot(x, moving, color=PURPLE, linewidth=1.45, alpha=.9)
            handles.append(Line2D([], [], color=PURPLE, label="5 场均线"))
    ax.legend(handles=handles, loc="lower right", bbox_to_anchor=(1.01, 1.04), frameon=False, ncol=4,
              fontsize=8, borderaxespad=0, columnspacing=1.05, handlelength=1.9)
    marked = []
    for point, label, color, y in ((low, "低", RED, -15), (high, "高", BLUE, 9), (points[-1], "最新", INK, 9)):
        if point in marked:
            continue
        marked.append(point)
        ax.scatter(*point, color=color, s=19, zorder=5)
        right = point[0] > len(rows) * .88
        ax.annotate(f"{label} {point[1]:.1f}", point, xytext=(-5 if right else 5, y), textcoords="offset points",
                    ha="right" if right else "left", color=color, fontsize=8,
                    bbox={"facecolor": "white", "edgecolor": "none", "alpha": .84, "pad": 1.5})


def draw_technical(fig, report):
    data = report["overview"]
    hand = data["hand_counts"]
    fig.text(.694, .720, "关键技术统计", weight="bold", color=INK, fontsize=15)
    fig.text(.951, .720, f"{hand['hands']} 小局" if hand["hands"] else "手牌事件未获取", ha="right", fontsize=9, color=MUTED)
    for i, (key, label, _) in enumerate(TECH_METRICS):
        x, y = .695 + (i // 6) * .133, .688 - (i % 6) * .031
        spec = ",.0f" if key in ("avg_win", "avg_deal") else ".1f" if key == "avg_turn" else ".1%"
        fig.text(x, y, label, fontsize=9, color=MUTED)
        fig.text(x + .107, y, display(data[key], spec), ha="right", fontsize=10, weight="bold", color=INK)
    hint = (f"流听样本 {hand['tenpai_known']}/{hand['exhaustive']} 场荒牌流局"
            if hand["exhaustive"] else "流听率需可核验的荒牌流局事件")
    fig.text(.695, .489, hint, color=MUTED, fontsize=8)


def draw_settlement(fig, report):
    from matplotlib.ticker import MaxNLocator

    rows, data = report["games"], report["overview"]
    x = list(range(1, len(rows) + 1))
    pt = [(i, row["pt_delta"]) for i, row in zip(x, rows) if row["pt_delta"] is not None]
    fig.text(.049, .426, "段位分变化" if pt else "终局点数", weight="bold", color=INK, fontsize=15)
    ax = axes(fig, (.071, .149, .544, .217))
    ax.yaxis.set_major_locator(MaxNLocator(5))
    game_ticks(ax, len(rows))
    if not pt:
        values = [row["score"] if row["score"] is not None else math.nan for row in rows]
        if any(not math.isnan(v) for v in values):
            ax.plot(x, values, color=BLUE, marker="o", ms=3, lw=1.6)
            ax.axhline(data["average_final_score"], color=PURPLE, linestyle="--", linewidth=1)
            subtitle = f"平均终局点数 {data['average_final_score']:,.0f} 点"
        else:
            subtitle = "终局点数未获取"
            ax.set_yticks([])
            ax.text(.5, .52, subtitle, transform=ax.transAxes, ha="center", color=MUTED)
        fig.text(.049, .396, subtitle, fontsize=10, color=MUTED)
        fig.text(.049, .105, "暂无法获取逐场 PT 变化数据", fontsize=9, color=MUTED)
        return
    complete = len(pt) == len(rows)
    title = "总变化" if complete else "已知场次合计"
    fig.text(.049, .396, f"{title} {data['pt_total_known']:+,} PT    ·    覆盖 {len(pt)}/{len(rows)} 场",
             fontsize=10, color=MUTED)
    ax.axhline(0, color="#91a4b5", linewidth=.85)
    px, py = zip(*pt)
    ax.bar(px, py, color=[TEAL if v >= 0 else RED for v in py], width=.7, alpha=.8, zorder=2)
    zero = [i for i, v in pt if v == 0]
    if zero:
        ax.scatter(zero, [0] * len(zero), color=TEAL, marker="o", s=16, zorder=3)
    missing = sorted(set(x) - set(px))
    if missing:
        ax.scatter(missing, [0] * len(missing), color="#92a4b3", marker="x", s=14, linewidth=.8, zorder=3)
    cum = []
    total = 0
    for row in rows:
        value = row["pt_delta"]
        if value is None:
            cum.append(math.nan)
        else:
            total += value
            cum.append(total)
    right = ax.twinx()
    right.plot(x, cum, color=PURPLE, lw=1.9, marker="o", ms=2.7)
    right.yaxis.set_major_locator(MaxNLocator(5))
    right.tick_params(labelsize=8, colors=PURPLE, length=0, pad=5)
    for spine in right.spines.values():
        spine.set_visible(False)
    note = "柱为每场变化，紫线为累计 PT" if complete else "× 为暂缺场次，紫线为已知场次累计，缺口处断开"
    if zero:
        note += "  /  圆点为 0 PT"
    fig.text(.049, .105, note, fontsize=9, color=MUTED)


def draw_comparison(fig, report):
    from matplotlib.ticker import PercentFormatter

    data = report["overview"]
    fig.text(.694, .426, "顺位与前后半程", weight="bold", color=INK, fontsize=15)
    ax = axes(fig, (.708, .283, .225, .106))
    names = [f"{i}位" for i in range(1, report["seats"] + 1)]
    overall = report["overall_rank_distribution"]
    shares = data["rank_distribution"]
    ax.set_ylim(0, min(1.2, max(.32, max((value or 0) for value in (shares + (overall or []))) * 1.32)))
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.set_xticks(range(len(names)), names)
    if any(value is not None for value in shares):
        shift = .16 if overall else 0
        width = .29 if overall else .52
        ax.bar([i - shift for i in range(len(names))], shares, width=width, color="#337da9", zorder=2)
        if overall:
            ax.bar([i + shift for i in range(len(names))], overall, width=width, color="#b8c9d7", zorder=2)
        for i, share in enumerate(shares):
            ax.text(i - shift, share, f"{share:.0%}", ha="center", va="bottom", fontsize=8, color=INK)
    else:
        ax.text(.5, .5, "顺位数据未获取", transform=ax.transAxes, ha="center", color=MUTED, fontsize=9)
    suffix = f"  ·  总体 {report['overall_count']} 场（灰）" if overall and report['overall_count'] else "  ·  总体未获取"
    avoid = "避四率" if report["seats"] == 4 else "避末率"
    fig.text(.694, .255, f"连对率 {display(data['top2'], '.1%')}  /  {avoid} {display(data['avoid_last'], '.1%')}{suffix}",
             fontsize=8, color=MUTED)
    columns = (.695, .822, .915)
    if not report["comparison"]:
        fig.text(columns[0], .191, "前后半程比较需至少两场", fontsize=9, color=MUTED)
        return
    for x, (label, _) in zip(columns[1:], report["comparison"]):
        fig.text(x, .220, label, color=MUTED, fontsize=9, ha="center")
    for i, (key, label, spec) in enumerate((("rating", "Rating", ".1f"), ("agreement", "AI 一致率", ".1%"),
                                             ("avg_rank", "平均顺位", ".2f"), ("deal_rate", "放铳率", ".1%"))):
        y = .193 - i * .026
        fig.text(columns[0], y, label, color=MUTED, fontsize=9)
        for x, (_, values) in zip(columns[1:], report["comparison"]):
            fig.text(x, y, display(values[key], spec), color=INK, fontsize=10, weight="bold", ha="center")
