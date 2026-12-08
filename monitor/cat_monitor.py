import sys
import os
import json
import glob
import subprocess
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, font as tkfont
import ctypes
from datetime import datetime
import re
import urllib.request

# Windows 原生高 DPI 缩放感知
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

# 任务栏独立进程 AppId
try:
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('postgull.monitor.panel')
except Exception:
    pass

# 默认用脚本自身所在目录，整个文件夹搬到哪都能跑。
# 需要指向别处时设环境变量 POSTGULL_HOME。
BASE_DIR = os.environ.get("POSTGULL_HOME") or os.path.dirname(os.path.abspath(__file__))
REG_PATH = os.path.join(BASE_DIR, "registry.json")
QUEUE_DIR = os.path.join(BASE_DIR, "queue")
ARCHIVE_PATH = os.path.join(QUEUE_DIR, "archive.jsonl")
ICO_PATH = os.path.join(BASE_DIR, "assets", "logo.ico")
# 标题栏与任务栏用的 PNG。Tk 的 PhotoImage 不认 ICO，只认 PNG/GIF，
# 而 iconbitmap 在部分环境会被忽略，所以两条路都准备一份。
LOGO_SMALL = os.path.join(BASE_DIR, "assets", "logo-28.png")
LOGO_LARGE = os.path.join(BASE_DIR, "assets", "logo-64.png")
RELAY_SCRIPT = os.path.join(BASE_DIR, "relay.mjs")
LAYOUT_SCRIPT = os.path.join(BASE_DIR, "layout.mjs")

FONT_FAMILY = "Microsoft YaHei UI"

# 分类名列的固定宽度。定死才能让不同分类右侧的槽位卡片起点对齐。
CAT_COL_WIDTH = 132

PROMPTS = {
    "dsh-bridge": "你是 dsh 的全新 bridge 跨软件桥接会话。请先读 本目录下的 docs/relay-quickstart.md（信箱怎么用，五分钟读完），再读 本目录下的 README.md 与 本目录下的 registry.json，向旧 DSH Bridge 索要当前通信现状与启动提示词，完成自检后更新自身为活跃会话。",
    "dsh-work": "你是 dsh 的全新 work 任务对话。请先读 本目录下的 docs/relay-quickstart.md（信箱怎么用，五分钟读完），再读 本目录下的 README.md 与 本目录下的 registry.json，向旧 DSH Work 索要任务进展与启动提示词，完成交接后更新自身为活跃会话。",
    "codex-bridge": "你是 codex 的全新 bridge 跨软件桥接会话。请先读 本目录下的 docs/relay-quickstart.md（信箱怎么用，五分钟读完），再读 本目录下的 README.md 与 本目录下的 registry.json，向旧 codex Bridge（registry.json 里 codex / bridge 的上任会话，不是 dsh）索要通信现状与启动提示词，完成自检后更新自身为活跃会话。",
    "codex-work": "你是 codex 的全新 work 任务对话。请先读 本目录下的 docs/relay-quickstart.md（信箱怎么用，五分钟读完），再读 本目录下的 README.md 与 本目录下的 registry.json，向旧 codex Work（registry.json 里 codex / work 的上任会话，不是 dsh）索要任务进展与启动提示词，完成交接后更新自身为活跃会话。",
    "agy-bridge": "你是 agy 的全新 bridge 跨软件桥接会话。请先读 本目录下的 docs/relay-quickstart.md（信箱怎么用，五分钟读完），再读 本目录下的 README.md 与 本目录下的 registry.json，向旧 agy Bridge（registry.json 里 agy / bridge 的上任会话，不是 dsh）索要通信现状与启动提示词，保持界面打开后更新自身为活跃会话。",
    "agy-work": "你是 agy 的全新 work 任务对话。请先读 本目录下的 docs/relay-quickstart.md（信箱怎么用，五分钟读完），再读 本目录下的 README.md 与 本目录下的 registry.json，向旧 agy Work（registry.json 里 agy / work 的上任会话，不是 dsh）索要任务进展与启动提示词，完成交接后更新自身为活跃会话。"
}

def normalize_name(raw_name):
    """把 to 字段归一成面板用的短标签。

    支持三种写法，必须都认，否则带槽位的目标会被抹平成同一个分类，
    筛选项与自动派发都会错：
      dsh/work            -> dsh(work)
      dsh/work#a          -> dsh(work#a)
      dsh(work)           -> dsh(work)（面板自己拼的旧写法）
    """
    if not raw_name:
        return "未知"
    s = str(raw_name).strip()
    # 已经是 xxx(yyy) 形式，原样返回，避免二次加工
    m = re.match(r'^([a-z]+)\(([^)]*)\)$', s, re.I)
    if m:
        return f"{m.group(1).lower()}({m.group(2).lower()})"
    # 软件/类别#槽位 或 软件/类别
    m = re.match(r'^([a-z]+)/([a-z0-9_]+)(?:#([a-z0-9_]+))?$', s, re.I)
    if m:
        sw, cat, slot = m.group(1).lower(), m.group(2).lower(), (m.group(3) or '').lower()
        return f"{sw}({cat}#{slot})" if slot else f"{sw}({cat})"
    # 兜底：旧的模糊匹配逻辑，兼容历史记录里不成格式的 to
    low = s.lower()
    sw = "dsh" if "dsh" in low or "deepseek" in low else ("codex" if "codex" in low else ("agy" if "agy" in low or "gemini" in low or "antigravity" in low else "other"))
    cat = "bridge" if "bridge" in low or "桥接" in low else ("work" if "work" in low or "任务" in low or "协同" in low else "")
    if sw != "other" and cat:
        return f"{sw}({cat})"
    if sw != "other":
        return sw
    return str(raw_name)[:12]

# 苹果经典圆角胶囊开关组件
class IOSSwitch(tk.Canvas):
    def __init__(self, parent, width=54, height=28, bg_color="#0d1117", on_change=None):
        super().__init__(parent, width=width, height=height, bg=bg_color, highlightthickness=0, cursor="hand2")
        self.w = width
        self.h = height
        self.r = height // 2
        self.state = False
        self.on_change = on_change
        
        self.col_off_track = "#30363d"
        self.col_on_track = "#34c759"
        self.col_thumb = "#ffffff"
        
        self.bind("<Button-1>", self.toggle)
        self.draw()

    def set_state(self, val, trigger_callback=False):
        if self.state != val:
            self.state = val
            self.draw()
            if trigger_callback and self.on_change:
                self.on_change(self.state)

    def toggle(self, event=None):
        self.state = not self.state
        self.draw()
        if self.on_change:
            self.on_change(self.state)

    def draw(self):
        self.delete("all")
        track_color = self.col_on_track if self.state else self.col_off_track
        self.create_oval(0, 0, self.h, self.h, fill=track_color, outline="")
        self.create_oval(self.w - self.h, 0, self.w, self.h, fill=track_color, outline="")
        self.create_rectangle(self.r, 0, self.w - self.r, self.h, fill=track_color, outline="")
        
        pad = 2
        d = self.h - (pad * 2)
        if self.state:
            x0 = self.w - self.h + pad
        else:
            x0 = pad
        y0 = pad
        self.create_oval(x0, y0, x0 + d, y0 + d, fill=self.col_thumb, outline="")

# 消息详情与打回弹窗
class DarkPromptDialog(tk.Toplevel):
    """深色输入框。替代 simpledialog.askstring 的白色系统弹窗。

    simpledialog 用的是系统默认配色，在这套深色面板里格外突兀，
    用户当场指出过。这里按 MessageDetailDialog 的配色自己画一个。
    """

    def __init__(self, parent, title, prompt, initial="", ok_text="确定"):
        super().__init__(parent)
        self.title(title)
        self.result = None

        self.c_bg = "#0d1117"
        self.c_card = "#161b22"
        self.c_border = "#30363d"
        self.c_fg = "#c9d1d9"
        self.c_dim = "#8b949e"
        self.c_blue = "#58a6ff"
        self.c_btn = "#21262d"

        self.configure(bg=self.c_bg)
        self.transient(parent)
        self.resizable(False, False)

        body = tk.Frame(self, bg=self.c_bg, padx=20, pady=16)
        body.pack(fill="both", expand=True)

        tk.Label(
            body, text=title, font=(FONT_FAMILY, 12, "bold"),
            bg=self.c_bg, fg=self.c_blue, anchor="w",
        ).pack(fill="x", pady=(0, 6))

        tk.Label(
            body, text=prompt, font=(FONT_FAMILY, 10),
            bg=self.c_bg, fg=self.c_dim, anchor="w", justify="left", wraplength=380,
        ).pack(fill="x", pady=(0, 10))

        wrap = tk.Frame(body, bg=self.c_card, highlightbackground=self.c_border, highlightthickness=1)
        wrap.pack(fill="x", pady=(0, 14))
        self.entry = tk.Entry(
            wrap, font=(FONT_FAMILY, 11), bg=self.c_card, fg=self.c_fg,
            insertbackground=self.c_fg, relief="flat", bd=0,
        )
        self.entry.pack(fill="x", padx=10, pady=8)
        self.entry.insert(0, initial or "")
        self.entry.select_range(0, "end")

        btns = tk.Frame(body, bg=self.c_bg)
        btns.pack(fill="x")
        tk.Button(
            btns, text="取消", font=(FONT_FAMILY, 10), bg=self.c_btn, fg=self.c_dim,
            activebackground=self.c_border, activeforeground=self.c_fg,
            relief="flat", highlightbackground=self.c_border, highlightthickness=1,
            padx=16, pady=4, cursor="hand2", command=self._cancel,
        ).pack(side="right")
        tk.Button(
            btns, text=ok_text, font=(FONT_FAMILY, 10, "bold"), bg=self.c_btn, fg=self.c_blue,
            activebackground=self.c_blue, activeforeground="#ffffff",
            relief="flat", highlightbackground=self.c_border, highlightthickness=1,
            padx=20, pady=4, cursor="hand2", command=self._ok,
        ).pack(side="right", padx=(0, 10))

        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self._cancel())

        self.update_idletasks()
        w = max(420, self.winfo_reqwidth())
        h = self.winfo_reqheight()
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        self.geometry(f"{w}x{h}+{px + max(0, (pw - w) // 2)}+{py + max(0, (ph - h) // 3)}")

        self.grab_set()
        self.entry.focus_set()

    def _ok(self):
        self.result = self.entry.get()
        self.destroy()

    def _cancel(self):
        self.result = None
        self.destroy()


def ask_dark(parent, title, prompt, initial=""):
    """弹深色输入框并返回输入内容；取消返回 None。"""
    dlg = DarkPromptDialog(parent, title, prompt, initial)
    parent.wait_window(dlg)
    return dlg.result


