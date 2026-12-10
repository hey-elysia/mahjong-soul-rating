"""Chinese Windows launcher for the Rating workflow."""

import argparse
import asyncio
import os
import queue
import shutil
import sys
import threading
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

report_packages = os.environ.get("MAJSOUL_RATING_REPORT_PACKAGES")
if report_packages:
    sys.path.insert(0, report_packages)
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mahjong_rating import MODE_FULL, MODES
from rating_catalog import NoMatchingGames
from rating_local import LOCAL_LABEL, LOCAL_MODEL, LOCAL_OUTPUTS, ReplayFetchError, last_local_task
from rating_review import ServicePause
from rating_sources import read_json, write_json
from rating_workflow import CheckpointError, OUTPUTS, SOUTH_ROOMS, import_report, load_checkpoint, player_page, read_checkpoint, run


BACKENDS = ("本地 Mortal", "网页 Mortal 4.1b", "导入 Mortal JSON")
ROOMS = {"gold": "金", "jade": "玉", "throne": "王座"}


class Launcher:
    def __init__(self, root, official=None):
        self.root = root
        self.official = official
        self.official_status = official.official_status if official else None
        self.player = tk.StringVar(value=str(official.expect_uid or "") if official else "")
        self.count = tk.StringVar(value=str(official.games if official else 50))
        self.status = tk.StringVar(value="就绪")
        self.file_label = tk.StringVar(value="使用已保存的牌谱清单")
        self.backend = tk.StringVar(value=BACKENDS[0])
        self.events = queue.SimpleQueue()
        self.stop = threading.Event()
        self.source = None
        self.credentials = None
        self.majsoul_login = None
        self.replay_transport = None
        self.folder = None
        self.busy = False
        self.closing = False
        self.rooms = list(ROOMS.values()) if official else list(MODES)

        root.title("雀魂 Rating 分析")
        root.geometry("740x560")
        root.minsize(720, 520)
        root.protocol("WM_DELETE_WINDOW", self.close)
        frame = ttk.Frame(root, padding=18)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(8, weight=1)
        ttk.Label(frame, text="雀魂 Rating 分析", font=("Microsoft YaHei UI", 16, "bold")).grid(
            row=0, columnspan=2, sticky="w", pady=(0, 12))
        ttk.Label(frame, text="玩家昵称 / 牌谱屋 UID").grid(row=1, column=0, sticky="w")
        ttk.Entry(frame, textvariable=self.player, state="readonly" if official else "normal").grid(
            row=1, column=1, sticky="ew")

        ttk.Label(frame, text="房间").grid(row=2, column=0, sticky="nw", pady=8)
        room_box = ttk.Frame(frame)
        room_box.grid(row=2, column=1, sticky="ew", pady=8)
        self.room_list = tk.Listbox(room_box, selectmode="extended", exportselection=False, height=4,
                                    font=("Microsoft YaHei UI", 9))
        room_scroll = ttk.Scrollbar(room_box, command=self.room_list.yview)
        self.room_list.configure(yscrollcommand=room_scroll.set)
        self.room_list.pack(side="left", fill="x", expand=True)
        room_scroll.pack(side="right", fill="y")
        east_rooms = {15: 16, 11: 12, 8: 9, 25: 26, 23: 24, 21: 22}
        for name in self.rooms:
            mode = MODES[name]
            prefix = "三人" if mode >= 21 else "四人"
            direction = "东场" if name.endswith("东") else "南场"
            label = MODE_FULL[east_rooms.get(mode, mode)]
            self.room_list.insert("end", f"{prefix} · {label.removeprefix('三')} · {direction}")
        self.room_list.selection_set(self.rooms.index(ROOMS[official.room] if official else "玉"))
        if official:
            self.room_list.configure(state="disabled")

        ttk.Label(frame, text="最近局数").grid(row=3, column=0, sticky="w")
        options = ttk.Frame(frame)
        options.grid(row=3, column=1, sticky="ew")
        ttk.Spinbox(options, values=(20, 50, 100), width=6, textvariable=self.count,
                    state="disabled" if official else "normal").pack(side="left")
        ttk.Label(options, text="四人南场支持 Mortal 评分").pack(side="left", padx=12)
        self.import_replay_button = ttk.Button(options, text="导入完整牌谱", command=self.add_replays)
        self.history_button = ttk.Button(options, text="选择历史任务", command=self.open_history)
        if not official:
            self.import_replay_button.pack(side="right")
            self.history_button.pack(side="right", padx=(0, 6))

        ttk.Label(frame, text="分析后端").grid(row=4, column=0, sticky="w", pady=(8, 0))
        backend_row = ttk.Frame(frame)
        backend_row.grid(row=4, column=1, sticky="ew", pady=(8, 0))
        if not official:
            backend_box = ttk.Combobox(backend_row, values=BACKENDS, textvariable=self.backend,
                                       width=19, state="readonly")
            backend_box.pack(side="left")
            backend_box.bind("<<ComboboxSelected>>", self.backend_changed)
        self.model_label = ttk.Label(backend_row, text=LOCAL_LABEL)
        self.model_label.pack(side="left", padx=12)

        sources = ttk.Frame(frame)
        sources.grid(row=5, columnspan=2, sticky="ew", pady=(12, 2))
        if not official:
            ttk.Label(sources, textvariable=self.file_label, width=23).pack(side="left")
            ttk.Button(sources, text="导入牌谱 TXT", command=self.pick_file).pack(side="left", padx=2)
            ttk.Button(sources, text="使用默认来源", command=self.clear_file).pack(side="left", padx=2)
            ttk.Button(sources, text="API Key", command=self.api_key).pack(side="left", padx=2)
            ttk.Button(sources, text="雀魂取谱登录", command=self.majsoul_sign_in).pack(side="left", padx=2)
            ttk.Button(sources, text="打开牌谱屋", command=self.open_player).pack(side="left", padx=2)

        actions = ttk.Frame(frame)
        actions.grid(row=6, columnspan=2, sticky="ew", pady=7)
        self.buttons = {}
        for label, command in (("开始", self.start), ("暂停", self.pause), ("继续历史任务", self.resume),
                               ("重绘缓存", self.redraw), ("刷新战绩", self.refresh),
                               ("打开报告", self.open_report), ("导出文件", self.export_files)):
            if official and label not in ("暂停", "打开报告", "导出文件"):
                continue
            button = ttk.Button(actions, text=label, command=command)
            button.pack(side="left", padx=(0, 6))
            self.buttons[label] = button
        self.buttons["暂停"].state(["disabled"])
        self.buttons["导入完整牌谱"] = self.import_replay_button
        self.buttons["选择历史任务"] = self.history_button

        progress_row = ttk.Frame(frame)
        progress_row.grid(row=7, columnspan=2, sticky="ew", pady=(0, 8))
        ttk.Label(progress_row, textvariable=self.status, width=25).pack(side="left")
        self.bar = ttk.Progressbar(progress_row)
        self.phases = tk.StringVar()
        ttk.Label(progress_row, textvariable=self.phases).pack(side="right", padx=(8, 0))
        self.bar.pack(side="left", fill="x", expand=True)
        log_box = ttk.Frame(frame)
        log_box.grid(row=8, columnspan=2, sticky="nsew")
        self.log = tk.Text(log_box, wrap="word", height=9, state="disabled", font=("Microsoft YaHei UI", 9))
        scroll = ttk.Scrollbar(log_box, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        self.log.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        last = None if official else last_local_task()
        if last:
            self.restore_checkpoint(*last)
        if official:
            if official.resume_folder:
                state, games = load_checkpoint(official.resume_folder, LOCAL_MODEL)
                self.restore_checkpoint(official.resume_folder, state, games)
            no_login = official.replay_path or official.authorized_bridge
            root.after(200, self.start_official if no_login else self.majsoul_sign_in)
        root.after(120, self.poll)

    def selected_rooms(self):
        return [self.rooms[i] for i in self.room_list.curselection()]

    def pick_file(self):
        path = filedialog.askopenfilename(filetypes=[("牌谱链接文本", "*.txt"), ("所有文件", "*.*")])
        if path:
            self.source = path
            self.file_label.set(Path(path).name[:26])

    def clear_file(self):
        self.source = None
        self.backend_changed()

    def backend_changed(self, _event=None):
        local = self.backend.get() == BACKENDS[0]
        self.model_label.configure(text=LOCAL_LABEL if local else "Mortal 4.1b")
        if self.source is None:
            self.file_label.set("使用已保存的牌谱清单" if local else "牌谱屋在线查询")

    def open_player(self):
        modes = [MODES[m] for m in self.selected_rooms()] or [12]
        webbrowser.open(player_page(self.player.get().strip(), modes))

    def api_key(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("牌谱屋授权 API Key")
        dialog.transient(self.root)
        dialog.grab_set()
        inputs = [tk.StringVar(value=value) for value in ("Authorization", "Bearer", "")]
        ttk.Label(dialog, text="按维护者邮件填写。密钥仅保留在当前界面的内存中。").grid(
            row=0, columnspan=2, sticky="w", padx=12, pady=10)
        for row, (label, value) in enumerate(zip(("请求头", "值前缀", "API Key"), inputs), 1):
            ttk.Label(dialog, text=label).grid(row=row, column=0, padx=12, pady=4, sticky="w")
            ttk.Entry(dialog, textvariable=value, show="*" if row == 3 else "", width=36).grid(
                row=row, column=1, padx=12, pady=4, sticky="ew")

        def save():
            values = tuple(field.get().strip() for field in inputs)
            self.credentials = values if values[2] else None
            self.append("已设置本次会话的 API Key。" if self.credentials else "已清空本次会话的 API Key。")
            dialog.destroy()

        ttk.Button(dialog, text="应用", command=save).grid(row=4, column=1, sticky="e", padx=12, pady=8)
        ttk.Button(dialog, text="申请说明", command=lambda: webbrowser.open(
            "https://github.com/SAPikachu/amae-koromo/issues/129")).grid(row=4, column=0, padx=12)

    def majsoul_sign_in(self):
        if self.busy:
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("雀魂国服 · 本机取谱登录")
        dialog.transient(self.root)
        dialog.grab_set()
        username, password = tk.StringVar(), tk.StringVar()
        prompt = ("请由账号本人输入绑定的雀魂邮箱和游戏密码。程序会先核对国服账号，再读取本人牌谱。"
                  if self.official_status else "这是第三方取谱入口，仅接受有权用于取谱的国服直登账号。请勿输入 Steam 密码。")
        ttk.Label(dialog, wraplength=355, text=prompt + "凭据仅保留在本次程序内存。登录可能使同账号的游戏客户端下线。"
                  ).grid(row=0, columnspan=2, sticky="w", padx=12, pady=10)
        for row, (label, field) in enumerate((("国服账号", username), ("密码", password)), 1):
            ttk.Label(dialog, text=label).grid(row=row, column=0, sticky="w", padx=12, pady=4)
            entry = ttk.Entry(dialog, textvariable=field, show="*" if row == 2 else "", width=30)
            entry.grid(row=row, column=1, sticky="ew", padx=12, pady=4)
            if row == 1:
                entry.focus_set()

        def save():
            if not username.get().strip() or not password.get():
                messagebox.showerror("检查输入", "请填写国服账号和密码。", parent=dialog)
                return
            self.majsoul_login = username.get().strip(), password.get()
            self.replay_transport = "native"
            username.set("")
            password.set("")
            dialog.destroy()
            if self.official_status:
                self.start_official()
            else:
                self.append("已设置本机取谱登录。开始或继续时将使用该账号请求完整牌谱。")

        def clear():
            self.majsoul_login = None
            self.replay_transport = "bridge"
            self.append("已清除雀魂取谱登录，后续使用牌谱工房。批量取谱需要站方授权。")
            dialog.destroy()

        if self.official_status:
            ttk.Button(dialog, text="取消", command=self.close).grid(row=3, column=0, padx=12, pady=10)
            dialog.protocol("WM_DELETE_WINDOW", self.close)
        else:
            ttk.Button(dialog, text="使用牌谱工房", command=clear).grid(row=3, column=0, padx=12, pady=10)
        ttk.Button(dialog, text="登录并开始" if self.official_status else "应用", command=save).grid(
            row=3, column=1, sticky="e", padx=12, pady=10)
        dialog.bind("<Return>", lambda _event: save())

    def start_official(self):
        options = self.official
        status = self.official_status
        write_json(status, {"stage": "读取检查点" if options.replay_path or options.authorized_bridge else "登录雀魂"})
        self.launch(argparse.Namespace(mode=[ROOMS[options.room]], games=options.games, out=options.resume_folder,
                                       no_show=True, resume=bool(options.resume_folder), replay_imports=options.replay_path,
                                       history_only=False, backend="local", official_status=status,
                                       authorized_bridge=options.authorized_bridge, expected_uid=options.expect_uid))
        self.majsoul_login = None

    def start(self, *, report_only=False, refresh=False):
        if self.backend.get() == BACKENDS[2]:
            self.add_report()
            return
        ident = self.player.get().strip()
        rooms = self.selected_rooms()
        try:
            count = int(self.count.get())
        except ValueError:
            count = 0
        if not ident or not rooms or count < 1:
            messagebox.showerror("检查输入", "请填写玩家和正整数局数，并选择至少一个房间。")
            return
        uid = ident if ident.isascii() and ident.isdecimal() else None
        if self.source and not uid:
            messagebox.showerror("检查输入", "导入链接时请填写牌谱屋数字 UID。")
            return
        local = self.backend.get() == BACKENDS[0]
        modes = [MODES[mode] for mode in rooms]
        if min(modes) < 21 <= max(modes):
            messagebox.showerror("检查输入", "请分别选择四麻和三麻房间。")
            return
        folder = None
        if not local:
            now = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            folder = OUTPUTS / f"{now}-{uid or '昵称查询'}"
        args = argparse.Namespace(id=uid, name=None if uid else ident, mode=rooms, games=count,
                                  out=folder, no_show=True, fresh=False, resume=False,
                                  import_file=self.source, concurrency=1, backend="local" if local else "web",
                                  history_only=all(mode not in SOUTH_ROOMS for mode in modes),
                                  report_only=report_only, refresh_history=refresh and not self.majsoul_login,
                                  refresh_metadata=refresh)
        self.launch(args)

    def redraw(self):
        if self.backend.get() == BACKENDS[0]:
            self.start(report_only=True)
        else:
            folder = self.pick_checkpoint("选择要重绘的历史任务")
            if folder:
                self.launch(argparse.Namespace(out=folder, resume=True, report_only=True,
                                               history_only=False, no_show=True))

    def refresh(self):
        self.start(refresh=True)

    def pick_checkpoint(self, title):
        filename = filedialog.askopenfilename(title=title, initialdir=OUTPUTS,
                                              filetypes=[("任务检查点", "results.json")])
        return Path(filename).parent if filename else None

    def restore_checkpoint(self, folder, state, games):
        self.folder = folder
        self.player.set(str(state["uid"]))
        self.count.set(str(state["wanted"]))
        self.source = None
        local = state["model"] == LOCAL_MODEL
        self.backend.set(BACKENDS[0] if local else BACKENDS[1])
        self.backend_changed()
        self.room_list.configure(state="normal")
        self.room_list.selection_clear(0, "end")
        for i, room in enumerate(self.rooms):
            if MODES[room] in state["modes"]:
                self.room_list.selection_set(i)
        if self.official:
            self.room_list.configure(state="disabled")
        scored = sum(game.rating is not None for game in games)
        self.bar.configure(value=scored, maximum=len(games))
        if local:
            eligible = [game for game in games if game.mode_id in SOUTH_ROOMS]
            raw = LOCAL_OUTPUTS / "牌谱" / str(state["uid"])
            downloaded = sum((raw / f"{game.uuid}.json").is_file() for game in eligible)
            self.show_phases(len(games), state["wanted"], downloaded, len(eligible), scored)
        else:
            self.phases.set("")
        self.status.set("已恢复历史任务")
        self.append(f"已载入 {state['nickname']}（{state['uid']}）的历史任务，已评分 {scored}/{len(games)} 场。")

    def open_history(self):
        folder = self.pick_checkpoint("选择任务目录中的 results.json")
        if not folder:
            return None
        try:
            model = read_checkpoint(folder)["model"]
            if model not in {LOCAL_MODEL, "4.1b"}:
                raise CheckpointError(f"当前工具无法打开模型 {model} 的历史任务。")
            state, games = load_checkpoint(folder, model)
        except (ValueError, OSError) as exc:
            messagebox.showerror("读取历史任务", str(exc))
            return None
        self.restore_checkpoint(folder, state, games)
        return folder

    def resume(self):
        folder = self.folder
        try:
            state = read_checkpoint(folder) if folder else None
        except CheckpointError as exc:
            self.append(str(exc))
            state = None
        if (not state or self.player.get().strip() not in (str(state["uid"]), state["nickname"])
                or self.count.get().strip() != str(state["wanted"])
                or {MODES[room] for room in self.selected_rooms()} != set(state["modes"])
                or self.backend.get() != (BACKENDS[0] if state["model"] == LOCAL_MODEL else BACKENDS[1])):
            folder = self.open_history()
        if folder:
            self.launch(argparse.Namespace(out=folder, resume=True, history_only=False,
                                           no_show=True, concurrency=1))

    def add_replays(self):
        folder = self.folder
        try:
            current_model = read_json(folder / "results.json").get("model") if folder else None
        except (ValueError, OSError):
            current_model = None
        if current_model != LOCAL_MODEL:
            folder = self.pick_checkpoint("选择要补充完整牌谱的本地任务")
            if folder is None:
                return
            try:
                if read_json(folder / "results.json").get("model") != LOCAL_MODEL:
                    raise ValueError("请选择本地 Mortal 的任务检查点。")
            except (ValueError, OSError) as exc:
                messagebox.showerror("导入完整牌谱", str(exc))
                return
        paths = filedialog.askopenfilenames(title="选择合法导出的完整 Tenhou 6 JSON 牌谱",
                                           filetypes=[("Tenhou 6 JSON", "*.json")])
        if paths:
            self.launch(argparse.Namespace(out=folder, resume=True, history_only=False, no_show=True,
                                           replay_imports=paths))

    def launch(self, args):
        self.folder = Path(args.out) if args.out else None
        args.majsoul_login = self.majsoul_login
        args.replay_transport = self.replay_transport
        self.busy = True
        self.stop.clear()
        self.bar.configure(value=0)
        self.status.set("运行中")
        self.phases.set("")
        for label, button in self.buttons.items():
            button.state(["!disabled"] if label == "暂停" else ["disabled"])
        credentials = self.credentials

        def worker():
            official = getattr(args, "official_status", None)
            terminal = {}

            def log(line):
                if line.startswith("任务目录："):
                    self.events.put(("folder", Path(line.removeprefix("任务目录："))))
                elif official and line.startswith("登录已核对"):
                    self.events.put(("account", read_json(official)["uid"]))
                self.events.put(("log", line))

            try:
                code = asyncio.run(run(args, emit=log,
                                       progress=lambda n, total: self.events.put(("progress", (n, total))),
                                       paused=self.stop.is_set, credentials=credentials,
                                       phases=lambda *counts: self.events.put(("phases", counts))))
                statuses = {0: "已完成", 3: "完整牌谱下载受限", 4: "历史对局不足", 5: "批量取谱待授权",
                            6: "雀魂登录需处理"}
                status = "已暂停" if self.stop.is_set() else statuses.get(code, "评分未完成")
            except ReplayFetchError as exc:
                status = f"{exc.stage}受阻"
                self.events.put(("log", str(exc)))
                code = 3 if exc.retry_at or exc.code in (401, 403, 429, 540, 541, 1204) else 6
                terminal = {"stage": exc.stage, "code": exc.code, "message": str(exc), "retry_at": exc.retry_at}
            except (CheckpointError, NoMatchingGames, ServicePause) as exc:
                self.events.put(("log", str(exc)))
                stage = {CheckpointError: "历史任务读取失败", NoMatchingGames: "没有符合条件的对局",
                         ServicePause: "历史对局查询失败"}
                status = "已暂停" if self.stop.is_set() else stage[type(exc)]
                code = 4 if isinstance(exc, NoMatchingGames) else 2
                terminal = {"stage": status, "message": str(exc)}
            except Exception as exc:
                message = str(exc) if not official or isinstance(exc, ValueError) else type(exc).__name__
                self.events.put(("log", message))
                code = 2
                terminal = {"message": message}
                status = "已暂停" if self.stop.is_set() else "任务停止"
            finally:
                if official:
                    args.majsoul_login = None
            if official:
                write_json(official, read_json(official) | terminal | {"finished": True, "status": status,
                           "exit_code": 7 if self.stop.is_set() else code})
            self.events.put(("done", status))

        threading.Thread(target=worker, daemon=False).start()

    def pause(self):
        self.stop.set()
        self.status.set("正在保存进度")
        self.buttons["暂停"].state(["disabled"])

    def open_report(self):
        folder = self.folder
        photo = next(folder.glob(f"{self.report_prefix(folder)}_*.png"), None) if folder else None
        if photo is None and folder:
            photo = next(folder.glob("rating_*.png"), None)
        if photo:
            os.startfile(photo)
        else:
            OUTPUTS.mkdir(parents=True, exist_ok=True)
            os.startfile(OUTPUTS)

    def export_files(self):
        folder = self.folder
        prefix = self.report_prefix(folder) if folder else "综合"
        if folder is None or not list(folder.glob(f"{prefix}_*.png")):
            messagebox.showinfo("导出报告", "请先开始分析或重绘缓存。")
            return
        candidates = [path for path in folder.glob(f"{prefix}_*") if path.suffix in {".png", ".svg", ".csv", ".xlsx", ".json", ".md"}]
        destination = filedialog.askdirectory(title="保存综合报告、PNG、CSV、XLSX 和 JSON")
        if not destination or Path(destination).resolve() == folder.resolve():
            return
        target = Path(destination)
        if any((target / item.name).exists() for item in candidates):
            target = target / folder.name
            index = 2
            while target.exists():
                target = Path(destination) / f"{folder.name}-{index}"
                index += 1
            target.mkdir()
        for item in candidates:
            shutil.copy2(item, target / item.name)
        self.append(f"报告已导出到 {target}")

    def report_prefix(self, folder):
        if not list(folder.glob("战绩_*.png")):
            return "综合"
        state = read_json(folder / "results.json")
        return "综合" if any(game.get("rating") is not None for game in state["games"]) else "战绩"

    def add_report(self):
        folder = self.pick_checkpoint("选择要补入 Mortal 报告的任务")
        if not folder:
            return
        try:
            state = read_json(folder / "results.json")
            if state.get("model") != "4.1b":
                raise ValueError("请选择 Mortal 4.1b 任务。")
            games = [g for g in state["games"] if g["rating"] is None]
        except ValueError as exc:
            messagebox.showerror("读取任务", str(exc))
            return
        except (OSError, KeyError, TypeError):
            messagebox.showerror("读取任务", "选中的检查点无法读取。")
            return
        if not games:
            messagebox.showinfo("读取任务", "该任务中的对局已有评分。")
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("选择报告所对应的牌谱")
        dialog.transient(self.root)
        dialog.grab_set()
        choices = tk.Listbox(dialog, width=53, height=min(10, len(games)), exportselection=False)
        choices.pack(fill="x", padx=12, pady=12)
        for game in games:
            choices.insert("end", game["uuid"])
        choices.selection_set(0)

        def open_url():
            if choices.curselection():
                self.root.clipboard_clear()
                self.root.clipboard_append(games[choices.curselection()[0]]["record_url"])
                webbrowser.open("https://mjai.ekyu.moe/zh-cn.html")

        def add():
            if not choices.curselection():
                return
            filename = filedialog.askopenfilename(parent=dialog, filetypes=[("Mortal 报告 JSON", "*.json")])
            if not filename:
                return
            try:
                import_report(folder, games[choices.curselection()[0]]["uuid"], filename)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                messagebox.showerror("导入失败", str(exc), parent=dialog)
                return
            self.folder = folder
            self.append(f"已补入 Mortal 结果并刷新报告。{folder}")
            dialog.destroy()

        ttk.Button(dialog, text="复制链接并打开 Mortal", command=open_url).pack(side="left", padx=12, pady=(0, 12))
        ttk.Button(dialog, text="选择对应 JSON", command=add).pack(side="left", padx=12, pady=(0, 12))

    def append(self, line):
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def show_phases(self, history, wanted, raw, total, scored):
        self.phases.set(f"历史对局 {history}/{wanted}    完整牌谱 {raw}/{total}    本地 Mortal {scored}/{total}")

    def poll(self):
        while not self.events.empty():
            event, data = self.events.get()
            if event == "log":
                self.append(data)
            elif event == "folder":
                self.folder = data
            elif event == "progress":
                n, total = data
                self.bar.configure(value=n, maximum=max(total, 1))
                if not self.stop.is_set():
                    self.status.set(f"已评分 {n}/{total} 局")
            elif event == "phases":
                self.show_phases(*data)
            elif event == "account":
                self.player.set(str(data))
            elif event == "done":
                self.status.set(data)
                self.busy = False
                if self.closing:
                    self.root.destroy()
                    return
                for label, button in self.buttons.items():
                    button.state(["disabled"] if label == "暂停" else ["!disabled"])
        self.root.after(120, self.poll)

    def close(self):
        if self.busy:
            self.closing = True
            self.pause()
        else:
            if self.official_status and not self.official_status.exists():
                write_json(self.official_status, {"stage": "已取消登录", "finished": True, "exit_code": 7})
            self.root.destroy()


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    status = cli.add_mutually_exclusive_group()
    status.add_argument("--official-status", type=Path)
    status.add_argument("--official-gold-south", type=Path, help=argparse.SUPPRESS)
    cli.add_argument("--room", choices=ROOMS)
    cli.add_argument("--games", type=int, default=50)
    cli.add_argument("--expect-uid", type=int)
    cli.add_argument("--resume-folder", type=Path)
    cli.add_argument("--replay-path", type=Path, action="append", default=[])
    cli.add_argument("--authorized-bridge", action="store_true")
    options = cli.parse_args()
    options.official_status = options.official_status or options.official_gold_south
    if options.room is None:
        options.room = "gold" if options.official_gold_south else "jade"
    if options.games < 1 or (options.expect_uid is not None and options.expect_uid < 1):
        cli.error("局数和 UID 必须为正整数。")
    if (options.replay_path or options.authorized_bridge) and not options.resume_folder:
        cli.error("请指定已有任务的目录。")
    if options.replay_path and options.authorized_bridge:
        cli.error("请选择离线导入或批量授权取谱。")
    root = tk.Tk()
    try:
        Launcher(root, options if options.official_status else None)
    except (CheckpointError, ValueError, OSError) as exc:
        if not options.official_status:
            raise
        write_json(options.official_status, {"stage": "加载任务失败", "message": str(exc), "finished": True, "exit_code": 2})
        root.destroy()
        raise SystemExit(2) from None
    root.mainloop()
