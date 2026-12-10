"""Write the same report snapshot to PNG, CSV, XLSX and JSON."""

import csv
from datetime import datetime

from rating_chart import render_dashboard
from rating_report import build_report, beijing, CHINA, display
from rating_sources import write_json
from rating_stats import TECH_METRICS

GAME_FIELDS = (
    ("when", "开局时间（北京时间）", "yyyy-mm-dd hh:mm", 24), ("room", "房间", "@", 13),
    ("uuid", "牌谱编号", "@", 44), ("seat", "座位索引 0–3", "0", 17),
    ("rank", "顺位", "0", 8), ("score", "终局点数", "#,##0", 13),
    ("pt_delta", "PT 变化", "+0;-0;0", 12), ("pt_source", "PT 来源", "@", 27),
    ("rating", "Rating", "0.0", 12), ("rating_status", "评分状态", "@", 26),
    ("accordance", "AI 一致率", "0.00%", 13),
    ("reviewed", "有效决策", "#,##0", 13), ("bad5", "5% 恶手数", "0", 13),
    ("bad10", "10% 恶手数", "0", 13), ("bad5_rate", "5% 恶手率", "0.00%", 13),
    ("bad10_rate", "10% 恶手率", "0.00%", 13), ("win_rate", "和牌率", "0.00%", 13),
    ("deal_rate", "放铳率", "0.00%", 13), ("riichi_rate", "立直率", "0.00%", 13),
    ("call_rate", "副露率", "0.00%", 13), ("hand_status", "手牌统计状态", "@", 39),
    ("record_url", "牌谱链接", "@", 66),
)
HAND_FIELDS = (
    ("hands", "小局数"), ("wins", "和牌小局"), ("deal_ins", "放铳小局"), ("tsumo", "自摸"),
    ("dama", "默听和牌"), ("draws", "流局"), ("exhaustive", "荒牌流局"), ("tenpai", "荒牌流听"),
    ("tenpai_known", "可判定流听"), ("calls", "副露"), ("riichi", "成立立直"),
    ("win_turns", "和了巡数合计"), ("win_points", "和牌本体点合计"), ("win_points_n", "计点和牌数"),
    ("deal_points", "铳点合计"), ("deal_points_n", "计点放铳数"),
)


def detail_rows(data, typed_dates=False):
    for game in data["games"]:
        values = [game[key] for key, *_ in GAME_FIELDS]
        if typed_dates and game["start_time"] is not None:
            values[0] = datetime.fromtimestamp(game["start_time"], CHINA).replace(tzinfo=None)
        yield values + [(game["hand_stats"] or {}).get(key) for key, _ in HAND_FIELDS]


def csv_value(value):
    if isinstance(value, str) and (
        value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))
    ):
        return "'" + value
    return value


def export_comprehensive(folder, state, games, *, svg=False):
    report = build_report(folder, state, games)
    kind = "综合" if report["overview"]["scored"] else "战绩"
    base = folder / f"{kind}_{report['uid']}"
    image = base.with_suffix(".png")
    for path in (image, base.with_suffix(".svg")) if svg else (image,):
        temp = path.with_name(f".{path.stem}.tmp{path.suffix}")
        try:
            render_dashboard(report, temp)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
    write_json(base.with_suffix(".json"), report)
    columns = [(label, code, width) for _, label, code, width in GAME_FIELDS]
    columns += [(label, "#,##0", 17) for _, label in HAND_FIELDS]
    csv_path = base.with_suffix(".csv")
    temp = csv_path.with_suffix(".csv.tmp")
    with temp.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow([col[0] for col in columns])
        writer.writerows([csv_value(value) for value in row] for row in detail_rows(report))
    temp.replace(csv_path)
    write_workbook(base.with_suffix(".xlsx"), report, columns)
    base.with_name(f"{base.name}_说明.md").write_text(explain(report), encoding="utf-8")
    return image