class MessageDetailDialog(tk.Toplevel):
    def __init__(self, parent, item, on_rejected_callback=None, on_deleted_callback=None):
        super().__init__(parent)
        self.title("信箱消息详情与处置")
        # master/app 记一份：手动投递要读面板的 all_queue_items 与 lbl_footer。
        # Toplevel.master 是 Tk 的构造参数名，不能靠它，单独存 app。
        self.app = parent
        self.item = item
        self.on_rejected_callback = on_rejected_callback
        self.on_deleted_callback = on_deleted_callback
        
        w, h = 640, 720
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        x = max(50, (sw - w) // 2)
        y = max(50, (sh - h) // 2)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.minsize(580, 600)
        
        self.c_bg = "#0d1117"
        self.c_card = "#161b22"
        self.c_border = "#30363d"
        self.c_fg = "#c9d1d9"
        self.c_dim = "#8b949e"
        self.c_blue = "#58a6ff"
        self.c_red = "#f85149"
        self.c_btn = "#21262d"
        
        self.configure(bg=self.c_bg)
        self.transient(parent)
        self.grab_set()
        
        self.setup_ui()

    def setup_ui(self):
        pad_frame = tk.Frame(self, bg=self.c_bg, padx=20, pady=16)
        pad_frame.pack(fill="both", expand=True)
        
        # 1. 顶部基础元数据卡片
        meta_card = tk.Frame(pad_frame, bg=self.c_card, highlightbackground=self.c_border, highlightthickness=1, padx=14, pady=10)
        meta_card.pack(fill="x", pady=(0, 12))
        
        f_from = normalize_name(self.item.get("from", "未知"))
        f_to = normalize_name(self.item.get("to", "未知"))
        f_token = self.item.get("token", "未知")
        f_time = self.item.get("createdAt", "")
        
        r1 = tk.Frame(meta_card, bg=self.c_card)
        r1.pack(fill="x")
        tk.Label(r1, text=f"路由: {f_from}  ➔  {f_to}", font=(FONT_FAMILY, 11, "bold"), bg=self.c_card, fg=self.c_blue).pack(side="left")
        tk.Label(r1, text=f_time[:19].replace("T", " "), font=(FONT_FAMILY, 10), bg=self.c_card, fg=self.c_dim).pack(side="right")
        
        r2 = tk.Frame(meta_card, bg=self.c_card)
        r2.pack(fill="x", pady=(4, 0))
        tk.Label(r2, text=f"凭证 Token: {f_token}", font=(FONT_FAMILY, 9), bg=self.c_card, fg=self.c_dim).pack(side="left")
        
        reason = self.item.get("sleepReason", "")
        if reason:
            tk.Label(meta_card, text=f"暂存原因: {reason}", font=(FONT_FAMILY, 9), bg=self.c_card, fg="#d29922", anchor="w").pack(fill="x", pady=(4, 0))

        # 底部按钮区先 pack 到底部，再让正文区占据剩余空间。
        # 顺序很关键：正文区若带 expand=True 且先 pack，会把底部挤出可视区，
        # 实测超出 454 px，按钮看不到也点不到。
        reject_card = tk.Frame(pad_frame, bg=self.c_card, highlightbackground=self.c_border, highlightthickness=1, padx=14, pady=12)
        reject_card.pack(side="bottom", fill="x", pady=(12, 0))

        # 2. 完整内容可滚动阅读区（装进剩下的空间）
        tk.Label(pad_frame, text="完整消息正文 (可上下滑动查看)", font=(FONT_FAMILY, 10, "bold"), bg=self.c_bg, fg=self.c_dim).pack(side="top", anchor="w", pady=(0, 4))

        content_card = tk.Frame(pad_frame, bg=self.c_card, highlightbackground=self.c_border, highlightthickness=1)
        content_card.pack(side="top", fill="both", expand=True, pady=(0, 0))
        
        self.txt_content = tk.Text(
            content_card, bg=self.c_card, fg=self.c_fg, font=(FONT_FAMILY, 10),
            wrap="word", relief="flat", padx=12, pady=10, highlightthickness=0,
            # 显式给小的默认高度：Text 默认 24 行，会让内容区请求 744 px，
            # 把底部按钮区挤出窗口。给 8 行后总需求落在窗口内，
            # 实际显示高度仍由 fill/expand 撑满剩余空间。
            height=8, width=40,
        )
        sb = ttk.Scrollbar(content_card, orient="vertical", command=self.txt_content.yview)
        self.txt_content.configure(yscrollcommand=sb.set)
        
        self.txt_content.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        
        full_text = self.item.get("finalText", "") or self.item.get("body", "") or self.item.get("summary", "")
        self.txt_content.insert("1.0", full_text)
        self.txt_content.config(state="disabled")

        # 3. 打回与反馈控制区（沿用上面已 pack 到底部的那个 reject_card）
        tk.Label(reject_card, text="打回与处置 (Reject & Return)", font=(FONT_FAMILY, 10, "bold"), bg=self.c_card, fg=self.c_red).pack(anchor="w", pady=(0, 6))
        
        # 快捷理由标签按钮
        tag_frame = tk.Frame(reject_card, bg=self.c_card)
        tag_frame.pack(fill="x", pady=(0, 6))
        
        tk.Label(tag_frame, text="快捷理由:", font=(FONT_FAMILY, 9), bg=self.c_card, fg=self.c_dim).pack(side="left", padx=(0, 6))
        
        quick_reasons = [
            "发往了错的对话",
            "这个agent暂时不会醒来",
            "这条消息不重要",
            "后续和别的消息一起发出即可"
        ]
        for qr in quick_reasons:
            btn_qr = tk.Button(
                tag_frame, text=qr, font=(FONT_FAMILY, 8), bg=self.c_btn, fg=self.c_fg,
                relief="flat", highlightbackground=self.c_border, highlightthickness=1,
                padx=6, pady=2, cursor="hand2",
                command=lambda r=qr: self.set_reason(r)
            )
            btn_qr.pack(side="left", padx=3)

        # 提示词输入框
        input_row = tk.Frame(reject_card, bg=self.c_card)
        input_row.pack(fill="x", pady=(4, 8))
        
        self.ent_reason = tk.Entry(
            input_row, font=(FONT_FAMILY, 10), bg="#0d1117", fg=self.c_fg,
            relief="flat", highlightbackground=self.c_border, highlightthickness=1,
            insertbackground=self.c_fg
        )
        self.ent_reason.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 10))
        
        # 打回按钮
        btn_reject = tk.Button(
            input_row, text="❌ 确认打回", font=(FONT_FAMILY, 10, "bold"),
            bg="#b62324", fg="#ffffff", activebackground="#f85149", activeforeground="#ffffff",
            relief="flat", padx=14, pady=4, cursor="hand2",
            command=self.confirm_reject
        )
        btn_reject.pack(side="right")

        # 手动补投：只投这一条，不必等自动派发。
        # 放在打回按钮左边，莫兰蒂绿（低饱和、带灰的墨绿），与红色的打回形成
        # 一进一出的对照。莫兰蒂绿不走 c_green（那是状态色，偏亮），单独给值。
        MORANDI_GREEN = "#6b8f71"
        MORANDI_GREEN_HOVER = "#7fa186"
        self.btn_flash_one = tk.Button(
            input_row, text="⚡ 手动投递", font=(FONT_FAMILY, 10, "bold"),
            bg=MORANDI_GREEN, fg="#ffffff", activebackground=MORANDI_GREEN_HOVER,
            activeforeground="#ffffff", relief="flat", padx=14, pady=4, cursor="hand2",
            command=self.confirm_flush_one
        )
        self.btn_flash_one.pack(side="right", padx=(0, 10))

        # 直接删除：不打回、不通知发送方，直接从信箱丢掉。
        # 打回适合「发错目标，要让对方知道」，删除适合「这条本来就是多余的」。
        del_row = tk.Frame(reject_card, bg=self.c_card)
        del_row.pack(fill="x", pady=(8, 0))

        tk.Label(
            del_row, text="删掉这条不会通知发送方，消息正文也不归档。",
            font=(FONT_FAMILY, 9), bg=self.c_card, fg=self.c_dim, anchor="w"
        ).pack(side="left")

        btn_delete = tk.Button(
            del_row, text="🗑 直接删除", font=(FONT_FAMILY, 10, "bold"),
            bg=self.c_btn, fg=self.c_red, activebackground="#30363d", activeforeground="#ffffff",
            relief="flat", highlightbackground=self.c_border, highlightthickness=1,
            padx=14, pady=4, cursor="hand2",
            command=self.confirm_delete
        )
        btn_delete.pack(side="right")

    def set_reason(self, text):
        self.ent_reason.delete(0, tk.END)
        self.ent_reason.insert(0, text)

    def confirm_reject(self):
        reason = self.ent_reason.get().strip()
        f_from = self.item.get("from", "发送方")
        token = self.item.get("token", "未知")
        
        confirm_text = f"确定要打回此消息给 [{f_from}] 吗？\n\n凭证: {token}\n附加理由: {reason if reason else '（未附额外说明）'}"
        if not messagebox.askyesno("确认打回", confirm_text, parent=self):
            return
            
        # 执行打回操作
        if self.on_rejected_callback:
            self.on_rejected_callback(self.item, reason)
        self.destroy()

    def confirm_delete(self):
        token = self.item.get("token", "未知")
        f_to = normalize_name(self.item.get("to", "未知"))
        raw_summary = str(self.item.get("summary", "") or "").replace("\n", " ")
        summary = raw_summary[:60] + ("…" if len(raw_summary) > 60 else "")

        confirm_text = (
            f"确定直接删除这条消息吗？\n\n"
            f"凭证: {token}\n"
            f"收件方: {f_to}\n"
            f"摘要: {summary}\n\n"
            f"不会通知发送方，正文也不会写进归档。删掉后无法恢复。"
        )
        if not messagebox.askyesno("确认删除", confirm_text, parent=self):
            return

        if self.on_deleted_callback:
            self.on_deleted_callback(self.item)
        self.destroy()

    def confirm_flush_one(self):
        """手动把这一条投出去，单独调 relay --flush 到它所属的队列。

        不用面板的自动派发路径（那是按「软件-类别」整队投），因为人点这条
        只期待这条走。flush 会把同队列 pending 一起投，这是 relay 的语义，
        所以确认框里写明条数与去向，避免误投。
        """
        item = self.item
        token = item.get("token", "未知")
        to_raw = str(item.get("to", "") or "")
        # to 形如 dsh/work#a 或 agy/work
        m = re.match(r'^([a-z]+)/([a-z0-9_]+)(?:#([a-z0-9_]+))?$', to_raw.strip(), re.I)
        if not m:
            messagebox.showerror("无法投递", f"收件方格式不认识: {to_raw}\n应形如 dsh/work#a", parent=self)
            return
        sw, cat, slot = m.group(1).lower(), m.group(2).lower(), (m.group(3) or '').lower()

        # 同队列里还有几条 pending，一并告知
        same_q = 0
        for it in (getattr(self.app, "all_queue_items", None) or []):
            if str(it.get("to", "")).strip() == to_raw.strip():
                same_q += 1

        confirm_text = (
            f"把这条投出去吗？\n\n"
            f"凭证: {token}\n"
            f"收件方: {to_raw}\n"
            f"该队列当前待投: {max(same_q, 1)} 条（flush 会一起投）\n\n"
            f"投不出去（对方没开窗口、额度未恢复）时消息留在信箱，不会丢。"
        )
        if not messagebox.askyesno("确认手动投递", confirm_text, parent=self):
            return

        cmd = ["node", RELAY_SCRIPT, "--flush", sw, "--category", cat]
        if slot:
            cmd += ["--slot", slot]

        self.btn_flash_one.config(state="disabled", text="投递中…")

        def work():
            try:
                res = subprocess.run(
                    cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore",
                    timeout=180,
                    creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
                )
                out = ((res.stdout or "") + (res.stderr or "")).strip()
                # 0 = 投出去了或信箱本来就空；3 = 对方没开，属正常等待；其他 = 失败
                self.after(0, lambda: self._on_flush_one_done(res.returncode, out))
            except Exception as e:
                self.after(0, lambda: self._on_flush_one_done(-1, str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _on_flush_one_done(self, code, out):
        parent = self.app
        if code == 0:
            msg = "✓ 已投递"
            color = parent.c_green
        elif code == 3:
            msg = "⏸ 对方未激活，消息仍留信箱"
            color = parent.c_yellow
        else:
            msg = "✗ 投递失败，消息仍留信箱"
            color = parent.c_red
        first = out.splitlines()[-1] if out else ""
        parent.lbl_footer.config(text=f"{msg}  {first}"[:160], fg=color)
        parent.copy_text("", msg)
        # 失败也刷新：队列可能被别的进程动过，强制重画更安全
        parent._last_rendered_fingerprint = ""
        parent.scan_queue()
        try:
            self.destroy()
        except Exception:
            pass

class BridgeMonitorApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("PostGull 信鸥 监控面板")
        
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        w = min(1054, int(sw * 0.92))
        h = min(1156, int(sh * 0.92))
        x = max(20, (sw - w) // 2)
        y = max(20, (sh - h) // 2)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.minsize(800, 750)
        
        # 配色
        self.c_bg = "#0d1117"
        self.c_card = "#161b22"
        self.c_border = "#30363d"
        self.c_fg = "#c9d1d9"
        self.c_dim = "#8b949e"
        self.c_blue = "#58a6ff"
        self.c_red = "#f85149"
        self.c_green = "#3fb950"
        self.c_yellow = "#d29922"
        self.c_btn = "#21262d"
        self.c_btn_hover = "#30363d"
        
        self.configure(bg=self.c_bg)
        
        if os.path.exists(ICO_PATH):
            try:
                self.iconbitmap(ICO_PATH)
            except Exception:
                pass

        # 任务栏与标题栏图标。iconbitmap 只认 .ico，且部分环境下会被忽略，
        # 再用 PNG 设一次大图标，两条路都走一遍。
        # Tk 8.6 原生支持 PNG，不需要 Pillow。
        #
        # 尺寸说明：iconphoto 给的是 64px 那版，系统自己缩放到任务栏尺寸，
        # 比先缩到 28 再放大清晰。标题栏单独用 28px 那版，直接按原尺寸贴，不缩放。
        if os.path.exists(LOGO_LARGE):
            try:
                big = tk.PhotoImage(file=LOGO_LARGE)
                self.iconphoto(True, big)
                self._icon_ref = big  # 留住引用，否则会被回收，图标变空白
            except Exception:
                pass
        if os.path.exists(ICO_PATH):
            self._apply_win32_icon(ICO_PATH)
            self.after(200, lambda: self._apply_win32_icon(ICO_PATH))
        if os.path.exists(LOGO_SMALL):
            try:
                self._logo_img = tk.PhotoImage(file=LOGO_SMALL)
            except Exception:
                self._logo_img = None

        self.current_filter = "全部"
        self.all_queue_items = []
        self._last_rendered_fingerprint = ""
        self._last_sessions_fingerprint = ""
        self.is_human_sleeping = False
        
        # 自动派发/自动接收控制（防并发与防抖）
        self._flushing_targets = set()
        # CDP 端口缓存。探测一次约几百毫秒，2.5 秒轮询不能每次都扫进程。
        self._cdp_port = None
        self._cdp_port_at = 0.0
        self._last_flush_time = {}
        
        self.setup_ui()
        self.poll_data()

    def _apply_win32_icon(self, ico_path):
        """通过 Win32 LoadImageW + WM_SETICON 显式绑定任务栏大小图标，防止回退成系统默认图标。"""
        try:
            from ctypes import wintypes
            self.update_idletasks()
            hwnd = int(self.wm_frame(), 16)
            if not hwnd:
                return
            user32 = ctypes.windll.user32
            user32.LoadImageW.restype = wintypes.HANDLE
            user32.LoadImageW.argtypes = [
                wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                ctypes.c_int, ctypes.c_int, wintypes.UINT,
            ]
            user32.SendMessageW.restype = ctypes.c_ssize_t
            user32.SendMessageW.argtypes = [
                wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
            ]
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x0010
            WM_SETICON = 0x0080
            ICON_SMALL = 0
            ICON_BIG = 1

            cx_big = user32.GetSystemMetrics(11) or 32
            cy_big = user32.GetSystemMetrics(12) or 32
            cx_sm = user32.GetSystemMetrics(49) or 16
            cy_sm = user32.GetSystemMetrics(50) or 16

            h_big = user32.LoadImageW(None, ico_path, IMAGE_ICON, cx_big, cy_big, LR_LOADFROMFILE)
            h_sm = user32.LoadImageW(None, ico_path, IMAGE_ICON, cx_sm, cy_sm, LR_LOADFROMFILE)
            if h_big:
                user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, h_big)
                self._hicon_big = h_big
            if h_sm:
                user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, h_sm)
                self._hicon_sm = h_sm
        except Exception:
            pass

    def setup_ui(self):
        # 1. 顶部 Header
        header = tk.Frame(self, bg=self.c_bg, padx=24, pady=14)
        header.pack(fill="x")
        
        tbox = tk.Frame(header, bg=self.c_bg)
        tbox.pack(side="left")
        # 标题栏用真实图标，不用 emoji：🕊 在不同字体下渲染差别大，
        # Windows 上常显示成黑白方块。
        if getattr(self, "_logo_img", None) is not None:
            tk.Label(tbox, image=self._logo_img, bg=self.c_bg).pack(side="left", padx=(0, 10))
        tk.Label(tbox, text="PostGull 信鸥", font=(FONT_FAMILY, 16, "bold"), bg=self.c_bg, fg=self.c_blue).pack(side="left")
        
        # 右上角已清空：人类休眠开关、AI 三按钮全部移除。
        # 人类休眠仍可在 registry.json 的 humanSleeping 字段里设，改完下次轮询生效。
        # 软件级休眠改用软件标题旁的活跃色条，那里同样读写 quota。
        self.lbl_sleep_text = None
        self.switch_sleep = None
        self.btn_ai_sw = {}
        
        # 2. 选项卡导航栏
        tab_nav = tk.Frame(self, bg=self.c_bg, padx=24)
        tab_nav.pack(fill="x")
        
        self.btn_tab1 = tk.Button(
            tab_nav, text="协作节点 (6)", font=(FONT_FAMILY, 12, "bold"),
            bg=self.c_card, fg=self.c_blue, relief="flat", padx=20, pady=8,
            highlightbackground=self.c_border, highlightthickness=1, cursor="hand2",
            command=lambda: self.switch_tab(1)
        )
        self.btn_tab1.pack(side="left", padx=(0, 8))
        
        self.btn_tab2 = tk.Button(
            tab_nav, text="信箱暂存区 (0)", font=(FONT_FAMILY, 12, "bold"),
            bg=self.c_bg, fg=self.c_dim, relief="flat", padx=20, pady=8,
            highlightbackground=self.c_border, highlightthickness=1, cursor="hand2",
            command=lambda: self.switch_tab(2)
        )
        self.btn_tab2.pack(side="left")
        
        tk.Frame(self, bg=self.c_border, height=1).pack(fill="x", padx=24, pady=(6, 0))
        
        # 3. 页面容器
        self.page_container = tk.Frame(self, bg=self.c_bg, padx=24, pady=16)
        self.page_container.pack(fill="both", expand=True)
        
        # === Page 1: 协作节点 ===
        self.page1 = tk.Frame(self.page_container, bg=self.c_bg)
        
        self.banner_sleeping = tk.Frame(self.page1, bg="#271d0e", highlightbackground=self.c_yellow, highlightthickness=1, padx=16, pady=8)
        tk.Label(
            self.banner_sleeping, 
            text="🌙 人类休眠模式已激活：所有 AI 对话请自主决策推演，严禁挂起阻塞等待用户反馈！严禁让 GPU/推演进程闲置！", 
            font=(FONT_FAMILY, 10, "bold"), bg="#271d0e", fg=self.c_yellow
        ).pack(side="left")
        
        # 三级树：软件 → 分类 → 槽位。数量由 registry.json 的 layout 决定，不再写死 6 张卡。
        # 外面套滚动容器，槽位多了也放得下。
        # 注意：tree_wrap 的引用要留成 self.tree_wrap。休眠横幅在它前面 pack，
        # 而 tree_frame 嵌在 tree_canvas 里、不是 page1 的直接子控件，
        # 用 before=self.tree_frame 会抛 TclError 并被外层 try 吞掉，横幅弹不出来。
        self.tree_wrap = tk.Frame(self.page1, bg=self.c_bg)
        self.tree_wrap.pack(fill="both", expand=True)
        self.tree_canvas = tk.Canvas(self.tree_wrap, bg=self.c_bg, highlightthickness=0)
        self.tree_scroll = ttk.Scrollbar(self.tree_wrap, orient="vertical", command=self.tree_canvas.yview)
        self.tree_frame = tk.Frame(self.tree_canvas, bg=self.c_bg)
        self.tree_frame.bind(
            "<Configure>",
            lambda e: self.tree_canvas.configure(scrollregion=self.tree_canvas.bbox("all")),
        )
        self.tree_window = self.tree_canvas.create_window((0, 0), window=self.tree_frame, anchor="nw")
        self.tree_canvas.bind(
            "<Configure>",
            lambda e: self.tree_canvas.itemconfig(self.tree_window, width=e.width),
        )
        self.tree_canvas.configure(yscrollcommand=self.tree_scroll.set)
        self.tree_canvas.pack(side="left", fill="both", expand=True)
        self.tree_scroll.pack(side="right", fill="y")
        self.tree_canvas.bind_all("<MouseWheel>", self._on_tree_wheel)
        self._tree_layout_fp = ""
            
        # === Page 2: 信箱暂存区 (300px 筛选栏) ===
        self.page2 = tk.Frame(self.page_container, bg=self.c_bg)
        
        self.filter_bar = tk.Frame(self.page2, bg=self.c_card, highlightbackground=self.c_border, highlightthickness=1, width=300, padx=12, pady=12)
        self.filter_bar.pack(side="left", fill="y", padx=(0, 14))
        self.filter_bar.pack_propagate(False)
        
        tk.Label(self.filter_bar, text="接收方筛选", font=(FONT_FAMILY, 12, "bold"), bg=self.c_card, fg=self.c_dim).pack(anchor="w", pady=(0, 10))
        
        self.filter_rows = {}
        # 筛选项按 layout 动态生成，类别和槽位都是自定义的，不能再写死六个。
        # 首次渲染前 layout 还没读到，先用占位，poll_data 会重建。
        self.rebuild_filters([])

        self.queue_box = tk.Frame(self.page2, bg=self.c_card, highlightbackground=self.c_border, highlightthickness=1, padx=14, pady=12)
        self.queue_box.pack(side="right", fill="both", expand=True)
        
        self.q_canvas = tk.Canvas(self.queue_box, bg=self.c_card, highlightthickness=0)
        self.q_scrollbar = ttk.Scrollbar(self.queue_box, orient="vertical", command=self.q_canvas.yview)
        self.q_scrollable_frame = tk.Frame(self.q_canvas, bg=self.c_card)
        
        self.q_scrollable_frame.bind(
            "<Configure>",
            lambda e: self.q_canvas.configure(scrollregion=self.q_canvas.bbox("all"))
        )
        self.q_canvas_window = self.q_canvas.create_window((0, 0), window=self.q_scrollable_frame, anchor="nw")
        self.q_canvas.bind("<Configure>", lambda e: self.q_canvas.itemconfig(self.q_canvas_window, width=e.width))
        self.q_canvas.configure(yscrollcommand=self.q_scrollbar.set)
        
        self.q_canvas.pack(side="left", fill="both", expand=True)
        self.q_scrollbar.pack(side="right", fill="y")
        
        self.page1.pack(fill="both", expand=True)

        self.lbl_toast = tk.Label(self, text="✓ 提示词已成功复制到系统剪贴板！", font=(FONT_FAMILY, 11, "bold"), bg="#238636", fg="#ffffff", pady=8)
        
        footer = tk.Frame(self, bg=self.c_bg, padx=24, pady=8)
        footer.pack(side="bottom", fill="x")
        self.lbl_footer = tk.Label(footer, text="数据源: registry.json + queue/*.jsonl | 自动无闪烁同步", font=(FONT_FAMILY, 10), bg=self.c_bg, fg="#484f58")
        self.lbl_footer.pack(side="left")

    def on_human_sleep_toggle(self, is_on):
        self.is_human_sleeping = is_on
        if is_on:
            if self.lbl_sleep_text is not None: self.lbl_sleep_text.config(text="🌙 休眠中", fg=self.c_yellow)
            self.banner_sleeping.pack(fill="x", pady=(0, 8), before=self.tree_wrap)
            toast_msg = "🌙 人类休眠模式已开启：已写入 registry.json"
            note = "人类已入睡/休眠。所有 AI 对话自主推进任务，遇到决策点自行权衡选择最优方案推进，严禁闲置等待人类反馈！务必保持 GPU 推演与大任务连续运转。"
        else:
            if self.lbl_sleep_text is not None: self.lbl_sleep_text.config(text="人类在线", fg=self.c_fg)
            self.banner_sleeping.pack_forget()
            toast_msg = "☀️ 人类在线模式已恢复：已更新 registry.json"
            note = "人类已在线。可正常请求用户确认与交互。"
            
        try:
            if os.path.exists(REG_PATH):
                with open(REG_PATH, "r", encoding="utf-8") as f:
                    reg_data = json.load(f)
                reg_data["humanSleeping"] = is_on
                reg_data["humanSleepingSince"] = datetime.now().isoformat() if is_on else None
                reg_data["humanSleepingNote"] = note
                with open(REG_PATH, "w", encoding="utf-8") as f:
                    json.dump(reg_data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
            
        self.copy_text("", toast_msg)

    def refresh_ai_buttons(self, reg_data=None):
        """按 registry.json 的 quota 刷新三个 AI 按钮的显示状态。

        绿点 = 可用，灰点 = 休眠。只读，不写文件。
        """
        if reg_data is None:
            try:
                with open(REG_PATH, "r", encoding="utf-8") as f:
                    reg_data = json.load(f)
            except Exception:
                reg_data = {}
        quota = reg_data.get("quota", {}) if isinstance(reg_data, dict) else {}
        for sw, btn in getattr(self, "btn_ai_sw", {}).items():
            q = quota.get(sw, {})
            avail = q.get("available", True)
            if avail is False:
                until = q.get("exhaustedUntil")
                tip = f"{sw} 休眠中"
                if until:
                    tip += f"，{until[:16]} 恢复"
                btn.config(text=f"{sw} ●", fg=self.c_yellow, bg=self.c_btn)
            else:
                tip = f"{sw} 可用"
                btn.config(text=f"{sw} ●", fg=self.c_green, bg=self.c_btn)
            try:
                btn.configure(command=lambda s=sw: self.toggle_ai_sleep(s))
            except Exception:
                pass
            btn.tooltip = tip

    def toggle_ai_sleep(self, sw):
        """点一下切换某个软件的休眠/可用，直接写 registry.json 的 quota。<sw>。

        available=false 时 exhaustedUntil 置 null，表示等人手动恢复，
        避免 relay 到点自动放行、人在不知情的情况下把消息投出去。
        """
        try:
            with open(REG_PATH, "r", encoding="utf-8") as f:
                reg = json.load(f)
        except Exception as e:
            messagebox.showerror("读取失败", f"读 registry.json 失败: {e}", parent=self)
            return

        q = reg.setdefault("quota", {}).setdefault(sw, {"available": True, "exhaustedUntil": None, "note": ""})
        cur = q.get("available", True)
        new_val = not cur
        if new_val:
            q["available"] = True
            q["exhaustedUntil"] = None
            q["note"] = f"{datetime.now().strftime('%Y-%m-%d %H:%M')} 由面板手动设为可用。"
            msg = f"☀️ {sw} 已设为可用，可正常投递"
        else:
            q["available"] = False
            q["exhaustedUntil"] = None
            q["note"] = f"{datetime.now().strftime('%Y-%m-%d %H:%M')} 由面板手动设为休眠，未设自动恢复，需手动改回。"
            msg = f"🌙 {sw} 已设为休眠，期间消息转存信箱"

        backup = REG_PATH + ".bak_panel_" + datetime.now().strftime("%Y%m%d_%H%M%S")
        try:
            with open(backup, "w", encoding="utf-8") as f:
                json.dump(reg, f, ensure_ascii=False, indent=2)
            with open(REG_PATH, "w", encoding="utf-8") as f:
                json.dump(reg, f, ensure_ascii=False, indent=2)
        except Exception as e:
            messagebox.showerror("写入失败", f"写 registry.json 失败: {e}", parent=self)
            return

        self.refresh_ai_buttons(reg)
        self.lbl_footer.config(text=msg, fg=self.c_green if new_val else self.c_yellow)
        self.copy_text("", msg)
        # 只就地改色条与软件下所有槽位卡的状态点，不重建卡片区。
        # 人反馈过「改一下整个页面都刷新，很混乱」，所以这条路径绝不碰 render_tree。
        self._paint_strip(sw, new_val)
        self._repaint_sw_status(sw)

    def _repaint_sw_status(self, sw):
        """软件休眠/活跃后，就地更新这个软件下所有槽位卡的状态点与文字。

        规则（2026-12-06 人类定义）：
        - 软件休眠 -> 底下所有对话一律显示休眠，不管窗口开没开；
        - 软件活跃 -> 还要看真实可达性，agy 没打开窗口仍是休眠，
          只有 quota 可用且（agy 时）foreground=true 才算真活跃。
        只改已有控件，不重建，避免整页闪。
        """
        quota_ok = not self._quota_sleeping(sw)
        for d in getattr(self, "_slot_status_refs", []):
            if d.get("sw") != sw:
                continue
            real = self._slot_real_state(d.get("s"), sw, quota_ok)
            dot = d.get("dot")
            lbl = d.get("lbl")
            try:
                if dot is not None:
                    dot.config(fg=real["color"])
                if lbl is not None:
                    lbl.config(text=real["text"], fg=real["color"])
            except Exception:
                pass
            d["real"] = real

    def _quota_sleeping(self, sw):
        try:
            with open(REG_PATH, "r", encoding="utf-8") as f:
                q = json.load(f).get("quota", {}).get(sw, {})
        except Exception:
            return False
        if q.get("available", True) is not False:
            return False
        until = q.get("exhaustedUntil")
        if until:
            try:
                if datetime.now().astimezone() >= datetime.fromisoformat(until):
                    return False
            except Exception:
                pass
        return True

    def _slot_real_state(self, s, sw, quota_ok):
        """算一个槽位的真实状态：颜色与文字。

        quota 休眠 -> 一律休眠（覆盖一切）。
        quota 可用 -> 看真实可达：agy 需 foreground=true；其余只要有绑定会话。
        颜色走 self.c_* 别名（面板上早就有的兼容层），主题切换时随之更新。
        """
        if not s:
            return {"color": self.c_dim, "text": " 未绑定", "kind": "empty"}
        if not quota_ok:
            return {"color": self.c_yellow, "text": " 休眠中", "kind": "sleep"}
        if sw == "agy" and s.get("foreground") is not True:
            return {"color": self.c_yellow, "text": " 休眠中", "kind": "sleep"}
        return {"color": self.c_green, "text": "", "kind": "active"}

    def _paint_strip(self, sw, active):
        """把某个软件的活跃色条就地改成绿/黄，不动其它控件。"""
        strip = getattr(self, "_strip_btns", {}).get(sw)
        if strip is None:
            return
        try:
            col = self.c_green if active else self.c_yellow
            strip.config(
                text="  ● 活跃  " if active else "  ● 休眠  ",
                bg=col, activebackground=col, fg="#0d1117", activeforeground="#0d1117",
            )
        except Exception:
            pass

    def switch_tab(self, tab_num):
        if tab_num == 1:
            self.page2.pack_forget()
            self.page1.pack(fill="both", expand=True)
            self.btn_tab1.config(bg=self.c_card, fg=self.c_blue)
            self.btn_tab2.config(bg=self.c_bg, fg=self.c_dim)
        else:
            self.page1.pack_forget()
            self.page2.pack(fill="both", expand=True)
            self.btn_tab2.config(bg=self.c_card, fg=self.c_blue)
            self.btn_tab1.config(bg=self.c_bg, fg=self.c_dim)

    def apply_filter(self, target):
        self.current_filter = target
        for f, obj in self.filter_rows.items():
            is_active = (f == target)
            bg_col = self.c_blue if is_active else self.c_btn
            fg_col = "#ffffff" if is_active else self.c_fg
            obj["frame"].config(bg=bg_col)
            obj["badge"].config(bg=bg_col)
            obj["text"].config(bg=bg_col, fg=fg_col)
        self.render_queue_items(force=True)

    def copy_text(self, text, msg):
        if text:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.update()
        self.lbl_toast.config(text=msg)
        self.lbl_toast.pack(fill="x", side="bottom")
        self.after(2000, lambda: self.lbl_toast.pack_forget())

    def open_detail_dialog(self, item):
        MessageDetailDialog(
            self, item,
            on_rejected_callback=self.handle_reject_message,
            on_deleted_callback=self.handle_delete_message,
        )

    def handle_delete_message(self, item):
        """直接从信箱删掉一条消息，不通知发送方，不写归档。

        与打回的区别：打回是「发错地方了，要让对方知道」，会向发送方发一条说明；
        删除是「这条本来就多余」，静默丢弃。比如重复通知、测试残留。
        """
        token = item.get("token")
        msg_id = item.get("id")
        file_path = item.get("_file_path")

        if not file_path or not os.path.exists(file_path):
            messagebox.showerror("删除失败", f"找不到队列文件：{file_path}", parent=self)
            return

        try:
            with open(file_path, "r", encoding="utf-8") as f:
                lines = f.readlines()

            kept = []
            removed = 0
            for l in lines:
                if not l.strip():
                    continue
                try:
                    d = json.loads(l)
                except Exception:
                    kept.append(l)
                    continue
                # 优先按 token 匹配（唯一），没有 token 再退回 id。
                hit = (token and d.get("token") == token) or (
                    not token and msg_id and d.get("id") == msg_id
                )
                if hit:
                    removed += 1
                else:
                    kept.append(l)

            if removed == 0:
                messagebox.showwarning(
                    "没有找到",
                    f"队列文件里没有匹配的记录，可能已被其他进程取走。\n凭证: {token}",
                    parent=self
                )
                self.scan_queue()
                return

            # 原子写：先写临时文件再替换，避免写一半崩溃留下残缺队列。
            tmp = file_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.writelines(kept)
            os.replace(tmp, file_path)

            self.copy_text("", f"🗑 已删除 {removed} 条，凭证 {token}（未通知发送方）")
        except Exception as err:
            messagebox.showerror("删除失败", f"删除时出错: {err}", parent=self)
            return

        self.scan_queue()

    def handle_reject_message(self, item, reason):
        msg_id = item.get("id")
        f_from = item.get("from", "未知")
        token = item.get("token", "未知")
        summary = item.get("summary", "无摘要")
        file_path = item.get("_file_path")
        
        # 1. 从源队列文件中移除该条目，并归档为 rejected
        try:
            if file_path and os.path.exists(file_path):
                with open(file_path, "r", encoding="utf-8") as f:
                    lines = f.readlines()
                kept = []
                for l in lines:
                    if not l.strip(): continue
                    try:
                        d = json.loads(l)
                        if d.get("id") != msg_id:
                            kept.append(l)
                    except Exception:
                        kept.append(l)
                with open(file_path, "w", encoding="utf-8") as f:
                    f.writelines(kept)
            
            # 追加到 archive.jsonl，标记为 rejected
            archived = dict(item)
            archived.pop("_file_path", None)
            archived["status"] = "rejected"
            archived["rejectedAt"] = datetime.now().isoformat()
            archived["rejectReason"] = reason
            with open(ARCHIVE_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps(archived, ensure_ascii=False) + "\n")
        except Exception as err:
            messagebox.showerror("文件处理失败", f"打回失败: {err}", parent=self)
            return

        # 2. 向发送方自动发送一条打回说明通知
        try:
            # 推测发送方对应的目标
            norm_from = normalize_name(f_from).lower()
            target_to = "dsh"
            if "codex" in norm_from:
                target_to = "codex"
            elif "agy" in norm_from:
                target_to = "agy"
                
            reject_summary = f"打回通知：你发送的消息 [{token}] 已被人类拦截打回。理由：{reason if reason else '无额外说明'}"
            reject_body = (
                f"【消息已被人类从信箱打回】\n\n"
                f"原消息凭证: {token}\n"
                f"原消息摘要: {summary}\n"
                f"打回理由/提示词: {reason if reason else '无额外说明'}\n\n"
                f"该消息已被移出待办队列并归档。请根据打回原因调整发送目标或后续计划。"
            )
            
            # 使用 Node.js relay 机制发回通知
            from base64 import b64encode
            b64 = b64encode(reject_body.encode("utf-8")).decode("ascii")
            
            cmd = [
                "node", RELAY_SCRIPT,
                "--to", target_to,
                "--from", "PostGull 监控面板",
                "--summary", reject_summary[:280]
            ]
            
            subprocess.Popen(
                cmd,
                input=b64.encode("ascii"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            )
            
            self.copy_text("", f"❌ 消息已成功打回，并已向 {f_from} 发出回执！")
        except Exception as e:
            self.copy_text("", f"❌ 消息已打回并归档（回执发送遇到轻微异常: {e}）")

        # 立即重新扫描刷新
        self.scan_queue()

    def find_cdp_port(self):
        """找一个真正可用的 Antigravity CDP 端口。

        只读 DevToolsActivePort 文件不够用，实测三类失效：
          1. 启动时没带 --remote-debugging-port，文件根本不生成；
          2. 带的是 =0，端口随机，文件被删就读不到；
          3. 文件是上次运行留下的，端口早被别的进程占用。
        所以按三条线索依次找，判定标准是 /json/version 返回带 Browser 的 JSON。
        Antigravity 自己的认证服务返回 401，web 服务返回 HTML，都不会命中。
        """
        if self._cdp_port and time.time() - self._cdp_port_at < 5:
            return self._cdp_port

        candidates = []

        port_file = os.path.join(
            os.environ.get("APPDATA", ""), "Antigravity", "DevToolsActivePort"
        )
        try:
            with open(port_file, "r", encoding="utf-8") as f:
                p = int(f.read().strip().split("\n")[0].strip())
            candidates.append(p)
        except Exception:
            pass

        env_port = os.environ.get("POSTGULL_CDP_PORT", "").strip()
        if env_port.isdigit():
            candidates.append(int(env_port))

        for port in candidates:
            if self._is_cdp(port):
                self._cdp_port, self._cdp_port_at = port, time.time()
                return port

        # 扫 Antigravity 进程实际监听的端口
        for port in self._listening_ports_of_antigravity():
            if port in candidates:
                continue
            if self._is_cdp(port, timeout=0.5):
                self._cdp_port, self._cdp_port_at = port, time.time()
                return port

        self._cdp_port = None
        return None

    @staticmethod
    def _is_cdp(port, timeout=0.8):
        """判断某端口是不是 CDP。真正的 CDP 会返回带 Browser 字段的 JSON。"""
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/json/version", timeout=timeout
            ) as resp:
                if resp.status != 200:
                    return False
                data = json.loads(resp.read().decode("utf-8", "ignore"))
            return isinstance(data.get("Browser"), str)
        except Exception:
            return False

    @staticmethod
    def _listening_ports_of_antigravity():
        """取 Antigravity 各进程正在监听的本地端口。取不到返回空列表。"""
        try:
            script = (
                "$pids = (Get-Process -Name 'Antigravity' -ErrorAction SilentlyContinue).Id;"
                "if (-not $pids) { return };"
                "Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue"
                " | Where-Object { $pids -contains $_.OwningProcess }"
                " | Select-Object -ExpandProperty LocalPort -Unique"
            )
            out = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, text=True, timeout=8,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
            ports = []
            for line in (out.stdout or "").splitlines():
                s = line.strip()
                if s.isdigit():
                    n = int(s)
                    if 0 < n < 65536:
                        ports.append(n)
            return list(dict.fromkeys(ports))
        except Exception:
            return []

    def probe_agy_foreground(self):
        """直接问 Antigravity 现在哪个对话真的打开着。

        为什么必须现查：registry.json 里的 foreground 是手工登记时的静态快照，
        没有任何进程会去更新它。面板如果只读注册表，就会永远显示登记那一刻的
        状态（work 一直"前台"、bridge 一直"休眠"），人切了窗口也看不出来。
        CDP 的 /json/list 才是实时真相，代价是一次本地 HTTP，2.5 秒一次可以接受。
        """
        port = self.find_cdp_port()
        if port is None:
            return None  # None 表示查不到，此时退回注册表旧值而不是误判成"全休眠"
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2) as resp:
                pages = json.loads(resp.read().decode("utf-8", "ignore"))
            ids = set()
            for p in pages:
                if p.get("type") == "page" and "/c/" in (p.get("url") or ""):
                    m = re.search(r"/c/([0-9a-fA-F-]{36})", p["url"])
                    if m:
                        ids.add(m.group(1).lower())
            return ids
        except Exception:
            return None

    def poll_data(self):
        reg_data = None
        try:
            if os.path.exists(REG_PATH):
                with open(REG_PATH, "r", encoding="utf-8") as f:
                    reg_data = json.load(f)
                # 用 CDP 实测覆盖注册表里的 foreground，避免显示陈旧快照。
                live = self.probe_agy_foreground()
                if live is not None:
                    for s in reg_data.get("sessions", []):
                        if s.get("software") == "agy" and s.get("id"):
                            s["foreground"] = s["id"].lower() in live
                self.update_sessions(reg_data)
                # AI 休眠按钮跟着 quota 走，外部改了 registry 也能同步
                try:
                    self.refresh_ai_buttons(reg_data)
                except Exception:
                    pass

                ext_sleep = reg_data.get("humanSleeping", False)
                if ext_sleep != self.is_human_sleeping:
                    if self.switch_sleep is not None: self.switch_sleep.set_state(ext_sleep, trigger_callback=False)
                    self.is_human_sleeping = ext_sleep
                    if ext_sleep:
                        if self.lbl_sleep_text is not None: self.lbl_sleep_text.config(text="🌙 休眠中", fg=self.c_yellow)
                        self.banner_sleeping.pack(fill="x", pady=(0, 8), before=self.tree_wrap)
                    else:
                        if self.lbl_sleep_text is not None: self.lbl_sleep_text.config(text="人类在线", fg=self.c_fg)
                        self.banner_sleeping.pack_forget()
        except Exception:
            pass
            
        try:
            self.scan_queue()
        except Exception:
            pass

        # 核心功能：非休眠状态且有积压消息时，自动由 PostGull 启动 receive/flush
        try:
            if reg_data:
                self.check_auto_receive(reg_data)
        except Exception:
            pass
            
        self.after(2500, self.poll_data)

    def check_auto_receive(self, reg_data):
        """自动派发检查：
        如果某个对话当前不处于休眠状态，并且有以他作为收件人的消息积压，
        则自动由 PostGull 启动 receive/flush 将消息投递到该对话。
        """
        if not reg_data:
            return
            
        sessions = reg_data.get("sessions", [])
        quota = reg_data.get("quota", {})
        active_list = [s for s in sessions if s.get("active")]
        
        now = datetime.now().timestamp()
        
        # 统计各分类积压 pending 消息数
        pending_by_target = {}
        for it in self.all_queue_items:
            norm_to = normalize_name(it.get("to", ""))
            pending_by_target[norm_to] = pending_by_target.get(norm_to, 0) + 1

        for s in active_list:
            sw = s.get("software", "").lower()
            cat = s.get("category", "").lower()
            slot = str(s.get("slot") or "").lower()
            # key 必须带槽位，否则 work a 与 work b 会被当成同一个目标，
            # 冷却与并发锁会互相串台（agy bridge 2026-11-30 提醒）。
            key = f"{sw}-{cat}-{slot}"
            norm_target = f"{sw}({cat}#{slot})" if slot else f"{sw}({cat})"

            # 1. 检查是否有发往该目标的待办积压
            count = pending_by_target.get(norm_target, 0)
            if count <= 0:
                continue
                
            # 2. 检查该节点当前是否处于休眠状态
            is_sleeping = False
            if sw == "agy":
                # agy 必须前台窗口打开着才算非休眠
                if s.get("foreground") is not True:
                    is_sleeping = True
            elif sw == "codex":
                q = quota.get("codex", {})
                if q.get("available") is False:
                    until_str = q.get("exhaustedUntil")
                    if until_str:
                        try:
                            until_dt = datetime.fromisoformat(until_str.replace("Z", "+00:00"))
                            if datetime.now(until_dt.tzinfo) < until_dt:
                                is_sleeping = True
                        except Exception:
                            is_sleeping = True
                    else:
                        is_sleeping = True
            elif sw == "dsh":
                q = quota.get("dsh", {})
                if q.get("available") is False:
                    is_sleeping = True
                    
            if is_sleeping:
                continue
                
            # 3. 目标处于非休眠状态且有积压消息，检查防抖与是否已有进行中的 flush 进程
            if key in self._flushing_targets:
                continue
                
            last_t = self._last_flush_time.get(key, 0)
            if now - last_t < 10:  # 至少 10 秒冷却
                continue
                
            # 4. 标记正在执行，启动后台线程
            self._flushing_targets.add(key)
            self._last_flush_time[key] = now
            
            threading.Thread(
                target=self._run_auto_flush_task,
                args=(sw, cat, slot, key, norm_target, count),
                daemon=True
            ).start()

    def _run_auto_flush_task(self, sw, cat, slot, key, norm_target, count):
        print(f"[PostGull 自动接收] 触发自动派发: {norm_target} 处于唤醒状态，正在投递 {count} 条积压消息...")
        self.after(0, lambda: self.lbl_footer.config(
            text=f"⚡ 自动接收: 检测到 {norm_target} 唤醒，正在投递 {count} 条积压消息...",
            fg=self.c_blue
        ))
        
        cmd = ["node", RELAY_SCRIPT, "--flush", sw, "--category", cat]
        if slot:
            cmd += ["--slot", slot]
        # 三种结果要分开报，不能一律当成功：
        #   0 = 真的投出去了（或信箱本来就空）
        #   3 = 对方没开，消息还留在信箱，属正常等待，不是错误
        #   其他 = 投递失败
        # 之前只看 returncode == 0，把「对方没开」也显示成投递成功，
        # 掩盖了自动投递投不出去的真实原因。
        outcome = "failed"
        out_msg = ""
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="ignore",
                timeout=120,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            )
            out_msg = ((res.stdout or "") + (res.stderr or "")).strip()
            if res.returncode == 0:
                outcome = "sent"
            elif res.returncode == 3:
                outcome = "sleeping"
            print(f"[PostGull 自动接收结果] {norm_target} exit={res.returncode} outcome={outcome}\n{out_msg}")
        except Exception as e:
            out_msg = str(e)
            print(f"[PostGull 自动接收异常] {norm_target}: {e}")
        finally:
            self.after(0, lambda: self._on_auto_flush_finished(key, norm_target, outcome, out_msg))

    def _on_auto_flush_finished(self, key, norm_target, outcome, out_msg):
        self._flushing_targets.discard(key)
        self.scan_queue()
        if outcome == "sent":
            self.copy_text("", f"⚡ 自动投递成功：{norm_target} 积压消息已接收！")
            self.lbl_footer.config(
                text=f"✓ 自动投递成功: {norm_target} 积压消息已接收 | 自动派发机制就绪",
                fg=self.c_green
            )
        elif outcome == "sleeping":
            # 对方没开窗口或没带调试端口。消息还在信箱，不是投递失败，
            # 但必须让人看见「为什么没投出去」，否则会以为自动投递坏了。
            first_line = out_msg.splitlines()[0] if out_msg else "目标未激活"
            self.lbl_footer.config(
                text=f"⏸ 未投递: {norm_target} {first_line} | 消息仍在信箱",
                fg="#d29922"
            )
        else:
            first_line = out_msg.splitlines()[0] if out_msg else "未知原因"
            self.lbl_footer.config(
                text=f"✗ 自动投递失败: {norm_target} {first_line}",
                fg=self.c_red
            )

    def rebuild_filters(self, targets):
        """按当前所有队列目标重建筛选栏。targets 是 normalize_name 之后的短标签列表。"""
        want = ["全部"] + [t for t in targets if t and t != "全部"]
        if list(self.filter_rows.keys()) == want:
            return
        for obj in self.filter_rows.values():
            obj["frame"].destroy()
        self.filter_rows = {}
        for f in want:
            row = tk.Frame(self.filter_bar, bg=self.c_btn if f != "全部" else self.c_blue, cursor="hand2", padx=10, pady=8)
            row.pack(fill="x", pady=4)

            lbl_badge = tk.Label(row, text="", font=(FONT_FAMILY, 11, "bold"), bg=row["bg"], fg=self.c_yellow)
            lbl_badge.pack(side="left")

            lbl_text = tk.Label(
                row, text=f, font=(FONT_FAMILY, 11, "bold" if f == "全部" else "normal"),
                bg=row["bg"], fg="#ffffff" if f == "全部" else self.c_fg,
            )
            lbl_text.pack(side="left", padx=(4, 0))

            for w in (row, lbl_badge, lbl_text):
                w.bind("<Button-1>", lambda e, target=f: self.apply_filter(target))

            self.filter_rows[f] = {"frame": row, "badge": lbl_badge, "text": lbl_text}
        if self.current_filter not in self.filter_rows:
            self.current_filter = "全部"

    def _on_tree_wheel(self, event):
        """让滚轮只作用于会话树，别抢别的滚动区。"""
        try:
            self.tree_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        except Exception:
            pass

    # ---------- 三级结构编辑 ----------
    # 所有编辑都走 layout.mjs，面板只负责弹窗收参数，不自己写 registry.json。
    # 这样备份、合法性检查、级联规则只有一处实现，面板和 CLI 行为一致。
    def _run_layout_cmd(self, args, ok_msg):
        if not os.path.exists(LAYOUT_SCRIPT):
            messagebox.showerror("缺少脚本", f"找不到 {LAYOUT_SCRIPT}")
            return False
        try:
            res = subprocess.run(
                ["node", LAYOUT_SCRIPT] + args,
                capture_output=True, text=True, encoding="utf-8", errors="ignore",
                timeout=60,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
            out = ((res.stdout or "") + (res.stderr or "")).strip()
            if res.returncode != 0:
                messagebox.showerror("操作被拒绝", out or "未知错误")
                return False
            self.copy_text("", ok_msg)
            self.lbl_footer.config(text=f"✓ {ok_msg}", fg=self.c_green)
            self._last_sessions_fingerprint = ""  # 强制重画
            self.poll_data()
            return True
        except Exception as e:
            messagebox.showerror("执行失败", str(e))
            return False

    def on_add_category(self, sw):
        name = ask_dark(self, "新增分类", f"在 {sw} 下新增分类，标识只用字母、数字、下划线：")
        if not name:
            return
        name = name.strip().lower()
        if not re.match(r'^[a-z0-9_]{1,20}$', name):
            messagebox.showerror("标识不合法", "只能由字母、数字、下划线组成，最长 20 字符")
            return
        label = ask_dark(self, "分类显示名", "给这个分类起个显示名，可留空：") or ""
        args = ["add-category", sw, name] + ([label.strip()] if label.strip() else [])
        self._run_layout_cmd(args, f"{sw} 新增分类 {name}")

    def on_delete_category(self, sw, cat):
        if not self.confirm_dark(
            "确认删除",
            f"删除 {sw} / {cat}？\n\n"
            "要求：该分类下不能有活跃会话，队列里不能有待投递消息。\n"
            "历史会话条目会改归 archived 并置非活跃，交接链保留。",
        ):
            return
        self._run_layout_cmd(["del-category", sw, cat], f"已删除 {sw}/{cat}")

    def on_rename_category(self, sw, cat, cur_label):
        label = ask_dark(self, "分类改名", "新的显示名：", initial=cur_label)
        if not label:
            return
        self._run_layout_cmd(["rename-category", sw, cat, label.strip()], f"{sw}/{cat} 已改名")

    def on_add_slot(self, sw, cat):
        slot = ask_dark(self, "新增槽位", f"在 {sw} / {cat} 下新增槽位，标识如 a、b、c：")
        if not slot:
            return
        slot = slot.strip().lower()
        if not re.match(r'^[a-z0-9_]{1,20}$', slot):
            messagebox.showerror("标识不合法", "只能由字母、数字、下划线组成，最长 20 字符")
            return
        label = ask_dark(self, "槽位显示名", "显示名，可留空，默认 软件 分类 槽位：") or ""
        args = ["add-slot", sw, cat, slot] + ([label.strip()] if label.strip() else [])
        self._run_layout_cmd(args, f"{sw}/{cat} 新增槽位 {slot}")

    def on_delete_slot(self, sw, cat, slot):
        if not self.confirm_dark(
            "确认删除",
            f"删除 {sw} / {cat} / {slot} ？\n\n"
            "要求：该槽位不能有活跃会话，队列里不能有待投递消息。\n"
            "绑定会话会解绑并置非活跃，历史条目保留。",
        ):
            return
        self._run_layout_cmd(["del-slot", sw, cat, slot], f"已删除槽位 {slot}")

    def on_rename_slot(self, sw, cat, slot, cur_label):
        label = ask_dark(self, "槽位改名", "新的显示名：", initial=cur_label)
        if not label:
            return
        self._run_layout_cmd(["rename-slot", sw, cat, slot, label.strip()], f"槽位 {slot} 已改名")

    def confirm_dark(self, title, text):
        """深色确认框。messagebox.askyesno 是系统白窗，与面板不搭。"""
        dlg = tk.Toplevel(self)
        dlg.title(title)
        dlg.configure(bg=self.c_bg)
        dlg.transient(self)
        dlg.resizable(False, False)
        result = {"ok": False}

        body = tk.Frame(dlg, bg=self.c_bg, padx=20, pady=16)
        body.pack(fill="both", expand=True)
        tk.Label(
            body, text=title, font=(FONT_FAMILY, 12, "bold"),
            bg=self.c_bg, fg=self.c_blue, anchor="w",
        ).pack(fill="x", pady=(0, 8))
        tk.Label(
            body, text=text, font=(FONT_FAMILY, 10), bg=self.c_bg, fg=self.c_fg,
            anchor="w", justify="left", wraplength=440,
        ).pack(fill="x", pady=(0, 16))

        btns = tk.Frame(body, bg=self.c_bg)
        btns.pack(fill="x")

        def close(ok):
            result["ok"] = ok
            dlg.destroy()

        tk.Button(
            btns, text="取消", font=(FONT_FAMILY, 10), bg=self.c_btn, fg=self.c_dim,
            activebackground=self.c_border, activeforeground=self.c_fg,
            relief="flat", highlightbackground=self.c_border, highlightthickness=1,
            padx=16, pady=4, cursor="hand2", command=lambda: close(False),
        ).pack(side="right")
        tk.Button(
            btns, text="确认删除", font=(FONT_FAMILY, 10, "bold"), bg=self.c_btn, fg=self.c_red,
            activebackground=self.c_red, activeforeground="#ffffff",
            relief="flat", highlightbackground=self.c_border, highlightthickness=1,
            padx=20, pady=4, cursor="hand2", command=lambda: close(True),
        ).pack(side="right", padx=(0, 10))

        dlg.update_idletasks()
        w = max(460, dlg.winfo_reqwidth())
        h = dlg.winfo_reqheight()
        px, py = self.winfo_rootx(), self.winfo_rooty()
        dlg.geometry(f"{w}x{h}+{px + max(0, (self.winfo_width() - w) // 2)}+{py + max(0, (self.winfo_height() - h) // 3)}")
        dlg.grab_set()
        self.wait_window(dlg)
        return result["ok"]

    def update_sessions(self, data):
        sessions = data.get("sessions", [])
        quota = data.get("quota", {})
        layout = data.get("layout", {}) or {}
        active_list = [s for s in sessions if s.get("active")]

        # 指纹必须包含所有会影响渲染的字段。之前只算 running，不含 foreground，
        # 结果人切了窗口、foreground 变了，指纹没变就直接 return，卡片永远不重画。
        # 三级改造后 layout 也要进指纹，否则增删分类槽位后不重画。
        fp = json.dumps(
            [
                (s.get("id"), s.get("software"), s.get("category"), s.get("slot"),
                 s.get("running"), s.get("foreground"), s.get("name"))
                for s in active_list
            ],
            sort_keys=True,
        ) + json.dumps(layout, sort_keys=True) + json.dumps(quota, sort_keys=True)
        if fp == self._last_sessions_fingerprint:
            return
        self._last_sessions_fingerprint = fp

        self.render_tree(layout, sessions, quota)

    def render_tree(self, layout, sessions, quota):
        """按 layout 的三级结构重建卡片区：软件标题 → 分类行 → 槽位卡片。

        layout 是骨架。sessions 里存在但 layout 未声明的 (category, slot) 会被自动
        并入渲染，避免「CLI 登记了会话但面板看不见」（agy bridge 2026-11-30 提醒）。
        """
        for w in self.tree_frame.winfo_children():
            w.destroy()
        self.card_refs = []
        # 单行卡片建完后统一回填标题截断长度，见 _apply_title_fit。
        self._title_fixups = []
        # 软件标题旁的活跃色条，记录引用以便局部改色而不重建整页
        self._strip_btns = {}
        # 当前 layout，build_slot_card 要读槽位显示名
        self._cur_layout = layout or {}
        # 槽位卡的状态点/状态文字引用，软件级休眠切换时就地改色用
        self._slot_status_refs = []

        # 先按软件归拢：layout 声明的顺序优先，未声明的按出现顺序追加
        order = ["dsh", "codex", "agy"]
        software_list = [s for s in order if s in layout]
        for sw in layout:
            if sw not in software_list:
                software_list.append(sw)
        for s in sessions:
            sw = (s.get("software") or "").lower()
            if sw and sw not in software_list:
                software_list.append(sw)

        for sw in software_list:
            # 每个软件算一次列宽，同一软件内所有行共用，保证上下对齐。
            cat_w = self._cat_col_width(sessions, layout)
            cats = layout.get(sw) or []
            # 合并未声明的分类与槽位。只并入「有活跃会话」的，否则删掉的槽位
            # 会因为历史条目残留而重新长出空卡片（2026-11-30 实测出现过）。
            declared_cats = {c.get("category") for c in cats}
            for s in sessions:
                if (s.get("software") or "").lower() != sw:
                    continue
                if not s.get("active"):
                    continue
                cat = (s.get("category") or "").lower()
                if not cat or cat in declared_cats:
                    continue
                declared_cats.add(cat)
                cats = list(cats) + [{"category": cat, "label": f"{sw} {cat}", "slots": []}]

            rows = []
            for c in cats:
                cat_name = (c.get("category") or "").lower()
                slots = list(c.get("slots") or [])
                declared_slots = {str(x.get("slot") or "").lower() for x in slots}
                for s in sessions:
                    if (s.get("software") or "").lower() != sw:
                        continue
                    if (s.get("category") or "").lower() != cat_name:
                        continue
                    if not s.get("active"):
                        continue
                    sl = str(s.get("slot") or "").lower()
                    if sl in declared_slots:
                        continue
                    declared_slots.add(sl)
                    slots = slots + [{"slot": sl, "label": sl or f"{sw} {cat_name}"}]
                rows.append((c, cat_name, slots))

            # 整个软件都没内容就跳过，避免空白标题
            if not rows:
                continue

            # 软件标题也走 grid 的同一列宽，保证标题与下方分类名的左边界对齐。
            head = tk.Frame(self.tree_frame, bg=self.c_bg)
            head.pack(fill="x", pady=(14, 4))
            head.grid_columnconfigure(0, minsize=cat_w + 22)
            # 第 1 列吃掉剩余宽度，否则「+ 分类」按钮停在列边界上，不到右边缘，
            # 和下方卡片的右端对不齐。
            head.grid_columnconfigure(1, weight=1)
            tk.Label(
                head, text=sw.upper(), font=(FONT_FAMILY, 13, "bold"),
                bg=self.c_bg, fg=self.c_blue, anchor="w",
            ).grid(row=0, column=0, sticky="w", padx=(12, 0))
            # 活跃开关直接长在软件名牌右边：一长条，绿=活跃、黄=休眠。
            # 点它只改这一个按钮的颜色，不重建整页（重建会让整块卡片闪一下，
            # 人类反馈过「改一下整个页面都刷新，很混乱」）。
            _q = (quota or {}).get(sw, {}) if isinstance(quota, dict) else {}
            _active = _q.get("available", True) is not False
            _strip = tk.Button(
                head, text="  ● 活跃  " if _active else "  ● 休眠  ",
                font=(FONT_FAMILY, 10, "bold"),
                bg=self.c_green if _active else self.c_yellow,
                fg="#0d1117",
                activebackground=self.c_green if _active else self.c_yellow,
                activeforeground="#0d1117",
                relief="flat", bd=0,
                padx=10, pady=1, cursor="hand2",
                command=lambda sw_=sw: self.toggle_ai_sleep(sw_),
            )
            _strip.grid(row=0, column=0, sticky="w", padx=(cat_w + 6, 0))
            self._strip_btns[sw] = _strip
            tk.Button(
                head, text="+ 分类", font=(FONT_FAMILY, 10),
                bg=self.c_btn, fg=self.c_fg, activebackground=self.c_blue, activeforeground="#ffffff",
                relief="flat",
                highlightbackground=self.c_border, highlightthickness=1,
                padx=12, pady=2, cursor="hand2",
                command=lambda sw_=sw: self.on_add_category(sw_),
            ).grid(row=0, column=1, sticky="e", padx=(0, 12))

            # 整个软件里最多的槽位数。列数按它配，所有分类行的卡片右端才能对齐。
            max_len = max((len(sl) for _, _, sl in rows), default=1)

            for c, cat_name, slots in rows:
                # 分类名占最左一列，槽位卡片在右侧横向并排。
                # 用 grid 而不是 pack：pack 下每行卡片宽度各自随内容走，
                # 视觉上参差不齐；grid 能保证列边界上下对齐。
                cat_row = tk.Frame(self.tree_frame, bg=self.c_bg)
                cat_row.pack(fill="x", pady=(6, 0))
                cat_row.grid_columnconfigure(1, weight=1)
                label = c.get("label") or f"{sw} {cat_name}"

                # 左侧列宽按最长分类名算，不再写死 132。
                # 写死会把「dsh bridge」截成「dsh bridg…」，用户当场提过。
                cat_left = tk.Frame(cat_row, bg=self.c_bg, width=cat_w)
                cat_left.grid(row=0, column=0, sticky="nsew", padx=(12, 10))
                cat_left.grid_propagate(False)

                tk.Label(
                    cat_left, text=label, font=(FONT_FAMILY, 11, "bold"),
                    bg=self.c_bg, fg=self.c_dim, anchor="w", justify="left",
                    wraplength=cat_w - 6,
                ).pack(fill="x")

                # 分类的操作按钮竖排在名字下面，不挤占右侧卡片宽度。
                cat_btns = tk.Frame(cat_left, bg=self.c_bg)
                cat_btns.pack(fill="x", pady=(2, 0))
                for txt, cmd, fg in [
                    ("+ 槽位", lambda sw_=sw, cn=cat_name: self.on_add_slot(sw_, cn), self.c_blue),
                    ("改名", lambda sw_=sw, cn=cat_name, lb=label: self.on_rename_category(sw_, cn, lb), self.c_dim),
                    ("删除", lambda sw_=sw, cn=cat_name: self.on_delete_category(sw_, cn), self.c_dim),
                ]:
                    tk.Button(
                        cat_btns, text=txt, font=(FONT_FAMILY, 9),
                        bg=self.c_bg, fg=fg, activebackground=self.c_blue, activeforeground="#ffffff",
                        relief="flat", bd=0,
                        padx=3, pady=0, cursor="hand2", command=cmd,
                    ).pack(side="left", padx=(0, 2))

                # 右侧：槽位卡片纵向排列。多槽位的分类里每张卡都占满整行宽度，
                # 与单槽位分类的卡片同尺寸，只是从上到下排，不缩成半宽。
                slot_row = tk.Frame(cat_row, bg=self.c_bg)
                # 右边距 4 + 卡片自身 8 = 12，与标题行按钮的 padx=(0,12) 一致，
                # 卡片右端和「+ 分类」按钮右端落在同一条竖线上。
                slot_row.grid(row=0, column=1, sticky="nsew", padx=(0, 4))
                slot_row.grid_columnconfigure(0, weight=1)

                for i, sl in enumerate(slots):
                    slot_id = str(sl.get("slot") or "").lower()
                    bound = [
                        s for s in sessions
                        if (s.get("software") or "").lower() == sw
                        and (s.get("category") or "").lower() == cat_name
                        and str(s.get("slot") or "").lower() == slot_id
                    ]
                    act = next((s for s in bound if s.get("active")), None)
                    self.build_slot_card(
                        slot_row, i, sw, cat_name, slot_id, act, quota, bool(slot_id),
                    )

        self.tree_frame.update_idletasks()
        self._apply_title_fit()
        self.tree_frame.update_idletasks()
        self.tree_canvas.configure(scrollregion=self.tree_canvas.bbox("all"))

    def _apply_title_fit(self):
        """标题按剩余空间截断，只在真的放不下时动手。

        单行排布下按钮是固定宽度，名字要让位。做法是先让 Tk 把整行按「全名」摆一次，
        量出除标题外实际占了多少宽度，剩余才是标题预算。不要自己累加 reqwidth 加 padx，
        那样会把 pack 内边距算两遍，导致预算偏小而把好名字截成省略号。
        """
        try:
            f = tkfont.Font(family=FONT_FAMILY, size=9)
        except Exception:
            return
        ELL = "…"
        for label, full, line, card in self._title_fixups:
            try:
                # 用「整行请求宽度 − 标题自身请求宽度」得到其他元素占的固定宽度。
                # 不能用 winfo_x/w info_width：先按全名摆一次时整行会溢出，
                # 那一刻的坐标已经不是正常布局，算出来的预算偏小，
                # 名字会被截成只有一个省略号。reqwidth 不受溢出影响。
                label.config(text=full)
                line.update_idletasks()
                avail = card.winfo_width() - 2 * int(card.cget("padx")) - 2 * int(card.cget("highlightthickness"))
                others = line.winfo_reqwidth() - label.winfo_reqwidth()
                budget = avail - others - 4
                if budget <= 0:
                    label.config(text=ELL)
                    continue
                if f.measure(full) <= budget:
                    continue
                text = full
                while text and f.measure(text + ELL) > budget:
                    text = text[:-1]
                label.config(text=(text + ELL) if text else ELL)
            except Exception:
                continue

    def _cat_col_width(self, sessions, layout):
        """分类列宽度按最长分类名动态算，最小 140 px。

        写死宽度会把长名字截断，也会让短名字浪费横向空间，
        两边都不对齐。用字体测量算实际像素宽。
        """
        names = []
        for sw, cats in (layout or {}).items():
            for c in cats or []:
                names.append(c.get("label") or f"{sw} {c.get('category')}")
        for s in sessions or []:
            if s.get("active"):
                names.append(f"{s.get('software')} {s.get('category')}")
        if not names:
            return CAT_COL_WIDTH
        try:
            f = tkfont.Font(family=FONT_FAMILY, size=11, weight="bold")
            widest = max(f.measure(n) for n in names)
        except Exception:
            widest = max(len(n) for n in names) * 10
        # 留出按钮行与内边距的余量
        return max(CAT_COL_WIDTH, min(widest + 12, 260))

    def build_slot_card(self, parent, row, sw, cat, slot, s, quota, named_slot):
        """一个槽位一张卡，横向堆叠，每张占满整行宽度，卡片内所有元素单行排布。

        用户要求卡片里不要换行，一行放完：状态点、槽位号、会话名、ID 按钮、
        操作按钮全部并排。槽位号放在最前面，因为 --slot a 才是路由锚点。
        """
        card = tk.Frame(parent, bg=self.c_card, highlightbackground=self.c_border, highlightthickness=1, padx=10, pady=3)
        card.grid(row=row, column=0, sticky="ew", padx=(0, 8), pady=2)

        # 单行容器：所有元素都在这一个 Frame 里并排，不再分两行。
        top = tk.Frame(card, bg=self.c_card)
        top.pack(fill="x")

        # 状态点与状态文字单独成变量，登记到 _slot_status_refs，
        # 供软件级休眠/活跃切换时就地改色，不必整页重建。
        # 判定走 _slot_real_state：软件休眠一律黄；软件活跃时 agy 还要看窗口开没开。
        _quota_ok = not self._quota_sleeping(sw)
        real = self._slot_real_state(s, sw, _quota_ok)
        color = real["color"]
        status_text = real["text"]

        dot_lbl = tk.Label(top, text="\u25cf", font=(FONT_FAMILY, 8), bg=self.c_card, fg=color)
        dot_lbl.pack(side="left", padx=(0, 4))

        # 槽位号前置，和命令行 --slot 对齐。
        # 槽位显示名（layout 里的 label）就挂在槽位号后面，排在会话名前面：
        # 之前这里只显示 [b] 与会话名，改名后 registry 的 label 改了、面板却
        # 从头到尾没读过它，所以「改名成功但名字没变」。
        slot_label = ""
        for _c in (self._cur_layout or {}).get(sw, []):
            if (_c.get("category") or "").lower() != (cat or "").lower():
                continue
            for _x in _c.get("slots") or []:
                if str(_x.get("slot") or "").lower() == str(slot or "").lower():
                    slot_label = (_x.get("label") or "").strip()
                    break
        tk.Label(
            top, text=f"[{slot or '默认'}]", font=(FONT_FAMILY, 9, "bold"),
            bg=self.c_card, fg=self.c_blue if named_slot else self.c_dim,
        ).pack(side="left", padx=(0, 5))
        if slot_label:
            tk.Label(
                top, text=slot_label, font=(FONT_FAMILY, 9, "bold"),
                bg=self.c_card, fg=self.c_dim,
            ).pack(side="left", padx=(0, 6))

        sid = (s.get("id") if s else "") or ""

        title = (s.get("name") if s and s.get("name") else None) or (f"{sw} {cat} {slot}" if named_slot else f"{sw} {cat}")
        title_label = tk.Label(
            top, text=title, font=(FONT_FAMILY, 9), bg=self.c_card, fg=self.c_fg, anchor="w",
        )
        title_label.pack(side="left")
        # 单行排布要求所有元素并排，标题就必须能让位。
        # 先按全名放，等整棵树建完再用可用宽度回填截断，避免这里猜宽度。
        self._title_fixups.append((title_label, title, top, card))
        status_lbl = None
        if status_text:
            status_lbl = tk.Label(
                top, text=status_text, font=(FONT_FAMILY, 8),
                bg=self.c_card, fg=color,
            )
            status_lbl.pack(side="left")

        # 登记状态控件引用，软件级休眠切换时就地改，不重建
        self._slot_status_refs.append({
            "sw": sw, "cat": cat, "slot": slot, "s": s,
            "dot": dot_lbl, "lbl": status_lbl, "real": dict(real),
        })

        # ID 按钮接在名字后面，同一行。
        # 单行空间紧张，只显示前 6 位；完整 id 点一下就复制，不必铺满。
        # 字号用 8 而不是 9：200% 缩放下 9 号按钮一个就要 130px 以上，
        # 三个操作按钮加 ID 撑满整行，名字只剩几十像素，会被截成一个省略号。
        short_id = (sid[:4] + "\u2026") if len(sid) > 4 else (sid or "未绑定")
        btn_id = tk.Button(
            top, text=short_id, font=(FONT_FAMILY, 8), bg="#0d1117", fg=self.c_blue,
            activebackground=self.c_blue, activeforeground="#ffffff",
            relief="flat", highlightbackground=self.c_border, highlightthickness=1,
            padx=4, pady=0, cursor="hand2",
        )
        if sid:
            btn_id.config(command=lambda id_val=sid: self.copy_text(id_val, f"✓ 会话 ID [{id_val[:8]}...] 已成功复制！"))
        btn_id.pack(side="left", padx=(6, 3))

        prompt_txt = PROMPTS.get(f"{sw}-{cat}", "")
        if named_slot:
            # 命名槽位要有能分清 a / b 的提示词，否则新会话不知道自己是谁。
            # 路径不写死盘符：面板在开发目录与发布包里都能跑。
            prompt_txt = (
                f"你是 {sw} 的 {cat} 分类下槽位 {slot} 的会话，注册名就叫 {title}。"
                f"请先读 本目录下的 docs/relay-quickstart.md，五分钟读完，"
                f"重点看「投不出去会怎样」那一节：消息投不出去会自动进信箱等你来取，不会丢，也不要重发。"
                f"你的条目在 {sw} / {cat} / {slot} 下。拿到自己的会话 id 后执行 "
                f"postgull receive --to {sw}-{cat}-{slot} 查有无积压，"
                f"再执行 postgull session add --software {sw} --category {cat} --alias {sw}-{cat}-{slot} --id <你的id> 登记自己。"
            )
        btn_new = tk.Button(
            top, text="新建", font=(FONT_FAMILY, 8, "bold"),
            bg=self.c_btn, fg=self.c_fg, activebackground=self.c_blue, activeforeground="#ffffff",
            relief="flat", highlightbackground=self.c_border, highlightthickness=1,
            padx=8, pady=0, cursor="hand2",
            command=lambda p=prompt_txt: self.copy_text(p, "✓ 新对话替换提示词已成功复制！"),
        )
        btn_new.pack(side="left", padx=(0, 4))

        if named_slot:
            tk.Button(
                top, text="改名", font=(FONT_FAMILY, 8), bg=self.c_btn, fg=self.c_dim,
                activebackground=self.c_blue, activeforeground="#ffffff",
                relief="flat", highlightbackground=self.c_border, highlightthickness=1,
                padx=6, pady=0, cursor="hand2",
                command=lambda sw_=sw, cn=cat, sl=slot, lb=title: self.on_rename_slot(sw_, cn, sl, lb),
            ).pack(side="left", padx=(0, 4))
            tk.Button(
                top, text="删除", font=(FONT_FAMILY, 8), bg=self.c_btn, fg=self.c_red,
                activebackground=self.c_red, activeforeground="#ffffff",
                relief="flat", highlightbackground=self.c_border, highlightthickness=1,
                padx=6, pady=0, cursor="hand2",
                command=lambda sw_=sw, cn=cat, sl=slot: self.on_delete_slot(sw_, cn, sl),
            ).pack(side="left")

    def scan_queue(self):
        items = []
        seen_targets = []

        if os.path.exists(QUEUE_DIR):
            for file_path in glob.glob(os.path.join(QUEUE_DIR, "*.jsonl")):
                if os.path.basename(file_path) == "archive.jsonl":
                    continue
                try:
                    with open(file_path, "r", encoding="utf-8") as f:
                        for line in f:
                            l = line.strip()
                            if not l: continue
                            try:
                                d = json.loads(l)
                                if d.get("status") == "pending":
                                    d["_file_path"] = file_path
                                    items.append(d)
                                    nt = normalize_name(d.get("to", ""))
                                    if nt not in seen_targets:
                                        seen_targets.append(nt)
                            except Exception:
                                pass
                except Exception:
                    pass

        # 筛选项按实际出现的队列目标动态生成，类别与槽位都是自定义的。
        self.rebuild_filters(seen_targets)

        counts = {"全部": 0}
        for f in self.filter_rows.keys():
            counts[f] = 0
        for d in items:
            counts["全部"] += 1
            nt = normalize_name(d.get("to", ""))
            if nt in counts:
                counts[nt] += 1

        self.all_queue_items = items
        self.btn_tab2.config(text=f"信箱暂存区 ({len(items)})")
        for f, obj in self.filter_rows.items():
            c = counts.get(f, 0)
            if c > 0:
                obj["badge"].config(text=f"({c}) ")
            else:
                obj["badge"].config(text="")
                
        self.render_queue_items(force=False)

    def render_queue_items(self, force=False):
        fp = self.current_filter + "|" + json.dumps([it.get("id") for it in self.all_queue_items])
        if not force and fp == self._last_rendered_fingerprint:
            return
        self._last_rendered_fingerprint = fp

        for widget in self.q_scrollable_frame.winfo_children():
            widget.destroy()
            
        filtered = []
        for it in self.all_queue_items:
            norm_to = normalize_name(it.get("to", ""))
            if self.current_filter == "全部" or norm_to == self.current_filter:
                filtered.append(it)
                
        if not filtered:
            msg = "✅ 当前筛选分类下无排队暂存消息" if self.current_filter != "全部" else "✅ 信箱已清空，所有节点暂存队列畅通"
            lbl_empty = tk.Label(self.q_scrollable_frame, text=msg, font=(FONT_FAMILY, 11), bg=self.c_card, fg="#484f58", pady=40)
            lbl_empty.pack(fill="x")
            return

        for item in filtered:
            f_from = normalize_name(item.get("from", "未知"))
            f_to = normalize_name(item.get("to", "未知"))
            f_time = item.get("createdAt", "")
            try:
                dt = datetime.fromisoformat(f_time.replace("Z", "+00:00"))
                time_str = dt.astimezone().strftime("%m-%d %H:%M:%S")
            except Exception:
                time_str = f_time[:19].replace("T", " ")
                
            summary = item.get("summary", "(无摘要)")
            reason = item.get("sleepReason", "")
            
            box = tk.Frame(self.q_scrollable_frame, bg="#0d1117", highlightbackground=self.c_border, highlightthickness=1, padx=14, pady=10)
            box.pack(fill="x", pady=6)
            
            # 第一行：路由 + 详情按钮 + 时间
            h_row = tk.Frame(box, bg="#0d1117")
            h_row.pack(fill="x")
            
            route_lbl = tk.Label(h_row, text=f"{f_from}  ➔  {f_to}", font=(FONT_FAMILY, 11, "bold"), bg="#0d1117", fg=self.c_blue)
            route_lbl.pack(side="left")
            
            # 详情与处置按钮
            btn_detail = tk.Button(
                h_row, text="🔍 详情与处置", font=(FONT_FAMILY, 9, "bold"),
                bg=self.c_btn, fg=self.c_fg, activebackground=self.c_blue, activeforeground="#ffffff",
                relief="flat", highlightbackground=self.c_border, highlightthickness=1,
                padx=8, pady=1, cursor="hand2",
                command=lambda it=item: self.open_detail_dialog(it)
            )
            btn_detail.pack(side="left", padx=(14, 0))
            
            time_lbl = tk.Label(h_row, text=time_str, font=(FONT_FAMILY, 10), bg="#0d1117", fg=self.c_dim)
            time_lbl.pack(side="right")
            
            # 休眠暂存原因
            if reason:
                r_lbl = tk.Label(box, text=f"⏸️ 暂存原因: {reason}", font=(FONT_FAMILY, 10), bg="#0d1117", fg=self.c_yellow, anchor="w")
                r_lbl.pack(fill="x", pady=(3, 0))
                
            # 摘要
            s_lbl = tk.Label(box, text=summary, font=(FONT_FAMILY, 10), bg="#0d1117", fg=self.c_fg, justify="left", wraplength=620, anchor="w")
            s_lbl.pack(fill="x", pady=(4, 0))

if __name__ == "__main__":
    app = BridgeMonitorApp()
    app.mainloop()
