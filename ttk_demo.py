#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ttk 主题化控件 综合示例
=====================================================
一个单文件程序，包含三个标签页：
  1. 任务管理  —— Treeview / Combobox / Spinbox / Scale / Checkbutton /
                  Entry 校验 / 排序 / 搜索过滤 / JSON 持久化
  2. 控件展示  —— Entry / OptionMenu / Menubutton / Radiobutton /
                  Progressbar / 树形 Treeview / state() 状态机制
  3. 主题与样式 —— 运行时切换主题、自定义样式、查看控件 layout / configure / map

运行：python ttk_demo.py        （Python 3.8+，仅依赖标准库）
"""
import json
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

DATA_FILE = Path(sys.argv[0]).resolve().with_name("tasks.json")
PRIORITIES = ["低", "中", "高"]
STATUSES = ["待办", "进行中", "已完成"]

# Treeview 列定义：(列ID, 表头文字, 宽度, 对齐)
COLUMNS = [
    ("id", "编号", 60, "center"),
    ("title", "标题", 260, "w"),
    ("prio", "优先级", 80, "center"),
    ("status", "状态", 90, "center"),
    ("hours", "工时(h)", 80, "center"),
    ("progress", "进度", 80, "center"),
    ("urgent", "紧急", 60, "center"),
]


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("ttk 主题化控件 综合示例")
        self.geometry("1000x680")
        self.minsize(900, 600)

        self.style = ttk.Style(self)
        self.family = tkfont.nametofont("TkDefaultFont").actual("family")

        # 数据
        self.tasks = []
        self.next_id = 1
        self.selected_id = None
        self.sort_col = "id"
        self.sort_rev = False

        # 全局变量（同一个变量可被多个控件共享）
        self.theme_var = tk.StringVar(value="clam")
        self.status_var = tk.StringVar(value="就绪")

        self.apply_theme("clam")
        self._build_menu()
        self._build_ui()
        self.load_tasks(silent=True)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    # ------------------------------------------------------------------
    # 主题与样式
    # ------------------------------------------------------------------
    def apply_theme(self, name):
        """切换主题。注意：自定义样式属于“某个主题”，切换后需要重新配置。"""
        self.style.theme_use(name)
        self.theme_var.set(name)
        self._setup_styles()
        if hasattr(self, "tree"):
            self.set_status(f"已切换主题：{name}")

    def _setup_styles(self):
        s = self.style
        f = self.family

        # 1) 修改内置样式（对所有同类控件生效）
        s.configure("Treeview", rowheight=26)
        s.configure("Treeview.Heading", font=(f, 10, "bold"))
        s.configure("TNotebook.Tab", padding=(14, 6))

        # 2) 自定义样式：命名规则  "<自定义名>.<内置样式名>"
        s.configure("Title.TLabel", font=(f, 15, "bold"))
        s.configure("Hint.TLabel", foreground="#777777")

        s.configure("Accent.TButton", foreground="white", background="#2f7de1",
                    font=(f, 10, "bold"), padding=(12, 5))
        s.map("Accent.TButton",
              background=[("disabled", "#a9c4ea"), ("pressed", "#1c5bb0"), ("active", "#4a90ee")],
              foreground=[("disabled", "#f0f0f0")])

        s.configure("Danger.TButton", foreground="white", background="#d9534f",
                    font=(f, 10, "bold"), padding=(12, 5))
        s.map("Danger.TButton",
              background=[("disabled", "#e8aaa8"), ("pressed", "#a93a36"), ("active", "#e06c68")],
              foreground=[("disabled", "#f0f0f0")])

        # 进度条样式需带方向前缀：<名>.Horizontal.TProgressbar
        s.configure("Green.Horizontal.TProgressbar", background="#4caf50")

        # 3) 修复部分 Tk 8.6.x 中 Treeview 的 tag 颜色失效问题
        def fixed_map(option):
            return [e for e in s.map("Treeview", query_opt=option)
                    if e[:2] != ("!disabled", "!selected")]
        s.map("Treeview", foreground=fixed_map("foreground"),
              background=fixed_map("background"))

    # ------------------------------------------------------------------
    # 界面骨架
    # ------------------------------------------------------------------
    def _build_menu(self):
        menubar = tk.Menu(self)
        file_menu = tk.Menu(menubar, tearoff=False)
        file_menu.add_command(label="导入任务…", command=self.import_tasks)
        file_menu.add_command(label="导出任务…", command=self.export_tasks)
        file_menu.add_separator()
        file_menu.add_command(label="保存", accelerator="Ctrl+S", command=self.save_tasks)
        file_menu.add_command(label="退出", command=self.on_close)
        menubar.add_cascade(label="文件", menu=file_menu)

        theme_menu = tk.Menu(menubar, tearoff=False)
        for name in self.style.theme_names():
            theme_menu.add_radiobutton(label=name, value=name, variable=self.theme_var,
                                       command=lambda n=name: self.apply_theme(n))
        menubar.add_cascade(label="主题", menu=theme_menu)

        help_menu = tk.Menu(menubar, tearoff=False)
        help_menu.add_command(label="关于", command=lambda: messagebox.showinfo(
            "关于", "ttk 主题化控件综合示例\n演示 ttk 控件、Style 与状态机制。"))
        menubar.add_cascade(label="帮助", menu=help_menu)
        self.config(menu=menubar)
        self.bind("<Control-s>", lambda e: self.save_tasks())

    def _build_ui(self):
        # 顶部标题
        header = ttk.Frame(self, padding=(14, 10, 14, 0))
        header.pack(fill="x")
        ttk.Label(header, text="ttk 主题化控件演示", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text="Notebook · Treeview · Combobox · Style …",
                  style="Hint.TLabel").pack(side="left", padx=12, pady=(6, 0))

        # 底部状态栏（先 pack 到底部，保证 Notebook 能占满剩余空间）
        bar = ttk.Frame(self)
        bar.pack(side="bottom", fill="x")
        ttk.Separator(bar, orient="horizontal").pack(fill="x")
        ttk.Label(bar, textvariable=self.status_var, padding=(10, 3)).pack(side="left")
        ttk.Sizegrip(bar).pack(side="right", anchor="se")

        # 主体 Notebook
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=10, pady=8)

        t1, t2, t3 = ttk.Frame(self.nb), ttk.Frame(self.nb), ttk.Frame(self.nb)
        self.nb.add(t1, text="任务管理")
        self.nb.add(t2, text="控件展示")
        self.nb.add(t3, text="主题与样式")
        self.nb.bind("<<NotebookTabChanged>>",
                     lambda e: self.set_status(f"当前标签页：{self.nb.tab(self.nb.select(), 'text')}"))

        self._build_task_tab(t1)
        self._build_showcase_tab(t2)
        self._build_style_tab(t3)

    def set_status(self, text):
        self.status_var.set(text)

    # ------------------------------------------------------------------
    # 标签页 1：任务管理
    # ------------------------------------------------------------------
    def _build_task_tab(self, tab):
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(2, weight=1)

        # ---- 表单 ----
        form = ttk.Labelframe(tab, text="任务信息", padding=10)
        form.grid(row=0, column=0, sticky="ew", padx=8, pady=(8, 4))
        for c in (1, 3, 5):
            form.columnconfigure(c, weight=1)

        self.title_var = tk.StringVar()
        self.prio_var = tk.StringVar(value=PRIORITIES[1])
        self.status_sel = tk.StringVar(value=STATUSES[0])
        self.hours_var = tk.StringVar(value="1.0")
        self.progress_var = tk.DoubleVar(value=0)
        self.urgent_var = tk.BooleanVar(value=False)

        # Entry + 输入校验（最多 30 个字符）
        vcmd = (self.register(lambda p: len(p) <= 30), "%P")
        ttk.Label(form, text="标题").grid(row=0, column=0, sticky="w", pady=4)
        self.title_entry = ttk.Entry(form, textvariable=self.title_var,
                                     validate="key", validatecommand=vcmd)
        self.title_entry.grid(row=0, column=1, sticky="ew", padx=(6, 14))

        ttk.Label(form, text="优先级").grid(row=0, column=2, sticky="w")
        ttk.Combobox(form, textvariable=self.prio_var, values=PRIORITIES,
                     state="readonly", width=8).grid(row=0, column=3, sticky="ew", padx=(6, 14))

        ttk.Label(form, text="状态").grid(row=0, column=4, sticky="w")
        ttk.Combobox(form, textvariable=self.status_sel, values=STATUSES,
                     state="readonly", width=8).grid(row=0, column=5, sticky="ew", padx=(6, 0))

        ttk.Label(form, text="预计工时").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Spinbox(form, from_=0.5, to=100, increment=0.5, width=8,
                    textvariable=self.hours_var).grid(row=1, column=1, sticky="w", padx=(6, 14))

        ttk.Label(form, text="进度").grid(row=1, column=2, sticky="w")
        prog_box = ttk.Frame(form)
        prog_box.grid(row=1, column=3, sticky="ew", padx=(6, 14))
        prog_box.columnconfigure(0, weight=1)
        ttk.Scale(prog_box, from_=0, to=100, variable=self.progress_var,
                  orient="horizontal").grid(row=0, column=0, sticky="ew")
        self.progress_lbl = ttk.Label(prog_box, text="0%", width=5, anchor="e")
        self.progress_lbl.grid(row=0, column=1)
        self.progress_var.trace_add(
            "write", lambda *a: self.progress_lbl.config(text=f"{self.progress_var.get():.0f}%"))

        ttk.Checkbutton(form, text="标记为紧急", variable=self.urgent_var).grid(
            row=1, column=4, columnspan=2, sticky="w")

        # 按钮行
        btns = ttk.Frame(form)
        btns.grid(row=2, column=0, columnspan=6, sticky="e", pady=(8, 0))
        ttk.Button(btns, text="添加任务", style="Accent.TButton",
                   command=self.add_task).pack(side="left", padx=4)
        self.btn_update = ttk.Button(btns, text="保存修改", command=self.update_task)
        self.btn_update.pack(side="left", padx=4)
        self.btn_delete = ttk.Button(btns, text="删除选中", style="Danger.TButton",
                                     command=self.delete_task)
        self.btn_delete.pack(side="left", padx=4)
        ttk.Button(btns, text="清空表单", command=self.clear_form).pack(side="left", padx=4)
        self.btn_update.state(["disabled"])
        self.btn_delete.state(["disabled"])

        # ---- 搜索 / 过滤 ----
        tool = ttk.Frame(tab)
        tool.grid(row=1, column=0, sticky="ew", padx=8, pady=4)
        ttk.Label(tool, text="搜索").pack(side="left")
        self.search_var = tk.StringVar()
        ttk.Entry(tool, textvariable=self.search_var, width=24).pack(side="left", padx=6)
        self.search_var.trace_add("write", lambda *a: self.refresh_tree())
        ttk.Label(tool, text="状态过滤").pack(side="left", padx=(12, 0))
        self.filter_var = tk.StringVar(value="全部")
        fcb = ttk.Combobox(tool, textvariable=self.filter_var, state="readonly",
                           values=["全部"] + STATUSES, width=8)
        fcb.pack(side="left", padx=6)
        fcb.bind("<<ComboboxSelected>>", lambda e: self.refresh_tree())
        ttk.Button(tool, text="重置", command=self._reset_filter).pack(side="left", padx=6)
        ttk.Label(tool, text="提示：点击表头排序，双击行切换状态", style="Hint.TLabel").pack(side="right")

        # ---- Treeview 表格 ----
        box = ttk.Frame(tab)
        box.grid(row=2, column=0, sticky="nsew", padx=8, pady=4)
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)

        self.tree = ttk.Treeview(box, columns=[c[0] for c in COLUMNS],
                                 show="headings", selectmode="browse")
        for cid, text, width, anchor in COLUMNS:
            self.tree.heading(cid, text=text, command=lambda c=cid: self.sort_by(c))
            self.tree.column(cid, width=width, anchor=anchor, stretch=(cid == "title"))
        vsb = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(box, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")

        self.tree.tag_configure("done", foreground="#9a9a9a")
        self.tree.tag_configure("urgent", foreground="#d9534f")
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.tree.bind("<Double-1>", self.on_double_click)

        # ---- 统计 ----
        stat = ttk.Frame(tab)
        stat.grid(row=3, column=0, sticky="ew", padx=8, pady=(4, 8))
        stat.columnconfigure(1, weight=1)
        ttk.Label(stat, text="整体完成率").grid(row=0, column=0)
        self.stat_bar = ttk.Progressbar(stat, maximum=100, mode="determinate",
                                        style="Green.Horizontal.TProgressbar")
        self.stat_bar.grid(row=0, column=1, sticky="ew", padx=8)
        self.stat_lbl = ttk.Label(stat, text="0 / 0")
        self.stat_lbl.grid(row=0, column=2)

    # ---- 任务数据操作 ----
    def _read_form(self):
        title = self.title_var.get().strip()
        if not title:
            messagebox.showwarning("提示", "请输入任务标题")
            self.title_entry.focus_set()
            return None
        try:
            hours = float(self.hours_var.get())
            if hours <= 0:
                raise ValueError
        except ValueError:
            messagebox.showwarning("提示", "预计工时必须是大于 0 的数字")
            return None
        progress = int(round(self.progress_var.get()))
        status = self.status_sel.get()
        if status == "已完成":
            progress = 100
        return {"title": title, "prio": self.prio_var.get(), "status": status,
                "hours": hours, "progress": progress, "urgent": self.urgent_var.get()}

    def add_task(self):
        data = self._read_form()
        if data is None:
            return
        data["id"] = self.next_id
        self.next_id += 1
        self.tasks.append(data)
        self.refresh_tree()
        self.clear_form()
        self.set_status(f"已添加任务：{data['title']}")

    def update_task(self):
        data = self._read_form()
        if data is None or self.selected_id is None:
            return
        for t in self.tasks:
            if t["id"] == self.selected_id:
                t.update(data)
                break
        self.refresh_tree()
        self.set_status("任务已更新")

    def delete_task(self):
        if self.selected_id is None:
            return
        if not messagebox.askyesno("确认", "确定删除选中的任务吗？"):
            return
        self.tasks = [t for t in self.tasks if t["id"] != self.selected_id]
        self.clear_form()
        self.refresh_tree()
        self.set_status("任务已删除")

    def clear_form(self):
        self.title_var.set("")
        self.prio_var.set(PRIORITIES[1])
        self.status_sel.set(STATUSES[0])
        self.hours_var.set("1.0")
        self.progress_var.set(0)
        self.urgent_var.set(False)
        self.selected_id = None
        self.tree.selection_remove(self.tree.selection())
        self.btn_update.state(["disabled"])
        self.btn_delete.state(["disabled"])

    def _reset_filter(self):
        self.search_var.set("")
        self.filter_var.set("全部")
        self.refresh_tree()

    def on_select(self, _event=None):
        sel = self.tree.selection()
        if not sel:
            return
        tid = int(sel[0])
        t = next((x for x in self.tasks if x["id"] == tid), None)
        if t is None:
            return
        self.selected_id = tid
        self.title_var.set(t["title"])
        self.prio_var.set(t["prio"])
        self.status_sel.set(t["status"])
        self.hours_var.set(f"{t['hours']:g}")
        self.progress_var.set(t["progress"])
        self.urgent_var.set(t["urgent"])
        self.btn_update.state(["!disabled"])
        self.btn_delete.state(["!disabled"])

    def on_double_click(self, event):
        """双击行：状态循环切换 待办 → 进行中 → 已完成"""
        if self.tree.identify_region(event.x, event.y) != "cell":
            return
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        for t in self.tasks:
            if t["id"] == int(iid):
                t["status"] = STATUSES[(STATUSES.index(t["status"]) + 1) % len(STATUSES)]
                if t["status"] == "已完成":
                    t["progress"] = 100
                self.set_status(f"任务 #{t['id']} 状态 → {t['status']}")
                break
        self.refresh_tree()

    # ---- 排序 / 刷新 ----
    def sort_by(self, col):
        if self.sort_col == col:
            self.sort_rev = not self.sort_rev
        else:
            self.sort_col, self.sort_rev = col, False
        self.refresh_tree()

    def _sort_key(self, t):
        c = self.sort_col
        if c == "prio":
            return PRIORITIES.index(t["prio"])
        if c == "status":
            return STATUSES.index(t["status"])
        return t[c]

    def refresh_tree(self):
        kw = self.search_var.get().strip().lower()
        st = self.filter_var.get()
        rows = [t for t in self.tasks
                if kw in t["title"].lower() and st in ("全部", t["status"])]
        rows.sort(key=self._sort_key, reverse=self.sort_rev)

        self.tree.delete(*self.tree.get_children())
        for t in rows:
            tags = ["done"] if t["status"] == "已完成" else (["urgent"] if t["urgent"] else [])
            self.tree.insert("", "end", iid=str(t["id"]), tags=tags, values=(
                t["id"], t["title"], t["prio"], t["status"],
                f"{t['hours']:g}", f"{t['progress']}%", "是" if t["urgent"] else ""))

        # 表头显示排序箭头
        for cid, text, *_ in COLUMNS:
            arrow = (" ▼" if self.sort_rev else " ▲") if cid == self.sort_col else ""
            self.tree.heading(cid, text=text + arrow)

        # 恢复选中
        if self.selected_id is not None and self.tree.exists(str(self.selected_id)):
            self.tree.selection_set(str(self.selected_id))

        total = len(self.tasks)
        done = sum(1 for t in self.tasks if t["status"] == "已完成")
        self.stat_bar["value"] = (done / total * 100) if total else 0
        self.stat_lbl.config(text=f"{done} / {total} 已完成")

    # ---- 持久化 ----
    def save_tasks(self, path=None):
        path = Path(path) if path else DATA_FILE
        try:
            path.write_text(json.dumps(
                {"next_id": self.next_id, "tasks": self.tasks}, ensure_ascii=False, indent=2),
                encoding="utf-8")
            self.set_status(f"已保存到 {path}")
        except OSError as e:
            messagebox.showerror("保存失败", str(e))

    def load_tasks(self, path=None, silent=False):
        path = Path(path) if path else DATA_FILE
        if path.exists():
            try:
                obj = json.loads(path.read_text(encoding="utf-8"))
                self.tasks = obj.get("tasks", [])
                self.next_id = obj.get("next_id", max([t["id"] for t in self.tasks], default=0) + 1)
            except (OSError, ValueError, KeyError) as e:
                if not silent:
                    messagebox.showerror("读取失败", str(e))
        elif not self.tasks:
            # 首次运行放几条示例数据
            samples = [("学习 ttk.Style", "高", "进行中", 3, 40, True),
                       ("完成 Treeview 练习", "中", "待办", 2, 0, False),
                       ("整理笔记", "低", "已完成", 1, 100, False)]
            for title, prio, st, h, p, u in samples:
                self.tasks.append({"id": self.next_id, "title": title, "prio": prio,
                                   "status": st, "hours": h, "progress": p, "urgent": u})
                self.next_id += 1
        self.refresh_tree()

    def export_tasks(self):
        p = filedialog.asksaveasfilename(defaultextension=".json",
                                         filetypes=[("JSON 文件", "*.json")])
        if p:
            self.save_tasks(p)

    def import_tasks(self):
        p = filedialog.askopenfilename(filetypes=[("JSON 文件", "*.json")])
        if p:
            self.load_tasks(p)
            self.set_status(f"已导入 {p}")

    # ------------------------------------------------------------------
    # 标签页 2：控件展示
    # ------------------------------------------------------------------
    def _build_showcase_tab(self, tab):
        tab.columnconfigure((0, 1), weight=1, uniform="col")
        tab.rowconfigure(0, weight=1)

        # ================= 左：输入类控件 =================
        left = ttk.Labelframe(tab, text="输入类控件", padding=12)
        left.grid(row=0, column=0, sticky="nsew", padx=(8, 4), pady=8)
        left.columnconfigure(1, weight=1)

        def row(r, label, widget, **grid):
            ttk.Label(left, text=label).grid(row=r, column=0, sticky="w", pady=5)
            widget.grid(row=r, column=1, sticky="ew", padx=(8, 0), **grid)
            return widget

        self.demo_widgets = []  # 稍后用于统一启用/禁用

        self.pwd_var = tk.StringVar(value="secret")
        pwd = row(0, "Entry(密码)", ttk.Entry(left, textvariable=self.pwd_var, show="●"))
        self.show_pwd = tk.BooleanVar(value=False)
        chk_show = ttk.Checkbutton(left, text="显示密码", variable=self.show_pwd,
                                   command=lambda: pwd.config(show="" if self.show_pwd.get() else "●"))
        chk_show.grid(row=1, column=1, sticky="w", padx=(8, 0))

        cb = row(2, "Combobox", ttk.Combobox(left, values=["Python", "Java", "Go", "Rust"],
                                               state="readonly"))
        cb.current(0)

        sp = row(3, "Spinbox", ttk.Spinbox(left, from_=0, to=10, wrap=True))
        sp.set(5)

        self.opt_var = tk.StringVar()
        om = row(4, "OptionMenu", ttk.OptionMenu(left, self.opt_var, "选项 A", "选项 A", "选项 B", "选项 C"))

        mb = ttk.Menubutton(left, text="点击展开菜单")
        menu = tk.Menu(mb, tearoff=False)
        for item in ("复制", "粘贴", "剪切"):
            menu.add_command(label=item, command=lambda i=item: self.set_status(f"点击了菜单项：{i}"))
        mb["menu"] = menu
        row(5, "Menubutton", mb)

        rb_box = ttk.Frame(left)
        self.radio_var = tk.StringVar(value="small")
        for text, val in (("小", "small"), ("中", "medium"), ("大", "large")):
            ttk.Radiobutton(rb_box, text=text, value=val, variable=self.radio_var,
                            command=lambda: self.set_status(f"Radiobutton = {self.radio_var.get()}")
                            ).pack(side="left", padx=(0, 10))
        row(6, "Radiobutton", rb_box)

        ttk.Separator(left, orient="horizontal").grid(row=7, column=0, columnspan=2,
                                                      sticky="ew", pady=10)

        # —— state() 机制演示 ——
        self.disable_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(left, text="禁用上面的控件（演示 widget.state）",
                        variable=self.disable_var, command=self._toggle_demo_state
                        ).grid(row=8, column=0, columnspan=2, sticky="w")
        self.state_lbl = ttk.Label(left, text="当前 Entry 状态：[]", style="Hint.TLabel")
        self.state_lbl.grid(row=9, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.demo_widgets = [pwd, chk_show, cb, sp, om, mb]

        # ================= 右：进度 / 树 =================
        right = ttk.Labelframe(tab, text="进度 / 树形结构", padding=12)
        right.grid(row=0, column=1, sticky="nsew", padx=(4, 8), pady=8)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(5, weight=1)

        # Scale 与 Progressbar 共享同一个变量，拖动即联动
        self.scale_var = tk.DoubleVar(value=35)
        top = ttk.Frame(right)
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(0, weight=1)
        ttk.Scale(top, from_=0, to=100, variable=self.scale_var).grid(row=0, column=0, sticky="ew")
        self.scale_lbl = ttk.Label(top, width=6, anchor="e")
        self.scale_lbl.grid(row=0, column=1)
        self.scale_var.trace_add(
            "write", lambda *a: self.scale_lbl.config(text=f"{self.scale_var.get():.0f}%"))
        self.scale_var.set(35)

        ttk.Progressbar(right, variable=self.scale_var, maximum=100).grid(
            row=1, column=0, sticky="ew", pady=(8, 2))
        ttk.Label(right, text="↑ Scale 与 Progressbar 共用一个 DoubleVar",
                  style="Hint.TLabel").grid(row=2, column=0, sticky="w")

        busy = ttk.Frame(right)
        busy.grid(row=3, column=0, sticky="ew", pady=(12, 8))
        busy.columnconfigure(0, weight=1)
        self.busy_bar = ttk.Progressbar(busy, mode="indeterminate")
        self.busy_bar.grid(row=0, column=0, sticky="ew")
        ttk.Button(busy, text="开始", width=6,
                   command=lambda: self.busy_bar.start(12)).grid(row=0, column=1, padx=(8, 2))
        ttk.Button(busy, text="停止", width=6,
                   command=self.busy_bar.stop).grid(row=0, column=2)

        ttk.Separator(right).grid(row=4, column=0, sticky="ew", pady=4)

        # 树形 Treeview（show="tree headings" 同时显示 #0 树列与表头）
        tbox = ttk.Frame(right)
        tbox.grid(row=5, column=0, sticky="nsew")
        tbox.columnconfigure(0, weight=1)
        tbox.rowconfigure(0, weight=1)
        tv = ttk.Treeview(tbox, columns=("kind", "size"), show="tree headings", height=8)
        tv.heading("#0", text="名称")
        tv.heading("kind", text="类型")
        tv.heading("size", text="大小")
        tv.column("#0", width=160)
        tv.column("kind", width=70, anchor="center")
        tv.column("size", width=70, anchor="e")
        sb = ttk.Scrollbar(tbox, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")

        proj = tv.insert("", "end", text="my_project", values=("文件夹", ""), open=True)
        src = tv.insert(proj, "end", text="src", values=("文件夹", ""), open=True)
        tv.insert(src, "end", text="main.py", values=("Python", "4 KB"))
        tv.insert(src, "end", text="utils.py", values=("Python", "2 KB"))
        docs = tv.insert(proj, "end", text="docs", values=("文件夹", ""))
        tv.insert(docs, "end", text="README.md", values=("Markdown", "1 KB"))
        tv.insert(proj, "end", text="requirements.txt", values=("文本", "1 KB"))
        tv.bind("<<TreeviewSelect>>", lambda e: self.set_status(
            "选中：" + ", ".join(tv.item(i, "text") for i in tv.selection())))

    def _toggle_demo_state(self):
        """state() 接收列表：['disabled'] 添加状态，['!disabled'] 移除状态"""
        flag = ["disabled"] if self.disable_var.get() else ["!disabled"]
        for w in self.demo_widgets:
            w.state(flag)
        entry = self.demo_widgets[0]
        self.state_lbl.config(text=f"当前 Entry 状态：{list(entry.state())}，"
                                   f"instate(['disabled']) = {entry.instate(['disabled'])}")

    # ------------------------------------------------------------------
    # 标签页 3：主题与样式
    # ------------------------------------------------------------------
    def _build_style_tab(self, tab):
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(0, weight=1)

        pw = ttk.Panedwindow(tab, orient="horizontal")
        pw.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)

        left = ttk.Frame(pw, padding=8)
        right = ttk.Frame(pw, padding=8)
        pw.add(left, weight=1)
        pw.add(right, weight=2)

        # ---- 左：主题选择 + 样式预览 ----
        theme_box = ttk.Labelframe(left, text="主题（Theme）", padding=10)
        theme_box.pack(fill="x")
        theme_cb = ttk.Combobox(theme_box, textvariable=self.theme_var, state="readonly",
                                values=list(self.style.theme_names()))
        theme_cb.pack(fill="x")
        theme_cb.bind("<<ComboboxSelected>>", lambda e: self.apply_theme(self.theme_var.get()))
        ttk.Label(theme_box, text="native 主题（vista/aqua）下，背景色等自定义\n选项可能不生效，推荐使用 clam。",
                  style="Hint.TLabel").pack(anchor="w", pady=(6, 0))

        prev = ttk.Labelframe(left, text="自定义样式预览", padding=10)
        prev.pack(fill="x", pady=10)
        ttk.Button(prev, text="TButton（默认）").pack(fill="x", pady=3)
        ttk.Button(prev, text="Accent.TButton", style="Accent.TButton").pack(fill="x", pady=3)
        ttk.Button(prev, text="Danger.TButton", style="Danger.TButton").pack(fill="x", pady=3)
        dis = ttk.Button(prev, text="Accent（禁用状态）", style="Accent.TButton")
        dis.pack(fill="x", pady=3)
        dis.state(["disabled"])
        ttk.Progressbar(prev, value=70, style="Green.Horizontal.TProgressbar").pack(fill="x", pady=6)

        insp = ttk.Labelframe(left, text="样式检查器", padding=10)
        insp.pack(fill="x")
        self.style_name_var = tk.StringVar(value="TButton")
        names = ["TButton", "Accent.TButton", "TEntry", "TCombobox", "TCheckbutton",
                 "TNotebook.Tab", "TScrollbar", "Treeview", "Horizontal.TProgressbar",
                 "Horizontal.TScale", "TLabelframe"]
        ttk.Combobox(insp, textvariable=self.style_name_var, values=names).pack(fill="x")
        ttk.Button(insp, text="查看 layout / configure / map",
                   command=self.inspect_style).pack(fill="x", pady=(8, 0))

        # ---- 右：输出区（ttk 没有 Text，使用 tk.Text 配合 ttk.Scrollbar）----
        out = ttk.Labelframe(right, text="检查结果", padding=6)
        out.pack(fill="both", expand=True)
        out.columnconfigure(0, weight=1)
        out.rowconfigure(0, weight=1)
        self.out_text = tk.Text(out, wrap="none", font=("Consolas", 10), height=10, relief="flat")
        ysb = ttk.Scrollbar(out, orient="vertical", command=self.out_text.yview)
        xsb = ttk.Scrollbar(out, orient="horizontal", command=self.out_text.xview)
        self.out_text.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set, state="disabled")
        self.out_text.grid(row=0, column=0, sticky="nsew")
        ysb.grid(row=0, column=1, sticky="ns")
        xsb.grid(row=1, column=0, sticky="ew")
        self._write_out(
            "ttk 的外观由四层概念决定：\n\n"
            "  Theme   主题   整套外观（clam / alt / default / classic …）\n"
            "  Style   样式   控件的命名外观，如 TButton、Accent.TButton\n"
            "  Layout  布局   样式由哪些 element（元素）嵌套组成\n"
            "  State   状态   active / pressed / disabled / focus … 用 style.map 随状态变化\n\n"
            "在左侧选择一个样式名，点击「查看」即可看到它的 layout、已配置选项与状态映射。\n")

    def _write_out(self, text):
        self.out_text.config(state="normal")
        self.out_text.delete("1.0", "end")
        self.out_text.insert("1.0", text)
        self.out_text.config(state="disabled")

    def inspect_style(self):
        name = self.style_name_var.get().strip()
        s = self.style
        lines = [f"主题：{self.theme_var.get()}    样式：{name}", "=" * 56, "", "[Layout 布局]"]

        def dump(layout, depth=0):
            for elem, opts in layout:
                opts = dict(opts or {})
                children = opts.pop("children", None)
                extra = ", ".join(f"{k}={v}" for k, v in opts.items())
                lines.append("  " * (depth + 1) + elem + (f"  ({extra})" if extra else ""))
                if children:
                    dump(children, depth + 1)

        try:
            layout = s.layout(name)
            dump(layout) if layout else lines.append("  (空)")
        except tk.TclError as e:
            lines.append(f"  无法读取：{e}")

        lines += ["", "[Configure 静态选项]"]
        try:
            conf = s.configure(name) or {}
            lines += [f"  {k:<14} = {v}" for k, v in sorted(conf.items())] or ["  (无)"]
        except tk.TclError as e:
            lines.append(f"  无法读取：{e}")

        lines += ["", "[Map 状态映射]"]
        try:
            mp = s.map(name) or {}
            if mp:
                for opt, pairs in mp.items():
                    lines.append(f"  {opt}:")
                    lines += [f"      {p}" for p in pairs]
            else:
                lines.append("  (无)")
        except tk.TclError as e:
            lines.append(f"  无法读取：{e}")

        self._write_out("\n".join(lines))
        self.set_status(f"已检查样式：{name}")

    # ------------------------------------------------------------------
    def on_close(self):
        self.save_tasks()
        self.destroy()


def main():
    try:  # Windows 高分屏下让界面更清晰
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    App().mainloop()


if __name__ == "__main__":
    main()
