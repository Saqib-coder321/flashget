import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import threading
import os
import sys
import json
import time
import requests
from urllib.parse import urlparse, unquote
from pathlib import Path
import hashlib
import re

# ── yt-dlp optional import ────────────────────────────────────────────────────
try:
    import yt_dlp
    HAS_YTDLP = True
except ImportError:
    HAS_YTDLP = False

# ── Streaming site patterns (use yt-dlp for these) ───────────────────────────
STREAMING_PATTERNS = [
    r"youtube\.com/watch", r"youtu\.be/",
    r"vimeo\.com/", r"dailymotion\.com/",
    r"twitch\.tv/", r"twitter\.com/.*video",
    r"x\.com/.*video", r"instagram\.com/",
    r"tiktok\.com/", r"facebook\.com/.*video",
    r"reddit\.com/.*v\.redd\.it", r"v\.redd\.it",
]

def is_streaming_url(url):
    return any(re.search(p, url, re.IGNORECASE) for p in STREAMING_PATTERNS)

# ── Colours ──────────────────────────────────────────────────────────────────
BG        = "#080808"
BG2       = "#0f0f0f"
BG3       = "#161616"
BG4       = "#1c1c1c"
GREEN     = "#00e676"
GREEN2    = "#00c853"
GREEN_DK  = "#003319"
GREEN_BDR = "#1e3a2a"
TEXT      = "#e0e0e0"
TEXT2     = "#888888"
TEXT3     = "#444444"
RED       = "#ff5252"
YELLOW    = "#ffd740"

STATE_FILE = os.path.join(os.path.expanduser("~"), ".flashget_state.json")
CHUNK      = 1024 * 64   # 64 KB chunks