def write_workbook(path, data, columns):
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.workbook.properties import CalcProperties

    wb = Workbook()
    wb.calculation = CalcProperties(calcMode="autoNoTable", iterate=True, iterateCount=100, iterateDelta=.001)
    wb._named_styles[0].font = Font(name="Microsoft YaHei", size=10, color="183048")
    font = Font(name="Microsoft YaHei", size=10, color="183048")
    summary = wb.active
    summary.title = "摘要"
    detail = wb.create_sheet("逐场")

    def set_row(sheet, index, values, formats=None, header=False):
        sheet.row_dimensions[index].height = 14
        for col, value in enumerate(values, 2):
            if isinstance(value, str):
                value = ILLEGAL_CHARACTERS_RE.sub("", value)
            cell = sheet.cell(index, col, value)
            if isinstance(value, str):
                cell.data_type = "s"
            cell.font = Font(name="Microsoft YaHei", size=10, color="183048", bold=True) if header else font
            cell.alignment = Alignment(vertical="center", horizontal="center" if header else
                                       "right" if isinstance(value, (int, float, datetime)) else "left")
            if formats:
                cell.number_format = formats[col - 2]
            if header:
                cell.fill = PatternFill("solid", fgColor="E6EEF5")

    def layout(sheet, title, widths):
        sheet.sheet_view.showGridLines = False
        sheet.column_dimensions["A"].width = 2
        sheet["A2"] = "x"
        sheet["A2"].font = Font(name="Microsoft YaHei", size=10, color="A7B9C6")
        sheet["B2"] = title
        sheet["B2"].font = Font(name="Microsoft YaHei", size=14, color="183048", bold=True)
        sheet["B3"] = sheet.title
        sheet["B3"].font = font
        sheet.row_dimensions[2].height = 22
        for col, width in enumerate(widths, 2):
            sheet.column_dimensions[get_column_letter(col)].width = width
            c = sheet.cell(2, col)
            c.border = Border(bottom=Side(style="thin", color="CAD6DF"))
            c.alignment = Alignment(vertical="center")
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_margins.left = sheet.page_margins.right = sheet.page_margins.top = sheet.page_margins.bottom = .25

    layout(summary, "雀魂近期表现", (24, 20, 18, 18, 18, 74))
    for i, row in enumerate((("玩家", data["nickname"], "UID", str(data["uid"])),
                             ("模型", data["model"]), ("房间", "、".join(data["rooms"])),
                             ("统计日期", beijing(data["first_time"], "%Y-%m-%d"), "至", beijing(data["last_time"], "%Y-%m-%d")),
                             ("档案段位", data["profile"].get("label", "未获取"), "档案 PT", data["profile"].get("score"),
                              data["profile"].get("source"), beijing(data["profile"].get("observed_at")))), 5):
        set_row(summary, i, row)
    summary.column_dimensions["C"].width = 38
    o = data["overview"]
    compare = data["comparison"]
    headings = [item[0] for item in compare] if compare else ["", ""]
    set_row(summary, 11, ("指标", "本批", *headings, "", "定义或覆盖"), header=True)
    measures = [("matches", "对局数", "#,##0", data["source"]), ("scored", "已评分场数", "#,##0", data["model"]),
                ("rating", "平均 Rating", "0.00", "按对局平均"), ("agreement", "平均 AI 一致率", "0.00%", "按对局平均"),
                ("decision_count", "有效决策", "#,##0", "来自各场检讨决策计数"),
                ("bad5_rate", "5% 恶手率", "0.00%", f"分母为 {o['bad_move_decisions']:,} 次可核验的恶手决策"),
                ("bad10_rate", "10% 恶手率", "0.00%", "分母与 5% 恶手率相同"),
                ("avg_rank", "平均顺位", "0.00", "按可用顺位对局平均"),
                ("top2", "连对率", "0.00%", "一、二位 / 有顺位的对局"),
                ("avoid_last", "避末率", "0.00%", "末位以外 / 有顺位的对局"),
                ("pt_count", "已核验 PT 场数", "#,##0", "缺失场次在逐场页保留空值"),
                ("pt_total_known", "已知 PT 合计", "+#,##0;-#,##0;0", "仅计算有真实结算数据的场次")]
    measures.extend((key, label, "0.0" if key == "avg_turn" else "#,##0" if key.startswith("avg_") else "0.00%", desc)
                    for key, label, desc in TECH_METRICS)
    for i, (key, label, code, description) in enumerate(measures, 12):
        note = description if key != "tenpai_rate" else f"{o['hand_counts']['tenpai_known']}/{o['hand_counts']['exhaustive']} 场荒牌流局可判定"
        parts = [values[key] for _, values in compare]
        set_row(summary, i, (label, o[key], *(parts + [None] * (2 - len(parts))), None, note),
                ("@", code, code, code, "@", "@"))
    rank_line = 13 + len(measures)
    set_row(summary, rank_line, ("顺位", "本批", "总体"), header=True)
    for k, value in enumerate(o["rank_distribution"], 1):
        overall = data["overall_rank_distribution"]
        set_row(summary, rank_line + k, (f"{k}位", value, overall[k - 1] if overall else "未获取"),
                ("@", "0.00%", "0.00%"))

    layout(detail, "逐场评分与统计分子分母", [col[2] for col in columns])
    set_row(detail, 5, tuple(col[0] for col in columns), header=True)
    for i, row in enumerate(detail_rows(data, typed_dates=True), 6):
        set_row(detail, i, row, [col[1] for col in columns])
    detail.freeze_panes = "D6"
    detail.auto_filter.ref = f"B5:{get_column_letter(len(columns) + 1)}{detail.max_row}"
    detail.print_title_rows = "1:5"
    temp = path.with_suffix(".xlsx.tmp")
    try:
        wb.save(temp)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def explain(report):
    o, profile = report["overview"], report["profile"]
    pt = f"已核验 {o['pt_count']}/{o['matches']} 场。"
    pt += (f"已知场次合计 {o['pt_total_known']:+,} PT。" if o["pt_count"] else "图中显示终局点数。")
    pt_sources = "、".join(sorted({row["pt_source"] for row in report["games"] if row["pt_source"]}))
    if pt_sources:
        pt += f"来源为 {pt_sources}。"
    if 0 < o["pt_count"] < o["matches"]:
        pt += "缺失场次保留空值，累计曲线在缺口处断开。该合计仅代表已知场次。"
    if o["pt_count"] < o["matches"] and report.get("pt_status"):
        pt += f"最近一次补取状态为「{report['pt_status']}」"
    profile_text = "未获取" if not profile.get("label") else (
        f"{profile['label']}，{profile.get('score', '未获取')} PT。来源为{profile['source']}，"
        f"查询时间为 {beijing(profile.get('observed_at'))}（北京时间）。")
    lines = ["# 综合报告说明", "", f"{report['nickname']}，UID {report['uid']}，{'、'.join(report['rooms'])}，"
             f"{o['matches']} 场。模型为 {report['model']}。", "", "## 数据覆盖", "",
             f"- 清单来源为{report['source']}。逐场明细的空白字段表示缺失。",
             f"- Rating 覆盖 {o['scored']}/{o['matches']} 场，AI 一致率覆盖 {o['agreement_count']}/{o['matches']} 场。",
             f"- 有效决策覆盖 {o['decision_matches']}/{o['matches']} 场，共 {o['decision_count']:,} 次。"
             f"5% 和 10% 恶手率覆盖 {o['bad_move_matches']}/{o['matches']} 场，按 {o['bad_move_decisions']:,} 次决策加权。",
             f"- 和牌率、放铳率、立直率、副露率覆盖 {o['hands_matches']}/{o['matches']} 场，共 {o['hand_counts']['hands']} 小局。"
             f"顺位覆盖 {o['rank_count']}/{o['matches']} 场。",
             f"- 段位档案。{profile_text}", f"- 逐场 PT。{pt}",
             (f"- 总体顺位来自牌谱屋的所选房间总体档案，共 {report['overall_count']} 场。"
              if report["overall_rank_distribution"] else "- 总体顺位分布未获取。现有牌谱清单只覆盖近期样本，对照区使用本批前后半程。"),
             "", "## 技术统计口径", ""]
    for key, label, method in TECH_METRICS:
        spec = ",.0f" if key in ("avg_win", "avg_deal") else ".1f" if key == "avg_turn" else ".2%"
        lines.append(f"- {label} {display(o[key], spec)}。{method}。")
    checked = [row for row in report["games"] if row.get("pt_evidence")]
    if checked:
        lines.extend(("", "## PT 结算核验", ""))
        lines.extend(f"- {row['when']}，`{row['uuid']}`。{row['pt_evidence']}" for row in checked)
    return "\n".join(lines) + "\n"