# ─────────────────────────────────────────────────────────────────────────────
# Download task
# ─────────────────────────────────────────────────────────────────────────────
class DownloadTask:
    def __init__(self, url, dest_dir, filename=None):
        self.url       = url
        self.dest_dir  = dest_dir
        self.filename  = filename or self._guess_name(url)
        self.filepath  = os.path.join(dest_dir, self.filename)
        self.total     = 0
        self.downloaded = 0
        self.speed     = 0
        self.status    = "queued"   # queued | downloading | paused | done | error
        self.error_msg = ""
        self._pause_evt   = threading.Event()
        self._cancel_flag = False
        self._thread   = None
        self._id       = hashlib.md5(url.encode()).hexdigest()[:8]

    def _guess_name(self, url):
        path = unquote(urlparse(url).path)
        name = os.path.basename(path) or "download"
        if "." not in name:
            name += ".bin"
        return name

    # resume-capable download
    def start(self, on_progress, on_done):
        self._pause_evt.set()
        self._cancel_flag = False
        self.status = "downloading"
        self._thread = threading.Thread(
            target=self._run, args=(on_progress, on_done), daemon=True)
        self._thread.start()

    def pause(self):
        self._pause_evt.clear()
        self.status = "paused"

    def resume(self):
        self._pause_evt.set()
        self.status = "downloading"

    def cancel(self):
        self._cancel_flag = True
        self._pause_evt.set()
        self.status = "error"
        self.error_msg = "Cancelled"

    def _run(self, on_progress, on_done):
        try:
            if is_streaming_url(self.url) and HAS_YTDLP:
                self._run_ytdlp(on_progress, on_done)
            else:
                self._run_http(on_progress, on_done)
        except Exception as e:
            if not self._cancel_flag:
                self.status    = "error"
                self.error_msg = str(e)
                on_done(self)

    def _run_ytdlp(self, on_progress, on_done):
        """Download YouTube/streaming URLs via yt-dlp."""
        def hook(d):
            if self._cancel_flag:
                raise Exception("Cancelled")
            self._pause_evt.wait()
            if d["status"] == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate", 0)
                downloaded = d.get("downloaded_bytes", 0)
                speed = d.get("speed", 0) or 0
                if total:
                    self.total = total
                self.downloaded = downloaded
                self.speed = speed
                self.filename = d.get("filename", self.filename)
                on_progress(self)
            elif d["status"] == "finished":
                self.downloaded = self.total
                self.speed = 0
                on_progress(self)

        ydl_opts = {
            "format": "bestvideo+bestaudio/best",
            "outtmpl": os.path.join(self.dest_dir, "%(title)s.%(ext)s"),
            "merge_output_format": "mp4",
            "progress_hooks": [hook],
            "quiet": True,
            "noplaylist": True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(self.url, download=True)
            self.filename = ydl.prepare_filename(info).replace(".webm",".mp4").replace(".mkv",".mp4")
            self.filename = os.path.basename(self.filename)

        if not self._cancel_flag:
            self.status = "done"
            self.speed  = 0
            on_done(self)

    def _run_http(self, on_progress, on_done):
        """Standard HTTP download with resume support."""
        headers = {}
        if os.path.exists(self.filepath):
            done = os.path.getsize(self.filepath)
            if done > 0:
                headers["Range"] = f"bytes={done}-"
                self.downloaded = done

        resp = requests.get(self.url, headers=headers,
                            stream=True, timeout=30)
        resp.raise_for_status()

        cl = resp.headers.get("Content-Length")
        if cl:
            self.total = int(cl) + self.downloaded

        mode = "ab" if self.downloaded > 0 else "wb"
        t0 = time.time()
        chunk_bytes = 0

        with open(self.filepath, mode) as f:
            for chunk in resp.iter_content(chunk_size=CHUNK):
                if self._cancel_flag:
                    return
                self._pause_evt.wait()
                if self._cancel_flag:
                    return
                if chunk:
                    f.write(chunk)
                    self.downloaded += len(chunk)
                    chunk_bytes    += len(chunk)
                    elapsed = time.time() - t0
                    if elapsed >= 0.5:
                        self.speed = chunk_bytes / elapsed
                        chunk_bytes = 0
                        t0 = time.time()
                    on_progress(self)

        self.status = "done"
        self.speed  = 0
        on_done(self)

    def to_dict(self):
        return {
            "url": self.url, "dest_dir": self.dest_dir,
            "filename": self.filename, "total": self.total,
            "downloaded": self.downloaded, "status": self.status,
        }

    @classmethod
    def from_dict(cls, d):
        t = cls(d["url"], d["dest_dir"], d["filename"])
        t.total = d["total"]; t.downloaded = d["downloaded"]
        t.status = "paused" if d["status"] == "downloading" else d["status"]
        return t


# ─────────────────────────────────────────────────────────────────────────────
# Main App
# ─────────────────────────────────────────────────────────────────────────────
class FlashGet(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("FlashGet Downloader")
        self.geometry("900x640")
        self.minsize(760, 500)
        self.configure(bg=BG)

        self.default_dir = tk.StringVar(value=str(Path.home() / "Downloads"))
        self.tasks: dict[str, DownloadTask] = {}
        self.rows:  dict[str, dict]         = {}
        self._tab  = "active"

        self._load_state()
        self._build_ui()
        self._refresh_table()
        self._start_socket_server()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ── UI ────────────────────────────────────────────────────────────────
    def _build_ui(self):
        # Sidebar
        side = tk.Frame(self, bg=BG2, width=180)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)

        tk.Label(side, text="⬇ FLASHGET", fg=GREEN, bg=BG2,
                 font=("Courier New", 13, "bold"), pady=22).pack()
        tk.Frame(side, bg=GREEN_BDR, height=1).pack(fill="x")

        for label, tab in [("Active", "active"), ("History", "history"), ("Settings", "settings")]:
            b = tk.Button(side, text=label, command=lambda t=tab: self._switch_tab(t),
                          bg=BG2, fg=TEXT2, relief="flat",
                          font=("Courier New", 10), anchor="w",
                          padx=20, pady=10, cursor="hand2",
                          activebackground=GREEN_DK, activeforeground=GREEN)
            b.pack(fill="x")
            b.bind("<Enter>", lambda e, btn=b: btn.config(fg=GREEN))
            b.bind("<Leave>", lambda e, btn=b: btn.config(fg=TEXT2))

        tk.Frame(side, bg=BG2).pack(fill="y", expand=True)
        tk.Label(side, text="v1.0.0", fg=TEXT3, bg=BG2,
                 font=("Courier New", 8), pady=10).pack()

        # Main area
        main = tk.Frame(self, bg=BG)
        main.pack(side="left", fill="both", expand=True)

        # Top bar
        top = tk.Frame(main, bg=BG3, pady=12, padx=20)
        top.pack(fill="x")

        self._url_var = tk.StringVar()
        url_wrap = tk.Frame(top, bg=BG4, highlightbackground=GREEN_BDR,
                            highlightthickness=1)
        url_wrap.pack(side="left", fill="x", expand=True)
        tk.Entry(url_wrap, textvariable=self._url_var, bg=BG4, fg=TEXT,
                 insertbackground=GREEN, relief="flat",
                 font=("Courier New", 10), bd=8,
                 width=40).pack(fill="x")

        tk.Button(top, text="+ ADD", command=self._add_from_url,
                  bg=GREEN, fg=BG, relief="flat",
                  font=("Courier New", 10, "bold"), bd=0,
                  padx=16, pady=6, cursor="hand2",
                  activebackground=GREEN2).pack(side="left", padx=(8,0))

        # Content frame
        self._content = tk.Frame(main, bg=BG)
        self._content.pack(fill="both", expand=True, padx=0, pady=0)

        self._build_active_tab()
        self._build_history_tab()
        self._build_settings_tab()
        self._switch_tab("active")

    def _build_active_tab(self):
        self._active_frame = tk.Frame(self._content, bg=BG)
        # Column headers
        hdr = tk.Frame(self._active_frame, bg=BG3, pady=8)
        hdr.pack(fill="x", padx=16, pady=(16,0))
        for txt, w in [("Filename", 260), ("Size", 90), ("Speed", 90),
                       ("Progress", 160), ("Status", 90), ("Actions", 100)]:
            tk.Label(hdr, text=txt.upper(), bg=BG3, fg=TEXT3,
                     font=("Courier New", 8, "bold"),
                     width=w//8, anchor="w").pack(side="left", padx=4)

        # Scrollable list
        canvas_wrap = tk.Frame(self._active_frame, bg=BG)
        canvas_wrap.pack(fill="both", expand=True, padx=16, pady=8)

        self._canvas = tk.Canvas(canvas_wrap, bg=BG, highlightthickness=0)
        scrollbar = tk.Scrollbar(canvas_wrap, orient="vertical",
                                 command=self._canvas.yview)
        self._list_frame = tk.Frame(self._canvas, bg=BG)
        self._list_frame.bind("<Configure>",
            lambda e: self._canvas.configure(
                scrollregion=self._canvas.bbox("all")))
        self._canvas.create_window((0,0), window=self._list_frame, anchor="nw")
        self._canvas.configure(yscrollcommand=scrollbar.set)
        self._canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

    def _build_history_tab(self):
        self._history_frame = tk.Frame(self._content, bg=BG)
        tk.Label(self._history_frame, text="COMPLETED DOWNLOADS",
                 fg=GREEN2, bg=BG, font=("Courier New", 10, "bold"),
                 pady=20).pack()
        tk.Frame(self._history_frame, bg=GREEN_BDR, height=1).pack(fill="x", padx=20)

        self._hist_list = tk.Frame(self._history_frame, bg=BG)
        self._hist_list.pack(fill="both", expand=True, padx=20, pady=10)

    def _build_settings_tab(self):
        self._settings_frame = tk.Frame(self._content, bg=BG, padx=40, pady=30)

        tk.Label(self._settings_frame, text="DEFAULT DOWNLOAD DIRECTORY",
                 fg=GREEN2, bg=BG, font=("Courier New", 9, "bold"),
                 anchor="w").pack(fill="x")
        dir_row = tk.Frame(self._settings_frame, bg=BG)
        dir_row.pack(fill="x", pady=(6,20))
        wrap = tk.Frame(dir_row, bg=BG4, highlightbackground=GREEN_BDR,
                        highlightthickness=1)
        wrap.pack(side="left", fill="x", expand=True)
        tk.Entry(wrap, textvariable=self.default_dir, bg=BG4, fg=TEXT,
                 insertbackground=GREEN, relief="flat",
                 font=("Courier New", 10), bd=8).pack(fill="x")
        tk.Button(dir_row, text="Browse", command=self._browse_dir,
                  bg=BG4, fg=GREEN, relief="flat",
                  font=("Courier New", 9), bd=0,
                  highlightbackground=GREEN_BDR, highlightthickness=1,
                  padx=10, pady=6, cursor="hand2").pack(side="left", padx=(8,0))

        tk.Label(self._settings_frame,
                 text="CHROME EXTENSION — one-time setup",
                 fg=GREEN2, bg=BG, font=("Courier New", 9, "bold"),
                 anchor="w").pack(fill="x", pady=(10,6))
        steps = [
            "1. Open Chrome → chrome://extensions",
            "2. Enable 'Developer mode' (top right toggle)",
            "3. Click 'Load unpacked'",
            "4. Select the 'extension' folder next to this app",
            "5. Done! The FlashGet icon appears in your toolbar.",
        ]
        for s in steps:
            tk.Label(self._settings_frame, text=s, fg=TEXT2, bg=BG,
                     font=("Courier New", 9), anchor="w").pack(fill="x", pady=1)

    def _switch_tab(self, tab):
        self._tab = tab
        for f in [self._active_frame, self._history_frame, self._settings_frame]:
            f.pack_forget()
        if tab == "active":
            self._active_frame.pack(fill="both", expand=True)
            self._refresh_table()
        elif tab == "history":
            self._history_frame.pack(fill="both", expand=True)
            self._refresh_history()
        else:
            self._settings_frame.pack(fill="both", expand=True)

    # ── Row rendering ─────────────────────────────────────────────────────
    def _refresh_table(self):
        for w in self._list_frame.winfo_children():
            w.destroy()
        self.rows.clear()
        active = {k: v for k, v in self.tasks.items()
                  if v.status != "done"}
        for tid, task in active.items():
            self._add_row(task)

    def _add_row(self, task):
        row = tk.Frame(self._list_frame, bg=BG3,
                       highlightbackground=GREEN_BDR, highlightthickness=1)
        row.pack(fill="x", pady=3)

        name_lbl = tk.Label(row, text=task.filename[:32], bg=BG3, fg=TEXT,
                            font=("Courier New", 9), anchor="w", width=30)
        name_lbl.pack(side="left", padx=(10,4), pady=8)

        size_lbl = tk.Label(row, text="—", bg=BG3, fg=TEXT2,
                            font=("Courier New", 9), width=10)
        size_lbl.pack(side="left", padx=4)

        spd_lbl = tk.Label(row, text="—", bg=BG3, fg=GREEN,
                           font=("Courier New", 9), width=10)
        spd_lbl.pack(side="left", padx=4)

        # progress bar
        prog_bg = tk.Frame(row, bg=BG4, width=150, height=6,
                           highlightbackground=GREEN_BDR, highlightthickness=1)
        prog_bg.pack(side="left", padx=6)
        prog_bg.pack_propagate(False)
        prog_fill = tk.Frame(prog_bg, bg=GREEN, width=0)
        prog_fill.place(x=0, y=0, relheight=1)

        pct_lbl = tk.Label(row, text="0%", bg=BG3, fg=TEXT2,
                           font=("Courier New", 8), width=5)
        pct_lbl.pack(side="left")

        st_lbl = tk.Label(row, text=task.status.upper(), bg=BG3,
                          fg=self._status_color(task.status),
                          font=("Courier New", 8, "bold"), width=10)
        st_lbl.pack(side="left", padx=4)

        # action buttons
        act = tk.Frame(row, bg=BG3)
        act.pack(side="left", padx=6)

        pause_btn = tk.Button(act, text="⏸", command=lambda t=task: self._pause(t),
                              bg=BG3, fg=YELLOW, relief="flat",
                              font=("Courier New", 11), bd=0, cursor="hand2")
        pause_btn.pack(side="left")

        resume_btn = tk.Button(act, text="▶", command=lambda t=task: self._resume(t),
                               bg=BG3, fg=GREEN, relief="flat",
                               font=("Courier New", 11), bd=0, cursor="hand2")
        resume_btn.pack(side="left")

        cancel_btn = tk.Button(act, text="✕", command=lambda t=task: self._cancel(t),
                               bg=BG3, fg=RED, relief="flat",
                               font=("Courier New", 11), bd=0, cursor="hand2")
        cancel_btn.pack(side="left")

        self.rows[task._id] = {
            "row": row, "size": size_lbl, "speed": spd_lbl,
            "prog_bg": prog_bg, "prog_fill": prog_fill,
            "pct": pct_lbl, "status": st_lbl,
        }

    def _status_color(self, s):
        return {
            "downloading": GREEN, "paused": YELLOW,
            "done": GREEN2, "error": RED, "queued": TEXT2,
        }.get(s, TEXT2)

    def _refresh_history(self):
        for w in self._hist_list.winfo_children():
            w.destroy()
        done = [t for t in self.tasks.values() if t.status == "done"]
        if not done:
            tk.Label(self._hist_list, text="No completed downloads yet.",
                     fg=TEXT3, bg=BG, font=("Courier New", 10)).pack(pady=30)
            return
        for task in done:
            r = tk.Frame(self._hist_list, bg=BG3,
                         highlightbackground=GREEN_BDR, highlightthickness=1)
            r.pack(fill="x", pady=3)
            tk.Label(r, text=task.filename, fg=TEXT, bg=BG3,
                     font=("Courier New", 9), anchor="w").pack(side="left", padx=10, pady=8)
            tk.Label(r, text=self._fmt_size(task.total), fg=TEXT2, bg=BG3,
                     font=("Courier New", 9)).pack(side="left", padx=10)
            tk.Label(r, text="✔ DONE", fg=GREEN2, bg=BG3,
                     font=("Courier New", 8, "bold")).pack(side="right", padx=10)
            tk.Button(r, text="Open folder",
                      command=lambda p=task.dest_dir: os.startfile(p),
                      bg=BG3, fg=GREEN, relief="flat",
                      font=("Courier New", 8), cursor="hand2").pack(side="right", padx=4)

    # ── Progress update ───────────────────────────────────────────────────
    def _on_progress(self, task):
        self.after(0, lambda: self._update_row(task))

    def _on_done(self, task):
        self.after(0, lambda: self._finish_row(task))
        self._save_state()

    def _update_row(self, task):
        if task._id not in self.rows:
            return
        r = self.rows[task._id]
        pct = (task.downloaded / task.total * 100) if task.total else 0
        r["size"].config(text=self._fmt_size(task.total))
        r["speed"].config(text=self._fmt_speed(task.speed))
        r["pct"].config(text=f"{pct:.0f}%")
        r["status"].config(text=task.status.upper(),
                           fg=self._status_color(task.status))
        total_w = r["prog_bg"].winfo_width()
        r["prog_fill"].place(width=int(total_w * pct / 100))

    def _finish_row(self, task):
        self._update_row(task)
        if task.status == "done":
            self._refresh_table()
            self._refresh_history()

    # ── Actions ───────────────────────────────────────────────────────────
    def _add_from_url(self):
        url = self._url_var.get().strip()
        if not url:
            messagebox.showwarning("No URL", "Paste a URL first.")
            return
        self._url_var.set("")
        self._add_download(url)

    def _add_download(self, url):
        task = DownloadTask(url, self.default_dir.get())
        self.tasks[task._id] = task
        self._add_row(task)
        task.start(self._on_progress, self._on_done)
        self._save_state()

    def _pause(self, task):
        task.pause()
        self._update_row(task)

    def _resume(self, task):
        if task.status == "paused":
            task.resume()
        elif task.status in ("error", "queued"):
            task.start(self._on_progress, self._on_done)
        self._update_row(task)

    def _cancel(self, task):
        task.cancel()
        self.tasks.pop(task._id, None)
        self._refresh_table()
        self._save_state()

    def _browse_dir(self):
        d = filedialog.askdirectory(initialdir=self.default_dir.get())
        if d:
            self.default_dir.set(d)

    # ── Helpers ───────────────────────────────────────────────────────────
    @staticmethod
    def _fmt_size(n):
        if not n: return "—"
        for u in ["B","KB","MB","GB"]:
            if n < 1024: return f"{n:.1f} {u}"
            n /= 1024
        return f"{n:.1f} TB"

    @staticmethod
    def _fmt_speed(s):
        if not s: return "—"
        return FlashGet._fmt_size(s) + "/s"

    # ── Persistence ───────────────────────────────────────────────────────
    def _save_state(self):
        data = {tid: t.to_dict() for tid, t in self.tasks.items()}
        with open(STATE_FILE, "w") as f:
            json.dump(data, f, indent=2)

    def _load_state(self):
        if not os.path.exists(STATE_FILE):
            return
        try:
            with open(STATE_FILE) as f:
                data = json.load(f)
            for tid, d in data.items():
                t = DownloadTask.from_dict(d)
                self.tasks[tid] = t
        except Exception:
            pass

    # ── Socket server (receives URLs from Chrome extension) ───────────────
    def _start_socket_server(self):
        import socket
        def serve():
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    s.bind(("127.0.0.1", 59876))
                    s.listen(5)
                    while True:
                        try:
                            conn, _ = s.accept()
                            with conn:
                                data = conn.recv(4096).decode()
                                try:
                                    payload = json.loads(data)
                                    url = payload.get("url","")
                                    if url:
                                        self.after(0, lambda u=url: self._add_download(u))
                                except Exception:
                                    pass
                        except Exception:
                            pass
                except Exception:
                    pass
        threading.Thread(target=serve, daemon=True).start()

    def _on_close(self):
        self._save_state()
        self.destroy()


# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    app = FlashGet()
    app.mainloop()
