#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
برنامج بث الفيديو عبر UDP (ffmpeg + yt-dlp) - واجهة tkinter عادية سريعة (سوداء)

أربع صفحات، وفي كل صفحة يمكنك إضافة أي عدد من القنوات/الروابط/القوائم من القائمة المنسدلة:
  1) بث الشاشة (gdigrab على ويندوز / x11grab على لينكس، أو التقاط نافذة محددة فقط على ويندوز عبر PrintWindow مع دعم النوافذ المصغّرة)
  2) بث رابط (يوتيوب وغيره عبر yt-dlp، أو أي رابط HLS/RTMP/HTTP مباشرة)
  3) قائمة تشغيل متتابعة من ملفات الفيديو
  4) تشويش قناة: قراءة كرت التقاط HDMI-USB أو ملف فيديو عبر OpenCV + EasyOCR لتمويه النصوص المحددة

المتطلبات: Python 3.8+  و ffmpeg و yt-dlp   (لا يحتاج أي مكتبة واجهة إضافية - tkinter مدمجة مع بايثون)
وصفحة التشويش تحتاج أيضاً:  pip install opencv-python easyocr
التشغيل:   python udp_streamer.py   (أو python udp_streamer.py --autostart للتشغيل التلقائي مع ويندوز)
المشاهدة:  VLC -> Open Network Stream ->  udp://@224.2.2.2:1025
ملاحظة:    يُحفظ settings.json تلقائياً وتُستأنف القنوات التي كانت تعمل عند إعادة فتح البرنامج،
           ويمكن تفعيل تشغيل البرنامج تلقائياً مع ويندوز من قائمة «التشغيل» في أعلى النافذة.
"""

import os
import re
import sys
import shlex
import queue
import random
import shutil
import tempfile
import threading
import time
import io
import json
import math
import string
import importlib.util
import subprocess
from types import SimpleNamespace
import tkinter as tk
from tkinter import filedialog

import tkinter.font as tkfont

IS_WIN = os.name == "nt"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WIN else 0
# أولوية أعلى قليلاً لعمليات ffmpeg حتى لا يتأثر البث بانشغال الواجهة (ويندوز فقط)
PROC_FLAGS = NO_WINDOW | (getattr(subprocess, "ABOVE_NORMAL_PRIORITY_CLASS", 0) if IS_WIN else 0)
# روابط يتعامل معها ffmpeg مباشرة (لا تحتاج yt-dlp)
NATIVE_RE = re.compile(r"^(rtmps?|rtsp|udp|rtp|srt|rist)://", re.I)
DIRECT_RE = re.compile(r"\.(m3u8?|ts|mpd|mp4|mkv|flv|webm|mov|m4v|avi|aac|mp3)(?:[?#]|$)", re.I)
TIME_RE = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")

ORIG = "الأصلي"
VIDEO_CODECS = ["libx264", "libx265", "h264_nvenc", "h264_qsv", "h264_amf"]
RES_VALUES = [ORIG, "1920x1080", "1280x720", "854x480", "640x360", "426x240"]
FPS_VALUES = [ORIG, "60","50", "30", "25", "24", "20", "15", "10"]
PRESETS = ["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow"]
TUNES = ["none", "zerolatency", "film", "animation", "fastdecode"]
PROFILES = ["auto", "baseline", "main", "high"]
AUDIO_CODECS = ["aac", "mp2", "ac3", "libmp3lame", "libopus"]
AUDIO_SYNC_MODES = ["ساعة الحائط + تصحيح خفيف", "ساعة الجهاز (بدون ساعة الحائط)", "ساعة الحائط بدون تصحيح"]
VIDEO_EXTS = (".mp4", ".mkv", ".avi", ".mov", ".flv", ".wmv", ".webm", ".ts", ".m4v", ".mpg", ".mpeg")
# متصفح افتراضي لطلبات ffmpeg المباشرة (بعض المواقع مثل VK ترفض User-Agent الخاص بـ ffmpeg بـ 400/403)
DEFAULT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# ---- الألوان (خلفية سوداء)
BG = "#000000"
CARD = "#0d0d10"
BORDER = "#25252b"
FIELD = "#16161a"
TEXT = "#e8e8ec"
MUTED = "#8b8b96"
ACCENT = "#3b82f6"
ACCENT_H = "#2563eb"
GREEN = "#16a34a"
GREEN_H = "#15803d"
RED = "#dc2626"
RED_H = "#b91c1c"
GRAY = "#26262c"
GRAY_H = "#34343c"
OK_COLOR = "#22c55e"


# ----------------------------------------------------------------------------
# ودجتات tkinter العادية (سريعة) بنفس الشكل الداكن السابق
#   بديل خفيف لودجتات CustomTkinter: كل ودجت هنا عنصر tk أصلي واحد (أو اثنان)
#   بدل الـ Canvas والرسم المعقّد، فيصبح بناء الصفحات وتغيير الحجم والتمرير أسرع بكثير.
# ----------------------------------------------------------------------------
SCALE = 1.0          # معامل تكبير الشاشة (DPI) - ويندوز فقط
_DPI_AWARE = False
_PIX = None          # صورة 1x1 شفافة تجعل width/height بالبكسل في Label


def sc(n):
    """تحويل بكسلات التصميم إلى بكسلات الشاشة الفعلية."""
    return int(round(n * SCALE))


def enable_dpi_awareness():
    """يجعل البرنامج واضحاً (غير مموّه) على شاشات ويندوز عالية الدقة. يُستدعى قبل إنشاء النافذة."""
    global _DPI_AWARE
    if not IS_WIN:
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa
            ctypes.windll.user32.SetProcessDPIAware()
        _DPI_AWARE = True
    except Exception:  # noqa
        _DPI_AWARE = False


def _init_scale(root):
    global SCALE
    SCALE = 1.0
    if IS_WIN and _DPI_AWARE:
        try:
            SCALE = max(0.75, min(4.0, float(root.winfo_fpixels("1i")) / 96.0))
        except Exception:  # noqa
            SCALE = 1.0


def _dark_titlebar(win):
    """شريط عنوان داكن في ويندوز 10/11 (كما كان في CustomTkinter)."""
    if not IS_WIN:
        return
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        val = ctypes.c_int(1)
        for attr in (20, 19):
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)) == 0:
                break
        # إعادة رسم إطار النافذة ليظهر الشريط الداكن فوراً (SWP_FRAMECHANGED)
        ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)
    except Exception:  # noqa
        pass


def _fnt(size, bold=False):
    """يستدعي font() العامة (لأن بعض الودجتات لديها وسيط باسم font يحجبها)."""
    return font(size, bold)


def _pix():
    global _PIX
    if _PIX is None:
        _PIX = tk.PhotoImage(width=1, height=1)
    return _PIX


def _pbg(w):
    """لون خلفية الأب (لجعل الودجت «شفافاً»)."""
    c = getattr(w, "_bgc", None)
    if c:
        return c
    try:
        return w.cget("bg")
    except Exception:  # noqa
        return BG


def _col(c, parent):
    return _pbg(parent) if c in (None, "", "transparent") else c


def _ls(f):
    """ارتفاع السطر بالبكسل لخط معيّن."""
    try:
        return int(f.metrics("linespace"))
    except Exception:  # noqa
        return 16


def _merge(cnf, kw):
    if cnf:
        d = dict(cnf)
        d.update(kw)
        return d
    return kw


class PFrame(tk.Frame):
    """إطار (بديل CTkFrame): لون خلفية + إطار بسيط اختياري. fg_color='transparent' = لون الأب."""

    def __init__(self, master=None, fg_color=None, border_color=None, border_width=0, corner_radius=0,
                 width=None, height=None, **kw):
        bg = _col(fg_color, master)
        bw = int(border_width or 0)
        opts = dict(bg=bg, bd=0, highlightthickness=bw)
        if bw:
            bc = border_color or BORDER
            opts.update(highlightbackground=bc, highlightcolor=bc)
        if width:
            opts["width"] = sc(width)
        if height:
            opts["height"] = sc(height)
        opts.update(kw)
        super().__init__(master, **opts)
        self._bgc = bg

    def configure(self, cnf=None, **kw):
        kw = _merge(cnf, kw)
        if not kw:
            return super().configure()
        if "fg_color" in kw:
            c = _col(kw.pop("fg_color"), self.master)
            kw["bg"] = c
            self._bgc = c
        kw.pop("corner_radius", None)
        if "border_color" in kw:
            c = kw.pop("border_color")
            kw["highlightbackground"] = c
            kw["highlightcolor"] = c
        if "border_width" in kw:
            kw["highlightthickness"] = int(kw.pop("border_width") or 0)
        for k in ("width", "height"):
            if kw.get(k) is not None:
                kw[k] = sc(kw[k])
        return super().configure(**kw)

    config = configure


class PLabel(tk.Label):
    """نص (بديل CTkLabel). الخلفية شفافة = لون الأب. الارتفاع الافتراضي 28 كما في الواجهة السابقة."""

    def __init__(self, master, text="", text_color=TEXT, font=None, width=None, height=None, anchor="center",
                 fg_color=None, corner_radius=0, wraplength=0, justify="center", padx=0, pady=None, **kw):
        f = font or _default_font()
        bg = _col(fg_color, master)
        ls = _ls(f)
        if pady is None:
            pady = 0 if wraplength else max(0, (sc(height or 28) - ls) // 2)
        opts = dict(text=text, fg=text_color, bg=bg, font=f, anchor=anchor, justify=justify,
                    bd=0, highlightthickness=0, padx=padx, pady=pady)
        if wraplength:
            opts["wraplength"] = sc(wraplength)
        if width:
            opts.update(image=_pix(), compound="center", width=sc(width), height=ls + 2 * pady)
        opts.update(kw)
        super().__init__(master, **opts)
        self._bgc = bg

    def configure(self, cnf=None, **kw):
        kw = _merge(cnf, kw)
        if not kw:
            return super().configure()
        if "text_color" in kw:
            kw["fg"] = kw.pop("text_color")
        if "fg_color" in kw:
            c = _col(kw.pop("fg_color"), self.master)
            kw["bg"] = c
            self._bgc = c
        if kw.get("wraplength"):
            kw["wraplength"] = sc(kw["wraplength"])
        for k in ("corner_radius", "width", "height"):
            kw.pop(k, None)
        return super().configure(**kw)

    config = configure


class PButton(tk.Label):
    """زر مسطّح (بديل CTkButton) مع لون التمرير والتعطيل. يُبنى من Label واحد."""

    def __init__(self, master, text="", command=None, width=140, height=28, corner_radius=8,
                 fg_color=ACCENT, hover_color=ACCENT_H, text_color="#ffffff", text_color_disabled="#777777",
                 font=None, state="normal", border_width=0, border_color=BORDER, **kw):
        f = font or _default_font()
        self._fg, self._hv, self._tc, self._tcd = fg_color, hover_color, text_color, text_color_disabled
        self._cmd = command
        self._state = state
        self._over = False
        self._down = False
        bw = int(border_width or 0)
        dis = state == "disabled"
        opts = dict(text=text, font=f, image=_pix(), compound="center", width=sc(width), height=sc(height),
                    bd=0, padx=0, pady=0, highlightthickness=bw, bg=fg_color,
                    fg=text_color_disabled if dis else text_color, cursor="arrow" if dis else "hand2")
        if bw:
            opts.update(highlightbackground=border_color, highlightcolor=border_color)
        opts.update(kw)
        super().__init__(master, **opts)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _paint(self, extra=None):
        dis = self._state == "disabled"
        d = dict(extra or {})
        d["bg"] = self._hv if (self._over and not dis) else self._fg
        d["fg"] = self._tcd if dis else self._tc
        d["cursor"] = "arrow" if dis else "hand2"
        tk.Label.configure(self, **d)

    def _on_enter(self, _e):
        self._over = True
        if self._state != "disabled":
            self._paint()

    def _on_leave(self, _e):
        self._over = False
        self._down = False
        self._paint()

    def _on_press(self, _e):
        if self._state != "disabled":
            self._down = True

    def _on_release(self, e):
        was = self._down
        self._down = False
        if was and self._state != "disabled" and 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height():
            self.invoke()

    def invoke(self):
        if self._cmd is not None and self._state != "disabled":
            return self._cmd()

    def configure(self, cnf=None, **kw):
        kw = _merge(cnf, kw)
        if not kw:
            return super().configure()
        out = {}
        for k, v in kw.items():
            if k == "fg_color":
                self._fg = v
            elif k == "hover_color":
                self._hv = v
            elif k == "text_color":
                self._tc = v
            elif k == "text_color_disabled":
                self._tcd = v
            elif k == "command":
                self._cmd = v
            elif k == "state":
                self._state = v
            elif k in ("width", "height"):
                out[k] = sc(v)
            elif k in ("corner_radius", "border_width", "border_color"):
                pass
            else:
                out[k] = v
        self._paint(out)

    config = configure

    def cget(self, key):
        if key == "state":
            return self._state
        if key == "fg_color":
            return self._fg
        if key == "text":
            return tk.Label.cget(self, "text")
        return super().cget(key)


class PEntry(tk.Entry):
    """حقل إدخال (بديل CTkEntry)."""

    def __init__(self, master, textvariable=None, width=140, height=30, corner_radius=8, border_width=1,
                 fg_color=FIELD, border_color=BORDER, text_color=TEXT, font=None, state="normal",
                 placeholder_text=None, **kw):
        f = font or _default_font()
        ht = int(border_width or 0)
        pad = max(0, (sc(height) - _ls(f) - 2 * ht - 2) // 2)
        chars = max(1, int(sc(width) / max(1, f.measure("0"))))
        opts = dict(textvariable=textvariable, width=chars, font=f, bg=fg_color, fg=text_color,
                    insertbackground=text_color, relief="flat", bd=pad, highlightthickness=ht,
                    highlightbackground=border_color, highlightcolor=border_color,
                    disabledbackground=fg_color, disabledforeground=text_color, readonlybackground=fg_color,
                    selectbackground=ACCENT, selectforeground="#ffffff", state=state)
        opts.update(kw)
        super().__init__(master, **opts)

    def configure(self, cnf=None, **kw):
        kw = _merge(cnf, kw)
        if not kw:
            return super().configure()
        if "fg_color" in kw:
            c = kw.pop("fg_color")
            kw.update(bg=c, disabledbackground=c, readonlybackground=c)
        if "text_color" in kw:
            c = kw.pop("text_color")
            kw.update(fg=c, insertbackground=c)
        if "border_color" in kw:
            c = kw.pop("border_color")
            kw.update(highlightbackground=c, highlightcolor=c)
        if kw.get("width") is not None:
            kw["width"] = max(1, int(sc(kw["width"]) / max(1, _default_font().measure("0"))))
        for k in ("corner_radius", "border_width", "placeholder_text", "height"):
            kw.pop(k, None)
        return super().configure(**kw)

    config = configure


class PCombo(tk.Frame):
    """قائمة منسدلة (بديل CTkComboBox): حقل + سهم، والقائمة tk.Menu أصلية."""

    def __init__(self, master, variable=None, values=(), width=140, height=30, corner_radius=8, border_width=1,
                 fg_color=FIELD, border_color=BORDER, button_color=BORDER, button_hover_color=ACCENT,
                 dropdown_fg_color="#121216", dropdown_hover_color=ACCENT, dropdown_text_color=TEXT,
                 text_color=TEXT, font=None, dropdown_font=None, state="normal", command=None, **kw):
        f = font or _default_font()
        ht = int(border_width or 0)
        super().__init__(master, bg=fg_color, bd=0, highlightthickness=ht, highlightbackground=border_color,
                         highlightcolor=border_color, width=sc(width), height=sc(height))
        self.pack_propagate(False)
        self.grid_propagate(False)
        self._bgc = fg_color
        self._var = variable if variable is not None else tk.StringVar()
        self._values = [str(v) for v in values]
        self._cmd = command
        self._state = state
        self._menu = None
        self._btn_col, self._btn_hov = button_color, button_hover_color
        self._dd = (dropdown_fg_color, dropdown_text_color, dropdown_hover_color, dropdown_font or f)
        self._arrow = tk.Label(self, text="▾", image=_pix(), compound="center", width=sc(24), height=1,
                               bg=button_color, fg=text_color, font=f, bd=0, highlightthickness=0,
                               padx=0, pady=0, cursor="hand2")
        self._arrow.pack(side="right", fill="y")
        self._arrow.bind("<Enter>", lambda e: self._arrow.configure(bg=self._btn_hov))
        self._arrow.bind("<Leave>", lambda e: self._arrow.configure(bg=self._btn_col))
        self._arrow.bind("<Button-1>", self._open)
        self._entry = None
        if state == "readonly":
            self._field = tk.Label(self, textvariable=self._var, anchor="w", bg=fg_color, fg=text_color,
                                   font=f, bd=0, highlightthickness=0, padx=sc(10), pady=0, cursor="hand2")
            self._field.pack(side="left", fill="both", expand=True)
            self._field.bind("<Button-1>", self._open)
        else:
            self._field = self._entry = tk.Entry(
                self, textvariable=self._var, bg=fg_color, fg=text_color, insertbackground=text_color,
                relief="flat", bd=0, highlightthickness=0, font=f, disabledbackground=fg_color,
                disabledforeground="#6b6b75", selectbackground=ACCENT, selectforeground="#ffffff",
                state="disabled" if state == "disabled" else "normal")
            self._field.pack(side="left", fill="both", expand=True, padx=(sc(10), 0))

    def _open(self, _e=None):
        if self._state == "disabled" or not self._values:
            return
        if self._menu is not None:
            try:
                self._menu.destroy()
            except Exception:  # noqa
                pass
        bg, fg, hov, f = self._dd
        m = tk.Menu(self, tearoff=0, bg=bg, fg=fg, activebackground=hov, activeforeground="#ffffff",
                    bd=0, relief="flat", activeborderwidth=0, font=f)
        for v in self._values:
            m.add_command(label=v, command=lambda v=v: self._pick(v))
        self._menu = m
        try:
            m.tk_popup(self.winfo_rootx(), self.winfo_rooty() + self.winfo_height())
        finally:
            m.grab_release()

    def _pick(self, v):
        self._var.set(v)
        if self._cmd:
            self._cmd(v)

    def set(self, value):
        self._var.set(value)

    def get(self):
        return self._var.get()

    def configure(self, cnf=None, **kw):
        kw = _merge(cnf, kw)
        if not kw:
            return super().configure()
        if "values" in kw:
            self._values = [str(v) for v in kw.pop("values")]
        if "command" in kw:
            self._cmd = kw.pop("command")
        if "state" in kw:
            self._state = kw.pop("state")
            if self._entry is not None:
                self._entry.configure(state="disabled" if self._state == "disabled" else "normal")
        for k in list(kw):
            if k in ("variable", "font", "text_color", "fg_color", "dropdown_fg_color", "dropdown_text_color",
                     "dropdown_hover_color", "button_color", "button_hover_color", "corner_radius",
                     "border_width", "border_color", "dropdown_font", "width", "height"):
                kw.pop(k)
        if kw:
            super().configure(**kw)

    config = configure

    def cget(self, key):
        if key == "values":
            return list(self._values)
        if key == "state":
            return self._state
        return super().cget(key)


class PCheck(tk.Frame):
    """مربع اختيار (بديل CTkCheckBox) مرتبط بمتغيّر BooleanVar."""

    def __init__(self, master, text="", variable=None, onvalue=True, offvalue=False, command=None,
                 checkbox_width=20, checkbox_height=20, corner_radius=5, border_width=2,
                 fg_color=ACCENT, hover_color=ACCENT_H, border_color="#4a4a55", text_color=TEXT,
                 font=None, **kw):
        bg = _pbg(master)
        super().__init__(master, bg=bg, bd=0, highlightthickness=0)
        self._bgc = bg
        f = font or _default_font()
        self._var = variable if variable is not None else tk.BooleanVar(value=bool(offvalue))
        self._on, self._off = onvalue, offvalue
        self._cmd = command
        self._fg, self._hv, self._bc = fg_color, hover_color, border_color
        self._over = False
        bw = int(border_width or 0)
        self._box = tk.Label(self, text="", image=_pix(), compound="center", width=sc(checkbox_width) - 2 * bw,
                             height=sc(checkbox_height) - 2 * bw, bd=0, padx=0, pady=0, highlightthickness=bw,
                             fg="#ffffff", font=_fnt(12, True), cursor="hand2")
        self._box.pack(side="left", padx=(0, sc(8)), pady=sc(2))
        self._txt = tk.Label(self, text=text, bg=bg, fg=text_color, font=f, bd=0, highlightthickness=0,
                             padx=0, pady=0, anchor="w", cursor="hand2")
        self._txt.pack(side="left")
        for w in (self, self._box, self._txt):
            w.bind("<Button-1>", self._toggle)
            w.bind("<Enter>", self._enter)
            w.bind("<Leave>", self._leave)
        self._tid = self._var.trace_add("write", self._refresh)
        self.bind("<Destroy>", self._on_destroy)
        self._refresh()

    def _on_destroy(self, e):
        if e.widget is self:
            try:
                self._var.trace_remove("write", self._tid)
            except Exception:  # noqa
                pass

    def _checked(self):
        try:
            return self._var.get() == self._on
        except Exception:  # noqa
            return False

    def _refresh(self, *_):
        try:
            if self._checked():
                c = self._hv if self._over else self._fg
                self._box.configure(text="✓", bg=c, highlightbackground=c, highlightcolor=c)
            else:
                self._box.configure(text="", bg=self._bgc, highlightbackground=self._bc, highlightcolor=self._bc)
        except tk.TclError:
            pass

    def _enter(self, _e):
        self._over = True
        self._refresh()

    def _leave(self, _e):
        self._over = False
        self._refresh()

    def _toggle(self, _e=None):
        self._var.set(self._off if self._checked() else self._on)
        if self._cmd:
            self._cmd()

    def get(self):
        return self._var.get()

    def select(self):
        self._var.set(self._on)

    def deselect(self):
        self._var.set(self._off)


class PSlider(tk.Canvas):
    """شريط انزلاق أفقي (بديل CTkSlider)."""

    def __init__(self, master, from_=0, to=100, number_of_steps=None, variable=None, command=None,
                 width=200, height=18, progress_color=ACCENT, button_color=ACCENT,
                 button_hover_color=ACCENT_H, fg_color=GRAY, **kw):
        super().__init__(master, width=sc(width), height=sc(height), bg=_pbg(master), bd=0,
                         highlightthickness=0, cursor="hand2")
        self._lo, self._hi = float(from_), float(to)
        self._steps = number_of_steps
        self._var = variable
        self._cmd = command
        self._pc, self._bc, self._bh, self._tc = progress_color, button_color, button_hover_color, fg_color
        self._val = self._lo
        self._over = False
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Button-1>", self._on_mouse)
        self.bind("<B1-Motion>", self._on_mouse)
        self.bind("<Enter>", lambda e: self._hover(True))
        self.bind("<Leave>", lambda e: self._hover(False))
        if self._var is not None:
            self._tid = self._var.trace_add("write", self._from_var)
            self.bind("<Destroy>", self._on_destroy)
            self._from_var()

    def _on_destroy(self, e):
        if e.widget is self:
            try:
                self._var.trace_remove("write", self._tid)
            except Exception:  # noqa
                pass

    def _hover(self, on):
        self._over = on
        self._draw()

    def _from_var(self, *_):
        try:
            self._val = self._clamp(float(self._var.get()))
            self._draw()
        except (tk.TclError, ValueError):
            pass

    def _clamp(self, v):
        v = max(self._lo, min(self._hi, v))
        if self._steps:
            step = (self._hi - self._lo) / self._steps
            v = self._lo + round((v - self._lo) / step) * step
        return v

    def _on_mouse(self, e):
        pad = sc(9)
        w = max(1, self.winfo_width() - 2 * pad)
        frac = max(0.0, min(1.0, (e.x - pad) / w))
        v = self._clamp(self._lo + frac * (self._hi - self._lo))
        if v != self._val:
            self._val = v
            if self._var is not None:
                try:
                    self._var.set(v)
                except tk.TclError:
                    pass
            self._draw()
            if self._cmd:
                self._cmd(v)

    def _draw(self):
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 2:
            return
        self.delete("all")
        pad, th, r = sc(9), sc(6), sc(8)
        cy = h // 2
        span = max(1, w - 2 * pad)
        frac = 0.0 if self._hi == self._lo else (self._val - self._lo) / (self._hi - self._lo)
        x = pad + frac * span
        self.create_line(pad, cy, w - pad, cy, width=th, fill=self._tc, capstyle="round")
        if x > pad:
            self.create_line(pad, cy, x, cy, width=th, fill=self._pc, capstyle="round")
        self.create_oval(x - r, cy - r, x + r, cy + r, fill=self._bh if self._over else self._bc, outline="")

    def set(self, value):
        self._val = self._clamp(float(value))
        if self._var is not None:
            try:
                self._var.set(self._val)
            except tk.TclError:
                pass
        self._draw()

    def get(self):
        return self._val


class PSegmented(tk.Frame):
    """أزرار اختيار متجاورة (بديل CTkSegmentedButton)."""

    def __init__(self, master, values=(), variable=None, command=None, fg_color=FIELD, selected_color=ACCENT,
                 selected_hover_color=ACCENT_H, unselected_color=GRAY, unselected_hover_color=GRAY_H,
                 text_color=TEXT, font=None, height=28, **kw):
        super().__init__(master, bg=fg_color, bd=0, highlightthickness=0)
        self._bgc = fg_color
        f = font or _default_font()
        self._var = variable if variable is not None else tk.StringVar(value=values[0] if values else "")
        self._cmd = command
        self._cols = (selected_color, selected_hover_color, unselected_color, unselected_hover_color)
        self._labels = {}
        self._over = None
        pady = max(0, (sc(height) - _ls(f)) // 2 - 2)
        for v in values:
            lab = tk.Label(self, text=v, font=f, fg=text_color, bd=0, highlightthickness=0,
                           padx=sc(14), pady=pady, cursor="hand2")
            lab.pack(side="left", padx=2, pady=2)
            lab.bind("<Button-1>", lambda e, v=v: self._pick(v))
            lab.bind("<Enter>", lambda e, v=v: self._hover(v))
            lab.bind("<Leave>", lambda e: self._hover(None))
            self._labels[v] = lab
        self._tid = self._var.trace_add("write", self._refresh)
        self.bind("<Destroy>", self._on_destroy)
        self._refresh()

    def _on_destroy(self, e):
        if e.widget is self:
            try:
                self._var.trace_remove("write", self._tid)
            except Exception:  # noqa
                pass

    def _hover(self, v):
        self._over = v
        self._refresh()

    def _refresh(self, *_):
        sel, selh, uns, unsh = self._cols
        cur = self._var.get()
        for v, lab in self._labels.items():
            try:
                if v == cur:
                    lab.configure(bg=selh if v == self._over else sel)
                else:
                    lab.configure(bg=unsh if v == self._over else uns)
            except tk.TclError:
                pass

    def _pick(self, v):
        self._var.set(v)
        if self._cmd:
            self._cmd(v)

    def get(self):
        return self._var.get()

    def set(self, v):
        self._var.set(v)


class PTabview(tk.Frame):
    """تبويبات (بديل CTkTabview): شريط أزرار في الأعلى وصفحة واحدة ظاهرة (الباقي غير مرسوم نهائياً)."""

    def __init__(self, master, fg_color=BG, border_color=None, border_width=0, corner_radius=12,
                 segmented_button_fg_color=CARD, segmented_button_selected_color=ACCENT,
                 segmented_button_selected_hover_color=ACCENT_H, segmented_button_unselected_color=CARD,
                 segmented_button_unselected_hover_color="#1c1c22", text_color="#ffffff", **kw):
        bg = _col(fg_color, master)
        bw = int(border_width or 0)
        opts = dict(bg=bg, bd=0, highlightthickness=bw)
        if bw:
            bc = border_color or BORDER
            opts.update(highlightbackground=bc, highlightcolor=bc)
        super().__init__(master, **opts)
        self._bgc = bg
        self._cols = (segmented_button_selected_color, segmented_button_selected_hover_color,
                      segmented_button_unselected_color, segmented_button_unselected_hover_color)
        self._tc = text_color
        self._font = font(13, True)
        self._bar = tk.Frame(self, bg=segmented_button_fg_color, bd=0, highlightthickness=0)
        self._bar.pack(side="top", pady=(sc(8), sc(4)))
        self._content = tk.Frame(self, bg=bg, bd=0, highlightthickness=0)
        self._content.pack(side="top", fill="both", expand=True, padx=sc(10), pady=(0, sc(8)))
        self._pages = {}
        self._btns = {}
        self._cur = None
        self._over = None

    def set_font(self, f):
        self._font = f
        for b in self._btns.values():
            b.configure(font=f)

    def add(self, name):
        page = PFrame(self._content, fg_color=self._bgc)
        self._pages[name] = page
        b = tk.Label(self._bar, text=name, font=self._font, fg=self._tc, bd=0, highlightthickness=0,
                     padx=sc(22), pady=sc(6), cursor="hand2")
        b.pack(side="left", padx=2, pady=3)
        b.bind("<Button-1>", lambda e, n=name: self.set(n))
        b.bind("<Enter>", lambda e, n=name: self._hover(n))
        b.bind("<Leave>", lambda e: self._hover(None))
        self._btns[name] = b
        if self._cur is None:
            self.set(name)
        else:
            self._restyle()
        return page

    def _hover(self, n):
        self._over = n
        self._restyle()

    def _restyle(self):
        sel, selh, uns, unsh = self._cols
        for n, b in self._btns.items():
            if n == self._cur:
                b.configure(bg=selh if n == self._over else sel)
            else:
                b.configure(bg=unsh if n == self._over else uns)

    def set(self, name):
        if name not in self._pages:
            raise ValueError(f"tab '{name}' not found")
        if name == self._cur:
            return
        if self._cur is not None:
            self._pages[self._cur].pack_forget()
        self._cur = name
        self._pages[name].pack(fill="both", expand=True)
        self._restyle()

    def get(self):
        return self._cur or ""

    def tab(self, name):
        return self._pages[name]


class PScrollbar(tk.Canvas):
    """شريط تمرير عمودي داكن (بديل CTkScrollbar) يرسم المقبض فقط."""

    def __init__(self, master, command=None, width=12, button_color=GRAY, button_hover_color=ACCENT,
                 fg_color=None, **kw):
        super().__init__(master, width=sc(width), bg=_col(fg_color, master), bd=0, highlightthickness=0)
        self._cmd = command
        self._first, self._last = 0.0, 1.0
        self._col, self._hov = button_color, button_hover_color
        self._over = False
        self._off = None
        self._thumb = self.create_line(0, 0, 0, 0, width=1, fill=button_color, capstyle="round", state="hidden")
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._motion)
        self.bind("<ButtonRelease-1>", lambda e: setattr(self, "_off", None))
        self.bind("<Enter>", lambda e: self._hover(True))
        self.bind("<Leave>", lambda e: self._hover(False))

    def set(self, first, last):
        self._first, self._last = float(first), float(last)
        self._draw()

    def _hover(self, on):
        self._over = on
        self.itemconfigure(self._thumb, fill=self._hov if on else self._col)

    def _span(self):
        h = max(1, self.winfo_height())
        y0 = self._first * h
        y1 = max(y0 + sc(24), self._last * h)
        if y1 > h:
            y0, y1 = max(0, h - (y1 - y0)), h
        return y0, y1, h

    def _draw(self):
        w = self.winfo_width()
        if w <= 2 or self.winfo_height() <= 2:
            return
        if self._last - self._first >= 0.9999:
            self.itemconfigure(self._thumb, state="hidden")
            return
        y0, y1, _h = self._span()
        t = max(3, w - sc(4))
        a, b = y0 + t / 2, y1 - t / 2
        if b < a:
            a = b = (y0 + y1) / 2
        self.coords(self._thumb, w / 2, a, w / 2, b)
        self.itemconfigure(self._thumb, width=t, state="normal", fill=self._hov if self._over else self._col)

    def _press(self, e):
        if self._cmd is None or self._last - self._first >= 0.9999:
            return
        y0, y1, _h = self._span()
        if y0 <= e.y <= y1:
            self._off = e.y - y0
        else:
            self._cmd("scroll", -1 if e.y < y0 else 1, "pages")

    def _motion(self, e):
        if self._off is None or self._cmd is None:
            return
        h = max(1, self.winfo_height())
        self._cmd("moveto", max(0.0, min(1.0, (e.y - self._off) / h)))


class PScrollFrame(tk.Frame):
    """إطار قابل للتمرير (بديل CTkScrollableFrame). الكائن نفسه هو الإطار الداخلي الذي توضع فيه العناصر،
    وأوامر pack/grid/place تُنفَّذ على الحاوية الخارجية."""

    def __init__(self, master, fg_color=None, corner_radius=0, scrollbar_button_color=GRAY,
                 scrollbar_button_hover_color=ACCENT, **kw):
        bg = _col(fg_color, master)
        self._outer = tk.Frame(master, bg=bg, bd=0, highlightthickness=0)
        self._canvas = tk.Canvas(self._outer, bg=bg, bd=0, highlightthickness=0, yscrollincrement=sc(16))
        self._sb = PScrollbar(self._outer, command=self._canvas.yview, width=12,
                              button_color=scrollbar_button_color,
                              button_hover_color=scrollbar_button_hover_color, fg_color=bg)
        super().__init__(self._canvas, bg=bg, bd=0, highlightthickness=0)
        self._bgc = bg
        self._outer._tsf = self
        self._win = self._canvas.create_window(0, 0, window=self, anchor="nw")
        self._canvas.configure(yscrollcommand=self._sb.set)
        self._sb.pack(side="right", fill="y")
        self._canvas.pack(side="left", fill="both", expand=True)
        self._region = None
        self.bind("<Configure>", self._on_inner)
        self._canvas.bind("<Configure>", self._on_canvas)

    def _on_inner(self, e):
        reg = (0, 0, e.width, e.height)
        if reg != self._region:
            self._region = reg
            self._canvas.configure(scrollregion=reg)

    def _on_canvas(self, e):
        self._canvas.itemconfigure(self._win, width=e.width)

    def scroll_units(self, n):
        if self._sb._last - self._sb._first >= 0.9999:
            return
        self._canvas.yview_scroll(n, "units")

    # الحاوية الخارجية هي التي تدير التموضع
    def pack(self, *a, **kw):
        return self._outer.pack(*a, **kw)

    def pack_forget(self):
        return self._outer.pack_forget()

    def grid(self, *a, **kw):
        return self._outer.grid(*a, **kw)

    def grid_forget(self):
        return self._outer.grid_forget()

    def place(self, *a, **kw):
        return self._outer.place(*a, **kw)

    def place_forget(self):
        return self._outer.place_forget()

    def destroy(self):
        try:
            super().destroy()
        except Exception:  # noqa
            pass
        try:
            self._outer.destroy()
        except Exception:  # noqa
            pass


_WHEEL_ROOTS = set()


def _bind_wheel(root):
    """عجلة الماوس: تُمرَّر أقرب PScrollFrame تحت المؤشر (ولا تتدخل مع Text/Listbox لأنها تتمرر بنفسها)."""
    if root in _WHEEL_ROOTS:
        return
    _WHEEL_ROOTS.add(root)

    def target(e):
        try:
            w = e.widget.winfo_containing(e.x_root, e.y_root)
        except Exception:  # noqa
            return None
        while w is not None:
            if isinstance(w, (tk.Text, tk.Listbox)):
                return None
            sf = getattr(w, "_tsf", None)
            if sf is not None:
                return sf
            w = getattr(w, "master", None)
        return None

    def on_wheel(e):
        sf = target(e)
        if sf is None:
            return
        if sys.platform == "darwin":
            n = -int(e.delta)
        else:
            n = -int(e.delta / 120) or (-1 if e.delta > 0 else 1)
        sf.scroll_units(n * 3)

    def on_up(e):
        sf = target(e)
        if sf is not None:
            sf.scroll_units(-3)

    def on_down(e):
        sf = target(e)
        if sf is not None:
            sf.scroll_units(3)

    root.bind_all("<MouseWheel>", on_wheel, add="+")
    root.bind_all("<Button-4>", on_up, add="+")
    root.bind_all("<Button-5>", on_down, add="+")


_GEO_RE = re.compile(r"^(\d+)x(\d+)(.*)$")


def _scale_geo(spec):
    m = _GEO_RE.match(str(spec))
    if not m:
        return spec
    return f"{sc(int(m.group(1)))}x{sc(int(m.group(2)))}{m.group(3)}"


def _unscale_geo(spec):
    m = _GEO_RE.match(str(spec))
    if not m or SCALE == 1.0:
        return spec
    return f"{int(round(int(m.group(1)) / SCALE))}x{int(round(int(m.group(2)) / SCALE))}{m.group(3)}"


class _WinMixin:
    """سلوك مشترك للنافذة الرئيسية ونوافذ الحوار: fg_color + تحجيم geometry/minsize حسب DPI."""

    def configure(self, cnf=None, **kw):
        kw = _merge(cnf, kw)
        if "fg_color" in kw:
            c = kw.pop("fg_color")
            kw["bg"] = c
            self._bgc = c
        if not kw:
            return None
        return super().configure(**kw)

    config = configure

    def geometry(self, spec=None):
        if spec is None:
            return _unscale_geo(super().geometry())
        return super().geometry(_scale_geo(spec))

    def minsize(self, width=None, height=None):
        if width is None:
            return super().minsize()
        return super().minsize(sc(width), sc(height))


class PToplevel(_WinMixin, tk.Toplevel):
    def __init__(self, master=None, fg_color=BG, **kw):
        super().__init__(master, bg=fg_color, **kw)
        self._bgc = fg_color
        self.after(40, lambda: _dark_titlebar(self))


class PTk(_WinMixin, tk.Tk):
    def __init__(self, **kw):
        super().__init__()
        _init_scale(self)
        self._bgc = BG
        tk.Tk.configure(self, bg=BG)
        _bind_wheel(self)
        self.after(40, lambda: _dark_titlebar(self))


# ----------------------------------------------------------------------------
# أدوات مساعدة (منطق)
# ----------------------------------------------------------------------------
def fmt_cmd(cmd):
    if IS_WIN:
        return subprocess.list2cmdline(cmd)
    return " ".join(shlex.quote(c) for c in cmd)


def app_dir():
    """مجلد التطبيق: بجانب الملف التنفيذي (exe) أو مجلد السكربت."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def resource_dir():
    """مجلد الموارد المرفقة (داخل _internal في نسخة PyInstaller)."""
    return getattr(sys, "_MEIPASS", app_dir())


SETTINGS_VERSION = 1


def settings_path():
    """مسار ملف حفظ إعدادات البرنامج (بجانب الملف التنفيذي/السكربت)."""
    return os.path.join(app_dir(), "settings.json")


# مفتاح تسجيل ويندوز للتشغيل التلقائي مع بدء تشغيل الجهاز
STARTUP_REG_NAME = "UDPStreamer"
_STARTUP_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def startup_command():
    """أمر تشغيل البرنامج تلقائياً مع بدء تشغيل ويندوز (سكربت أو exe)."""
    if getattr(sys, "frozen", False):
        return subprocess.list2cmdline([os.path.abspath(sys.executable), "--autostart"])
    script = os.path.abspath(__file__)
    py = os.path.abspath(sys.executable)
    if IS_WIN:
        cand = os.path.join(os.path.dirname(py), "pythonw.exe")
        if os.path.isfile(cand):
            py = cand
    return subprocess.list2cmdline([py, script, "--autostart"])


def startup_enabled():
    """هل البرنامج مضاف حالياً إلى تشغيل ويندوز التلقائي؟"""
    if not IS_WIN:
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _STARTUP_RUN_KEY, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, STARTUP_REG_NAME)
            return bool(str(val).strip())
    except Exception:  # noqa
        return False


def set_startup_enabled(enable):
    """إضافة/إزالة البرنامج من تشغيل ويندوز التلقائي. يرجع (نجح، رسالة خطأ)."""
    if not IS_WIN:
        return False, "التشغيل التلقائي مع ويندوز متاح على ويندوز فقط."
    try:
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _STARTUP_RUN_KEY, 0,
                                winreg.KEY_SET_VALUE) as k:
            if enable:
                winreg.SetValueEx(k, STARTUP_REG_NAME, 0, winreg.REG_SZ, startup_command())
            else:
                try:
                    winreg.DeleteValue(k, STARTUP_REG_NAME)
                except OSError:
                    pass
        return True, ""
    except Exception as e:  # noqa
        return False, str(e)


def prepare_frozen_cuda():
    """في نسخة exe: يضيف مجلدات CUDA المرفقة (nvidia/...) إلى مسارات DLL قبل تحميل torch."""
    if not getattr(sys, "frozen", False):
        return
    base = os.path.join(resource_dir(), "nvidia")
    if not os.path.isdir(base):
        return
    dirs = []
    for root, _dirs, files in os.walk(base):
        if any(f.lower().endswith(".dll") for f in files):
            dirs.append(root)
    if not dirs:
        return
    cur = os.environ.get("PATH", "")
    parts = cur.split(os.pathsep) if cur else []
    for d in dirs:
        if d not in parts:
            parts.append(d)
        try:
            os.add_dll_directory(d)
        except Exception:  # noqa
            pass
    os.environ["PATH"] = os.pathsep.join(parts)


def find_tool(name):
    """يبحث عن الأداة في PATH ثم بجانب التطبيق/داخل الحزمة."""
    if shutil.which(name):
        return name
    for d in (app_dir(), resource_dir(), os.getcwd()):
        for cand in (name + ".exe", name):
            p = os.path.join(d, cand)
            if os.path.isfile(p):
                return p
    return name


def tool_exists(path):
    return bool(shutil.which(path)) or os.path.isfile(path)


def has_module(name):
    """هل مكتبة بايثون مثبتة؟ (فحص سريع بدون استيراد ثقيل)"""
    if name in sys.modules:
        return True
    try:
        if importlib.util.find_spec(name) is not None:
            return True
    except (ImportError, ValueError):
        pass
    if getattr(sys, "frozen", False):
        # في نسخة PyInstaller قد يفشل find_spec لبعض الوحدات المضمّنة؛ نجرب الاستيراد
        try:
            importlib.import_module(name)
            return True
        except Exception:  # noqa
            return False
    return False


def derive_ffprobe(ffmpeg):
    d, b = os.path.split(ffmpeg)
    name = re.sub("ffmpeg", "ffprobe", b, flags=re.I) if re.search("ffmpeg", b, re.I) else "ffprobe"
    return os.path.join(d, name) if d else name


def probe_info(ffmpeg, path):
    """يرجع (المدة بالثواني، هل فيه فيديو، هل فيه صوت). عند الفشل نفترض أن الملف سليم."""
    try:
        r = subprocess.run(
            [derive_ffprobe(ffmpeg), "-v", "error", "-show_entries",
             "format=duration:stream=codec_type", "-of", "json", path],
            capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
        d = json.loads(r.stdout or "{}")
        types = [s.get("codec_type") for s in d.get("streams", [])]
        try:
            dur = float((d.get("format") or {}).get("duration") or 0)
        except (TypeError, ValueError):
            dur = 0.0
        return dur, "video" in types, "audio" in types
    except Exception:
        return 0.0, True, True


def split_args(text):
    """يقسّم سطر وسائط إلى قائمة (على ويندوز لا يأكل الشرطة المعكوسة في المسارات)."""
    parts = shlex.split(text or "", posix=not IS_WIN)
    if IS_WIN:
        parts = [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]
    return parts


def needs_ytdlp(url, use_ytdlp):
    """هل نمرّر الرابط إلى yt-dlp؟ الروابط المباشرة (m3u8/ts/mp4/rtmp...) يفتحها ffmpeg مباشرة."""
    return bool(use_ytdlp) and not NATIVE_RE.match(url) and not DIRECT_RE.search(url)


_FF_VER = {}
# ذاكرة مؤقتة لنماذج EasyOCR حتى لا يُعاد تحميلها عند كل تشغيل/إعادة تشغيل
_OCR_READERS = {}
# النماذج المشتركة (تزامن OCR): المفتاح -> مجموعة رموز القنوات التي تستخدم النموذج حالياً (لتحريره عند آخر قناة)
_OCR_SHARED_USERS = {}
_OCR_LOCK = threading.Lock()


def _win_timer(on):
    """يرفع دقة مؤقّت ويندوز إلى 1ms (الافتراضي ~15ms) ليصبح إيقاع الإطارات ثابتاً."""
    if not IS_WIN:
        return
    try:
        import ctypes
        fn = ctypes.windll.winmm.timeBeginPeriod if on else ctypes.windll.winmm.timeEndPeriod
        fn(1)
    except Exception:  # noqa
        pass


def _win_enum_windows():
    """يرجع قائمة نوافذ سطح المكتب الظاهرة على ويندوز: dict فيها
    hwnd/title/w/h/minimized (تُستبعد نوافذ هذا البرنامج والنوافذ المخفية/البلا عنوان)."""
    if not IS_WIN:
        return []
    import ctypes
    from ctypes import wintypes

    u = ctypes.windll.user32
    u.IsWindowVisible.argtypes = [wintypes.HWND]
    u.IsWindowVisible.restype = wintypes.BOOL
    u.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    u.GetWindowTextLengthW.restype = ctypes.c_int
    u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u.GetWindowTextW.restype = ctypes.c_int
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u.GetWindowThreadProcessId.restype = wintypes.DWORD
    u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    u.GetWindowRect.restype = wintypes.BOOL
    u.IsIconic.argtypes = [wintypes.HWND]
    u.IsIconic.restype = wintypes.BOOL
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    u.EnumWindows.argtypes = [enum_proc, wintypes.LPARAM]
    u.EnumWindows.restype = wintypes.BOOL

    dwm = None
    try:
        dwm = ctypes.windll.dwmapi
        dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD,
                                              ctypes.c_void_p, wintypes.DWORD]
        dwm.DwmGetWindowAttribute.restype = ctypes.c_long
    except Exception:  # noqa
        dwm = None

    out = []
    self_pid = os.getpid()

    def _cb(hwnd, _lparam):
        try:
            if not u.IsWindowVisible(hwnd):
                return True
            n = int(u.GetWindowTextLengthW(hwnd))
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(hwnd, buf, n + 1)
            title = (buf.value or "").strip()
            if not title:
                return True
            pid = wintypes.DWORD(0)
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == self_pid:
                return True
            if dwm is not None:
                cloaked = wintypes.DWORD(0)
                try:
                    if dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.addressof(cloaked),
                                                 ctypes.sizeof(cloaked)) == 0 and cloaked.value:
                        return True
                except Exception:  # noqa
                    pass
            rect = wintypes.RECT()
            if not u.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            w = int(rect.right - rect.left)
            h = int(rect.bottom - rect.top)
            minimized = bool(u.IsIconic(hwnd))
            if not minimized and (w <= 1 or h <= 1):
                return True
            out.append({"hwnd": int(hwnd), "title": title, "w": max(0, w), "h": max(0, h),
                        "minimized": minimized})
        except Exception:  # noqa
            pass
        return True

    cb = enum_proc(_cb)
    try:
        u.EnumWindows(cb, 0)
    except Exception:  # noqa
        pass
    return out


def resolve_window(ref_hwnd, title):
    """يحدد نافذة الالتقاط: يفضّل HWND المحفوظ إن بقي صالحاً، وإلا يبحث بالعنوان.
    يرجع dict النافذة أو يرفع ValueError برسالة عربية واضحة."""
    if not IS_WIN:
        raise ValueError("التقاط نافذة محددة مدعوم على ويندوز فقط حالياً")
    wins = _win_enum_windows()
    hwnd = 0
    try:
        hwnd = int(str(ref_hwnd or "").strip())
    except (TypeError, ValueError):
        hwnd = 0
    if hwnd:
        for w in wins:
            if w["hwnd"] == hwnd:
                return w
    t = str(title or "").strip()
    if t:
        exact = [w for w in wins if w["title"].strip() == t]
        if exact:
            return exact[0]
        low = t.lower()
        ci = [w for w in wins if w["title"].strip().lower() == low]
        if ci:
            return ci[0]
    raise ValueError("لم أجد النافذة المحددة. ربما أُغلقت أو تغيّر عنوانها؛\n"
                     "اضغط «اختيار نافذة...» واخترها من جديد.")


def window_is_minimized(hwnd):
    if not IS_WIN:
        return False
    import ctypes
    from ctypes import wintypes
    try:
        u = ctypes.windll.user32
        u.IsIconic.argtypes = [wintypes.HWND]
        u.IsIconic.restype = wintypes.BOOL
        return bool(u.IsIconic(int(hwnd)))
    except Exception:  # noqa
        return False


_WIN_PARK_NATIVE = None


def _win_park_native():
    """تهيئة دوال Win32 الخاصة بالإيواء مرة واحدة ومشتركة بين كل نسخ _WindowParker."""
    global _WIN_PARK_NATIVE
    if _WIN_PARK_NATIVE is not None:
        return _WIN_PARK_NATIVE
    import ctypes
    from ctypes import wintypes as wt

    u = ctypes.windll.user32
    k = ctypes.windll.kernel32

    class WINDOWPLACEMENT(ctypes.Structure):
        _fields_ = [("length", wt.UINT), ("flags", wt.UINT), ("showCmd", wt.UINT),
                    ("ptMinPosition", wt.POINT), ("ptMaxPosition", wt.POINT),
                    ("rcNormalPosition", wt.RECT)]

    u.GetWindowPlacement.argtypes = [wt.HWND, ctypes.POINTER(WINDOWPLACEMENT)]
    u.GetWindowPlacement.restype = wt.BOOL
    u.SetWindowPlacement.argtypes = [wt.HWND, ctypes.POINTER(WINDOWPLACEMENT)]
    u.SetWindowPlacement.restype = wt.BOOL
    u.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
    u.ShowWindow.restype = wt.BOOL
    u.IsIconic.argtypes = [wt.HWND]
    u.IsIconic.restype = wt.BOOL
    u.IsWindow.argtypes = [wt.HWND]
    u.IsWindow.restype = wt.BOOL
    u.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
    u.GetWindowRect.restype = wt.BOOL
    u.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int, wt.UINT]
    u.SetWindowPos.restype = wt.BOOL
    u.GetForegroundWindow.argtypes = []
    u.GetForegroundWindow.restype = wt.HWND
    u.SetForegroundWindow.argtypes = [wt.HWND]
    u.SetForegroundWindow.restype = wt.BOOL
    u.BringWindowToTop.argtypes = [wt.HWND]
    u.BringWindowToTop.restype = wt.BOOL
    u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    u.GetWindowThreadProcessId.restype = wt.DWORD
    u.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
    u.AttachThreadInput.restype = wt.BOOL
    u.GetSystemMetrics.argtypes = [ctypes.c_int]
    u.GetSystemMetrics.restype = ctypes.c_int
    u.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
    u.GetWindowLongW.restype = ctypes.c_long
    k.GetCurrentThreadId.argtypes = []
    k.GetCurrentThreadId.restype = wt.DWORD

    meproc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)
    u.EnumDisplayMonitors.argtypes = [wt.HDC, ctypes.POINTER(wt.RECT), meproc, wt.LPARAM]
    u.EnumDisplayMonitors.restype = wt.BOOL

    _WIN_PARK_NATIVE = (ctypes, wt, u, k, WINDOWPLACEMENT, meproc)
    return _WIN_PARK_NATIVE


class _WindowParker:
    """يجعل التقاط النافذة المصغّرة حياً (Chrome / VLC / أي برنامج) عبر «إيوائها» مؤقتاً.

    البرامج المعتمدة على GPU تتوقف عن الرسم عند تصغير النافذة أو إخفائها أو تغطيتها
    بالكامل، فلا يجد PrintWindow صورة متجددة. لذلك نحفظ حالة النافذة الأصلية،
    نستعيدها ونفعّلها لحظياً، ثم ننقلها خلف الحافة اليمنى لأبعد شاشة مع إبقاء شريحة
    2px ظاهرة وفوق كل النوافذ حتى يستمر البرنامج بالرسم فعلياً. عند إيقاف البث
    (أو إذا أعاد المستخدم النافذة/حرّكها بنفسه) تُستعاد حالتها الأصلية: مصغّرة،
    وموضعها وحجمها الأصليان، وعدم بقائها فوق النوافذ إن لم تكن كذلك أصلاً.
    ولإظهار النافذة أثناء البث يكفي الضغط على زرها في شريط المهام (يُصغّرها
    النظام للحظة فنعيدها إلى الشاشة في مكانها الأصلي دون إعادة إيوائها)."""

    SLIVER = 2
    _WAKE_HOLD = 0.30      # ثوانٍ تبقى فيها النافذة ظاهرة/مفعّلة قبل نقلها للحافة
    _PARK_HOLD = 0.25      # ثوانٍ تبقى عند الحافة قبل إعادة المقدمة للنافذة السابقة
    _RETRY_EVERY = 2.0
    _MOVE_TOL = 16

    _HWND_TOPMOST = -1
    _HWND_NOTOPMOST = -2
    _SWP_NOSIZE = 0x0001
    _SWP_NOMOVE = 0x0002
    _SWP_NOACTIVATE = 0x0010
    _GWL_EXSTYLE = -20
    _WS_EX_TOPMOST = 0x00000008
    _SW_SHOWNORMAL = 1
    _SW_SHOWMINIMIZED = 2
    _SW_SHOWMAXIMIZED = 3
    _WPF_RESTORETOMAXIMIZED = 0x0002

    def __init__(self):
        self.ok = False
        self._ct = None
        self._wt = None
        self._u = None
        self._k = None
        self._WP = None
        self._MONITORENUMPROC = None
        self._active = False
        self._hwnd = 0
        self._place = None
        self._orig_topmost = False
        self._park_rect = None
        self._prev_fg = 0
        self._last_try = 0.0
        if not IS_WIN:
            return
        try:
            info = _win_park_native()
            if not info:
                return
            self._ct, self._wt, self._u, self._k, self._WP, self._MONITORENUMPROC = info
            self.ok = True
        except Exception:  # noqa
            self.ok = False

    @property
    def active(self):
        return self._active

    def _rect(self, hwnd):
        r = self._wt.RECT()
        if not self._u.GetWindowRect(int(hwnd), self._ct.byref(r)):
            return None
        return (int(r.left), int(r.top), int(r.right), int(r.bottom))

    def _get_placement(self, hwnd):
        wp = self._WP()
        wp.length = self._ct.sizeof(self._WP)
        if not self._u.GetWindowPlacement(int(hwnd), self._ct.byref(wp)):
            return None
        return wp

    def _make_placement(self, src, show_cmd):
        wp = self._WP()
        wp.length = self._ct.sizeof(self._WP)
        wp.flags = 0
        wp.showCmd = show_cmd
        wp.ptMinPosition = src.ptMinPosition
        wp.ptMaxPosition = src.ptMaxPosition
        wp.rcNormalPosition = src.rcNormalPosition
        return wp

    def _force_fg(self, hwnd):
        """تفعيل نافذة (مع تجاوز قيد Windows على SetForegroundWindow عبر AttachThreadInput)."""
        try:
            u = self._u
            hwnd = int(hwnd)
            if int(u.GetForegroundWindow() or 0) == hwnd:
                return True
            cur = int(self._k.GetCurrentThreadId())
            tids = set()
            fg = int(u.GetForegroundWindow() or 0)
            if fg:
                t = int(u.GetWindowThreadProcessId(fg, None) or 0)
                if t:
                    tids.add(t)
            t = int(u.GetWindowThreadProcessId(hwnd, None) or 0)
            if t:
                tids.add(t)
            tids.discard(cur)
            attached = []
            for t in tids:
                try:
                    if u.AttachThreadInput(cur, t, True):
                        attached.append(t)
                except Exception:  # noqa
                    pass
            try:
                u.BringWindowToTop(hwnd)
                u.SetForegroundWindow(hwnd)
            finally:
                for t in attached:
                    try:
                        u.AttachThreadInput(cur, t, False)
                    except Exception:  # noqa
                        pass
            return int(u.GetForegroundWindow() or 0) == hwnd
        except Exception:  # noqa
            return False

    def _park_xy(self):
        """إحداثيات الإيواء: الحافة اليمنى لأبعد شاشة (خارج كل الشاشات) + شريحة ظاهرة."""
        rects = []
        try:
            def _cb(hmon, hdc, lprc, lparam):
                try:
                    r = lprc.contents
                    rects.append((int(r.left), int(r.top), int(r.right), int(r.bottom)))
                except Exception:  # noqa
                    pass
                return True

            cb = self._MONITORENUMPROC(_cb)
            self._u.EnumDisplayMonitors(None, None, cb, 0)
        except Exception:  # noqa
            rects = []
        if rects:
            _l, t, r, b = max(rects, key=lambda q: (q[2], q[3] - q[1]))
            y = t + 20 if (b - t) > 40 else t + 1
            return r - self.SLIVER, y
        sw = int(self._u.GetSystemMetrics(0))
        return sw - self.SLIVER, 20

    def _do_park(self, hwnd, place):
        u = self._u
        try:
            fg = int(u.GetForegroundWindow() or 0)
            self._prev_fg = fg if (fg and fg != hwnd) else 0

            # 1) استعادة النافذة لحجمها/موضعها قبل التصغير (عادية أو معظّمة)
            show_cmd = (self._SW_SHOWMAXIMIZED if (int(place.flags) & self._WPF_RESTORETOMAXIMIZED)
                        else self._SW_SHOWNORMAL)
            wake = self._make_placement(place, show_cmd)
            if not u.SetWindowPlacement(hwnd, self._ct.byref(wake)):
                u.ShowWindow(hwnd, 9)  # SW_RESTORE
            time.sleep(0.05)
            if u.IsIconic(hwnd):
                u.ShowWindow(hwnd, 9)
                time.sleep(0.05)

            # 2) تفعيلها لحظة لتستأنف البرامج المعتمدة على الرؤية/التفعيل الرسم
            self._force_fg(hwnd)
            time.sleep(self._WAKE_HOLD)

            # 3) نقلها خلف الحافة اليمنى مع إبقاء شريحة ظاهرة وفوق كل النوافذ
            px, py = self._park_xy()
            ok = bool(u.SetWindowPos(hwnd, self._HWND_TOPMOST, px, py, 0, 0,
                                     self._SWP_NOSIZE | self._SWP_NOACTIVATE))
            if not ok:
                ok = bool(u.SetWindowPos(hwnd, self._HWND_TOPMOST, px, py, 0, 0,
                                         self._SWP_NOSIZE))
            if not ok:
                # فشل النقل: أعِد النافذة لحالتها الأصلية (مصغّرة) بدل تركها ظاهرة
                if place is not None:
                    try:
                        u.SetWindowPlacement(hwnd, self._ct.byref(place))
                    except Exception:  # noqa
                        pass
                self._park_rect = None
            else:
                r = self._rect(hwnd)
                if r is not None:
                    self._park_rect = r
                time.sleep(self._PARK_HOLD)

            # 4) إعادة المقدمة إلى النافذة التي كانت مفعّلة قبل الإيواء
            pf = self._prev_fg
            if pf and pf != hwnd and u.IsWindow(pf) and int(u.GetForegroundWindow() or 0) == hwnd:
                try:
                    if not u.SetForegroundWindow(pf):
                        self._force_fg(pf)
                except Exception:  # noqa
                    pass
            return ok
        except Exception:  # noqa
            return False

    def _unpark_to_screen(self, hwnd, place, orig_topmost, activate=True):
        """إخراج النافذة من الإيواء إلى الشاشة في مكانها الأصلي (غير مصغّرة)."""
        self._active = False
        self._place = None
        self._park_rect = None
        self._orig_topmost = False
        self._prev_fg = 0
        self._last_try = 0.0
        try:
            u = self._u
            if not u.IsWindow(hwnd):
                return False
            if not orig_topmost:
                u.SetWindowPos(hwnd, self._HWND_NOTOPMOST, 0, 0, 0, 0,
                               self._SWP_NOMOVE | self._SWP_NOSIZE | self._SWP_NOACTIVATE)
            ok = False
            if place is not None:
                show_cmd = (self._SW_SHOWMAXIMIZED
                            if (int(place.flags) & self._WPF_RESTORETOMAXIMIZED)
                            else self._SW_SHOWNORMAL)
                wp = self._make_placement(place, show_cmd)
                ok = bool(u.SetWindowPlacement(hwnd, self._ct.byref(wp)))
            if not ok:
                u.ShowWindow(hwnd, 9)  # SW_RESTORE
            if activate:
                self._force_fg(hwnd)
            return True
        except Exception:  # noqa
            return False

    def sync(self, hwnd):
        """يتحقق من حالة النافذة ويؤويها إن كانت مصغّرة.

        يرجع: None (لا تغيير) أو 'parked' أو 'restored' أو 'reclaimed' أو 'failed'."""
        if not self.ok:
            return None
        hwnd = int(hwnd)
        u = self._u
        try:
            if not u.IsWindow(hwnd):
                return None
            if self._active and self._hwnd == hwnd:
                if u.IsIconic(hwnd):
                    # غالباً ضغط المستخدم زر النافذة في شريط المهام ليُظهرها (النافذة
                    # المؤواة غير مصغّرة، فالضغط عليها يصغّرها). نُعيدها للشاشة بدل إيواء مجدد.
                    self._unpark_to_screen(hwnd, self._place, self._orig_topmost, activate=True)
                    return "restored"
                r = self._rect(hwnd)
                if r is None:
                    return None
                pr = self._park_rect
                if pr is not None and any(abs(r[i] - pr[i]) > self._MOVE_TOL for i in range(4)):
                    # أعاد المستخدم النافذة أو حرّكها/غيّر حجمها: نتخلى عن الإيواء ونتركها له
                    if not self._orig_topmost:
                        try:
                            u.SetWindowPos(hwnd, self._HWND_NOTOPMOST, 0, 0, 0, 0,
                                           self._SWP_NOMOVE | self._SWP_NOSIZE | self._SWP_NOACTIVATE)
                        except Exception:  # noqa
                            pass
                    self._active = False
                    self._place = None
                    self._park_rect = None
                    self._orig_topmost = False
                    self._prev_fg = 0
                    return "reclaimed"
                return None

            # غير مؤواة: لا نتدخل إلا إذا كانت مصغّرة
            if not u.IsIconic(hwnd):
                return None
            now = time.monotonic()
            if now - self._last_try < self._RETRY_EVERY:
                return None
            self._last_try = now
            place = self._get_placement(hwnd)
            if place is None:
                return "failed"
            try:
                ex = int(u.GetWindowLongW(hwnd, self._GWL_EXSTYLE))
                orig_topmost = bool(ex & self._WS_EX_TOPMOST)
            except Exception:  # noqa
                orig_topmost = False
            if not self._do_park(hwnd, place):
                return "failed"
            self._hwnd = hwnd
            self._place = place
            self._orig_topmost = orig_topmost
            self._active = True
            self._last_try = 0.0
            return "parked"
        except Exception:  # noqa
            return None

    def restore(self, hwnd=None):
        """إعادة النافذة المؤواة إلى حالتها الأصلية (تصغير/موضع/عدم TOPMOST)."""
        if not self.ok or not self._active:
            return False
        h = int(hwnd or self._hwnd)
        place = self._place
        orig_topmost = self._orig_topmost
        self._active = False
        self._place = None
        self._park_rect = None
        self._orig_topmost = False
        self._prev_fg = 0
        self._last_try = 0.0
        try:
            u = self._u
            if not u.IsWindow(h):
                return False
            if not orig_topmost:
                u.SetWindowPos(h, self._HWND_NOTOPMOST, 0, 0, 0, 0,
                               self._SWP_NOMOVE | self._SWP_NOSIZE | self._SWP_NOACTIVATE)
            ok = False
            if place is not None:
                ok = bool(u.SetWindowPlacement(h, self._ct.byref(place)))
            if not ok:
                if place is not None:
                    r = place.rcNormalPosition
                    u.SetWindowPos(h, self._HWND_TOPMOST if orig_topmost else self._HWND_NOTOPMOST,
                                   int(r.left), int(r.top),
                                   int(r.right - r.left), int(r.bottom - r.top),
                                   self._SWP_NOACTIVATE)
                u.ShowWindow(h, 6)  # SW_MINIMIZE
            elif place is not None and int(place.showCmd) == self._SW_SHOWMINIMIZED and not u.IsIconic(h):
                u.ShowWindow(h, 6)
            return True
        except Exception:  # noqa
            return False


class _WinPrintCapture:
    """يلتقط محتوى نافذة ويندوز عبر PrintWindow مع PW_RENDERFULLCONTENT.

    يجلب الصورة من DWM مباشرة فيعمل مع النوافذ المعجّلة بالـ GPU (Chrome / VLC / Electron)
    وحتى لو كانت النافذة خلف نوافذ أخرى، بخلاف gdigrab الذي يعتمد على GDI فيخرج أسود/أبيض.
    الحجم النهائي ثابت (زوجي)؛ إن غُيّر حجم النافذة لاحقاً تُكبَّر/تُصغَّر الصورة إليه تلقائياً."""

    _FLAG = 3  # PW_CLIENTONLY (1) | PW_RENDERFULLCONTENT (2)
    _SRCCOPY = 0x00CC0020

    def __init__(self, hwnd):
        import ctypes
        from ctypes import wintypes as wt

        self._ct = ctypes
        self._wt = wt
        u = ctypes.windll.user32
        g = ctypes.windll.gdi32

        u.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
        u.GetClientRect.restype = wt.BOOL
        u.IsWindow.argtypes = [wt.HWND]
        u.IsWindow.restype = wt.BOOL
        u.GetDC.argtypes = [wt.HWND]
        u.GetDC.restype = wt.HDC
        u.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
        u.PrintWindow.argtypes = [wt.HWND, wt.HDC, wt.UINT]
        u.PrintWindow.restype = wt.BOOL
        self._has_hung = False
        try:
            u.IsHungAppWindow.argtypes = [wt.HWND]
            u.IsHungAppWindow.restype = wt.BOOL
            self._has_hung = True
        except Exception:  # noqa
            pass
        g.CreateCompatibleDC.argtypes = [wt.HDC]
        g.CreateCompatibleDC.restype = wt.HDC
        g.CreateCompatibleBitmap.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]
        g.CreateCompatibleBitmap.restype = wt.HBITMAP
        g.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
        g.SelectObject.restype = wt.HGDIOBJ
        g.DeleteObject.argtypes = [wt.HGDIOBJ]
        g.DeleteObject.restype = wt.BOOL
        g.DeleteDC.argtypes = [wt.HDC]
        g.DeleteDC.restype = wt.BOOL
        g.SetStretchBltMode.argtypes = [wt.HDC, ctypes.c_int]
        g.SetStretchBltMode.restype = ctypes.c_int
        g.StretchBlt.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                 wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.DWORD]
        g.StretchBlt.restype = wt.BOOL
        g.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p,
                                ctypes.c_void_p, wt.UINT]
        g.GetDIBits.restype = ctypes.c_int

        class _BMIH(ctypes.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                        ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                        ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                        ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                        ("biClrImportant", wt.DWORD)]

        class _BI(ctypes.Structure):
            _fields_ = [("bmiHeader", _BMIH), ("bmiColors", wt.DWORD * 3)]

        self._u, self._g = u, g
        self.hwnd = int(hwnd)
        self.last_error = ""
        self._ref_dc = None
        self._src_dc = None
        self._out_dc = None
        self._src_bmp = None
        self._out_bmp = None
        self._src_old = None
        self._out_old = None
        self._cur_w = self._cur_h = 0
        self._w = self._h = 0
        self._buf = None
        self.view = None
        self._bi = _BI()
        self._bi.bmiHeader.biSize = ctypes.sizeof(_BMIH)
        self._bi.bmiHeader.biPlanes = 1
        self._bi.bmiHeader.biBitCount = 32
        self._bi.bmiHeader.biCompression = 0
        self._init_dims()

    def _init_dims(self):
        r = self._wt.RECT()
        if not self._u.GetClientRect(self.hwnd, self._ct.byref(r)):
            self.last_error = "تعذر قراءة حجم النافذة"
            return False
        w, h = int(r.right - r.left), int(r.bottom - r.top)
        w -= w % 2
        h -= h % 2
        if w < 2 or h < 2:
            self.last_error = "النافذة مصغّرة أو حجمها غير صالح"
            return False
        self._ref_dc = self._u.GetDC(None)
        if not self._ref_dc:
            self.last_error = "GetDC فشل"
            return False
        self._src_dc = self._g.CreateCompatibleDC(self._ref_dc)
        self._out_dc = self._g.CreateCompatibleDC(self._ref_dc)
        self._out_bmp = self._g.CreateCompatibleBitmap(self._ref_dc, w, h)
        if not (self._src_dc and self._out_dc and self._out_bmp):
            self.last_error = "تعذر إنشاء ذاكرة الالتقاط"
            return False
        self._out_old = self._g.SelectObject(self._out_dc, self._out_bmp)
        self._w, self._h = w, h
        self._buf = self._ct.create_string_buffer(w * h * 4)
        self.view = memoryview(self._buf)
        self._bi.bmiHeader.biWidth = w
        self._bi.bmiHeader.biHeight = -h
        return True

    def _set_src(self, w, h):
        if self._src_bmp is not None:
            try:
                self._g.SelectObject(self._src_dc, self._src_old)
                self._g.DeleteObject(self._src_bmp)
            except Exception:  # noqa
                pass
            self._src_bmp = None
        bmp = self._g.CreateCompatibleBitmap(self._ref_dc, w, h)
        if not bmp:
            self.last_error = "تعذر حجز صورة النافذة"
            return False
        self._src_bmp = bmp
        self._src_old = self._g.SelectObject(self._src_dc, bmp)
        self._cur_w, self._cur_h = w, h
        return True

    @property
    def size(self):
        return self._w, self._h

    def alive(self):
        try:
            return bool(self._u.IsWindow(self.hwnd))
        except Exception:  # noqa
            return False

    def grab(self):
        """يلتقط إطاراً جديداً في self.view (BGRA). يرجع False لو كانت النافذة مغلقة/مصغّرة/لا تستجيب."""
        if not self._w and not self._init_dims():
            return False
        if not self.alive():
            self.last_error = "النافذة أُغلقت"
            return False
        if self._has_hung:
            try:
                if self._u.IsHungAppWindow(self.hwnd):
                    self.last_error = "النافذة لا تستجيب حالياً"
                    return False
            except Exception:  # noqa
                pass
        r = self._wt.RECT()
        if not self._u.GetClientRect(self.hwnd, self._ct.byref(r)):
            self.last_error = "تعذر قراءة حجم النافذة"
            return False
        cw, ch = int(r.right - r.left), int(r.bottom - r.top)
        cw -= cw % 2
        ch -= ch % 2
        if cw < 2 or ch < 2:
            self.last_error = "النافذة مصغّرة/غير مرئية"
            return False
        if cw != self._cur_w or ch != self._cur_h:
            if not self._set_src(cw, ch):
                return False
        if not self._u.PrintWindow(self.hwnd, self._src_dc, self._FLAG):
            self.last_error = "PrintWindow رفض التقاط النافذة"
            return False
        if cw == self._w and ch == self._h:
            hdc, hbmp = self._src_dc, self._src_bmp
        else:
            # تغيّر حجم النافذة بعد بدء البث: نملأ الإطار بحجم البث الثابت
            try:
                self._g.SetStretchBltMode(self._out_dc, 3)  # COLORONCOLOR
            except Exception:  # noqa
                pass
            if not self._g.StretchBlt(self._out_dc, 0, 0, self._w, self._h,
                                      self._src_dc, 0, 0, cw, ch, self._SRCCOPY):
                self.last_error = "تعذر تحجيم صورة النافذة"
                return False
            hdc, hbmp = self._out_dc, self._out_bmp
        lines = self._g.GetDIBits(hdc, hbmp, 0, self._h,
                                  self._ct.addressof(self._buf),
                                  self._ct.addressof(self._bi), 0)
        if not lines:
            self.last_error = "تعذر تحويل صورة النافذة"
            return False
        return True

    def close(self):
        try:
            if self._src_bmp is not None:
                self._g.SelectObject(self._src_dc, self._src_old)
                self._g.DeleteObject(self._src_bmp)
        except Exception:  # noqa
            pass
        try:
            if self._out_bmp is not None:
                self._g.SelectObject(self._out_dc, self._out_old)
                self._g.DeleteObject(self._out_bmp)
        except Exception:  # noqa
            pass
        try:
            if self._src_dc:
                self._g.DeleteDC(self._src_dc)
            if self._out_dc:
                self._g.DeleteDC(self._out_dc)
            if self._ref_dc:
                self._u.ReleaseDC(None, self._ref_dc)
        except Exception:  # noqa
            pass
        self._src_bmp = self._out_bmp = None
        self._src_dc = self._out_dc = self._ref_dc = None
        self._buf = None
        self.view = None
        self._cur_w = self._cur_h = 0


class _FrameGrabber(threading.Thread):
    """خيط التقاط: يقرأ من الجهاز باستمرار ويحتفظ بأحدث إطار فقط.
    هكذا لا تتأخر قراءة الجهاز أبداً بسبب OCR/التمويه/الكتابة إلى ffmpeg (سبب التقطيع والتهنيج)."""

    def __init__(self, cap, halt, stop_event):
        super().__init__(daemon=True)
        self.cap = cap
        self.halt = halt
        self.stop_event = stop_event
        self.lock = threading.Lock()
        self.frame = None
        self.seq = 0
        self.dead = False

    def seed(self, frame):
        with self.lock:
            self.frame = frame
            self.seq = 1

    def latest(self):
        with self.lock:
            return self.frame, self.seq

    def run(self):
        fails = 0
        while not self.halt.is_set() and not self.stop_event.is_set():
            try:
                ok, f = self.cap.read()
            except Exception:  # noqa
                ok, f = False, None
            if ok and f is not None:
                fails = 0
                with self.lock:
                    self.frame = f
                    self.seq += 1
            else:
                fails += 1
                if fails >= 25:
                    self.dead = True
                    return
                time.sleep(0.2)


def ffmpeg_cfr_args(ffmpeg):
    """الخيار -fps_mode يحتاج ffmpeg 5.1 أو أحدث؛ في النسخ الأقدم نستخدم -vsync."""
    if ffmpeg not in _FF_VER:
        ver = None
        try:
            r = subprocess.run([ffmpeg, "-version"], capture_output=True, text=True, timeout=15,
                               creationflags=NO_WINDOW)
            m = re.search(r"version\s+n?(\d+)\.(\d+)", (r.stdout or "")[:200])
            if m:
                ver = (int(m.group(1)), int(m.group(2)))
        except Exception:
            pass
        _FF_VER[ffmpeg] = ver
    ver = _FF_VER[ffmpeg]
    return ["-vsync", "cfr"] if ver and ver < (5, 1) else ["-fps_mode", "cfr"]


_FF_TQ = {}


def free_udp_port():
    """منفذ UDP حرّ على الحلقة المحلية (للتواصل بين عمليات الصوت والفيديو والدمج)."""
    import socket
    so = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]
    finally:
        so.close()


def ffmpeg_input_tq(ffmpeg):
    """هل يقبل ffmpeg الخيار -thread_queue_size كخيار إدخال؟ (النسخ الحديثة جداً حوّلته إلى خيار إخراج فقط)."""
    if ffmpeg not in _FF_TQ:
        ok = False
        try:
            r = subprocess.run([ffmpeg, "-hide_banner", "-v", "error", "-thread_queue_size", "8",
                                "-f", "lavfi", "-i", "anullsrc", "-t", "0.01", "-f", "null", "-"],
                               capture_output=True, timeout=20, creationflags=NO_WINDOW)
            ok = r.returncode == 0
        except Exception:
            ok = False
        _FF_TQ[ffmpeg] = ok
    return _FF_TQ[ffmpeg]


def parse_res(text):
    m = re.match(r"^\s*(\d+)\s*[xX:*]\s*(\d+)\s*$", text or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def build_vf(s, with_fps=True):
    f = []
    if s.res:
        w, h = s.res
        if s.keep_aspect:
            f.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease")
            f.append(f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2")
            f.append("setsar=1")
        else:
            f.append(f"scale={w}:{h}")
    if with_fps and s.fps:
        f.append(f"fps={s.fps:g}")
    return ",".join(f)


# ----------------------------------------------------------------------------
# أدوات واجهة: خطوط، قوائم كليك يمين، عناصر جاهزة، نوافذ حوار
# ----------------------------------------------------------------------------
_FONTS = {}


def font(size=13, bold=False):
    """خط tkinter عادي (الحجم بالبكسل ويتبع تكبير الشاشة)."""
    key = (size, bold)
    f = _FONTS.get(key)
    if f is None:
        fam = "Segoe UI" if IS_WIN else tkfont.nametofont("TkDefaultFont").actual("family")
        f = _FONTS[key] = tkfont.Font(family=fam, size=-sc(size), weight="bold" if bold else "normal")
    return f


def _default_font():
    return font(13)


def _menu_font():
    return ("Segoe UI", 10) if IS_WIN else None


def _new_menu(parent):
    kw = dict(tearoff=0, bg="#17171b", fg=TEXT, activebackground=ACCENT, activeforeground="#ffffff",
              bd=0, relief="flat")
    f = _menu_font()
    if f:
        kw["font"] = f
    return tk.Menu(parent, **kw)


def add_context_menu(widget):
    """قائمة كليك يمين (قص / نسخ / لصق / تحديد الكل / مسح) لأي حقل إدخال.
    تعمل أيضاً مع Ctrl+V/C/X/A حتى لو كانت لغة لوحة المفاتيح عربية (ويندوز)."""
    inner = getattr(widget, "_entry", widget)

    def selected():
        try:
            a, b = inner.index("sel.first"), inner.index("sel.last")
            return a, b, inner.get()[a:b]
        except tk.TclError:
            return None

    def copy():
        s = selected()
        if s and s[2]:
            inner.clipboard_clear()
            inner.clipboard_append(s[2])

    def cut():
        s = selected()
        if s and s[2]:
            copy()
            inner.delete(s[0], s[1])

    def paste():
        try:
            text = inner.clipboard_get()
        except tk.TclError:
            return
        text = text.replace("\r", "").replace("\n", " ")
        s = selected()
        if s:
            inner.delete(s[0], s[1])
            inner.icursor(s[0])
        inner.insert("insert", text)

    def sel_all():
        inner.select_range(0, "end")
        inner.icursor("end")

    def clear():
        inner.delete(0, "end")

    menu = _new_menu(inner)
    menu.add_command(label="قص", command=cut)
    menu.add_command(label="نسخ", command=copy)
    menu.add_command(label="لصق", command=paste)
    menu.add_separator()
    menu.add_command(label="تحديد الكل", command=sel_all)
    menu.add_command(label="مسح", command=clear)

    def popup(e):
        try:
            if str(inner.cget("state")) == "disabled":
                return
        except tk.TclError:
            pass
        inner.focus_set()
        try:
            menu.tk_popup(e.x_root, e.y_root)
        finally:
            menu.grab_release()

    def on_ctrl(e):
        if not IS_WIN:
            return None
        k = e.keycode
        if k == 86:
            paste()
        elif k == 67:
            copy()
        elif k == 88:
            cut()
        elif k == 65:
            sel_all()
        else:
            return None
        return "break"

    inner.bind("<Button-3>", popup)
    if sys.platform == "darwin":
        inner.bind("<Button-2>", popup)
        inner.bind("<Control-Button-1>", popup)
    inner.bind("<Control-KeyPress>", on_ctrl)


def add_text_menu(text):
    """قائمة كليك يمين للسجل: نسخ / تحديد الكل / مسح السجل."""
    def copy():
        try:
            s = text.get("sel.first", "sel.last")
        except tk.TclError:
            return
        text.clipboard_clear()
        text.clipboard_append(s)

    def sel_all():
        text.tag_add("sel", "1.0", "end-1c")

    def clear():
        text.config(state="normal")
        text.delete("1.0", "end")
        text.config(state="disabled")

    menu = _new_menu(text)
    menu.add_command(label="نسخ", command=copy)
    menu.add_command(label="تحديد الكل", command=sel_all)
    menu.add_separator()
    menu.add_command(label="مسح السجل", command=clear)

    def popup(e):
        try:
            menu.tk_popup(e.x_root, e.y_root)
        finally:
            menu.grab_release()
    text.bind("<Button-3>", popup)
    if sys.platform == "darwin":
        text.bind("<Button-2>", popup)


def cw(n):
    """عرض حقل بالبكسل من عدد الحروف التقريبي."""
    return int(n * 8.5) + 16


def short_file(name, limit=64):
    """تقصير اسم ملف طويل مع إبقاء بدايته ونهايته."""
    s = str(name or "")
    if len(s) <= limit:
        return s
    head = max(8, (limit - 1) // 2)
    tail = max(8, limit - 1 - head)
    return s[:head] + "…" + s[-tail:]


def parse_bitrate_kbps(text):
    """استخراج البِتريت الفعلي (kb/s) من سطر إحصاءات ffmpeg مثل bitrate= 812.3kbits/s."""
    m = re.search(r"bitrate=\s*([0-9]+(?:\.[0-9]+)?)\s*([kKmM])?bits/s", str(text or ""))
    if not m:
        return None
    try:
        val = float(m.group(1))
    except ValueError:
        return None
    if (m.group(2) or "k").lower() == "m":
        val *= 1000.0
    return val if val > 0 else None


# ----------------------------------------------------------------------------
# تعديلات الفيديو لقناة قائمة التشغيل (لوجو + بيانات العرض + إعلان متحرك)
# ----------------------------------------------------------------------------
# اتجاهات حركة سطر الإعلان: (المفتاح المحفوظ في الإعدادات، النص المعروض في القائمة)
OVERLAY_TICKER_DIRS = [
    ("rtl", "من اليمين إلى اليسار"),
    ("ltr", "من اليسار إلى اليمين"),
    ("up", "من الأسفل إلى الأعلى"),
    ("down", "من الأعلى إلى الأسفل"),
]


def default_overlay_config():
    """الإعدادات الافتراضية لتعديلات الفيديو (كلها معطلة حتى يفعّلها المستخدم من زر «التعديلات»)."""
    return {
        "logo": {"enabled": False, "path": "", "x": 20, "y": 20, "scale": 100},
        "info": {
            "enabled": False,
            "name": {"enabled": True, "x": 20, "y": 20, "size": 28, "color": "#ffffff"},
            "next": {"enabled": True, "x": 20, "y": 60, "size": 24, "color": "#ffd166"},
            "countdown": {"enabled": True, "x": 20, "y": 100, "size": 28, "color": "#ff5c5c"},
        },
        "ticker": {"enabled": False, "text": "", "x": 0, "y": 660, "size": 30,
                   "color": "#ffffff", "speed": 120, "direction": "rtl"},
    }


def _ov_bool(v, default=False):
    if isinstance(v, bool):
        return v
    if v is None:
        return default
    if isinstance(v, (int, float)):
        return bool(v)
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "on", "نعم"):
        return True
    if s in ("0", "false", "no", "off", "لا", ""):
        return False
    return default


def _ov_int(v, default, lo, hi):
    try:
        if isinstance(v, bool):
            raise ValueError
        n = int(round(float(str(v).strip())))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def normalize_overlay_color(v, default="#ffffff"):
    """توحيد لون الخط إلى صيغة #rrggbb (يقبل #rgb أو #rrggbb أو بدون #)."""
    s = str(v or "").strip()
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", s)
    if m:
        return "#" + m.group(1).lower()
    m = re.fullmatch(r"#?([0-9a-fA-F]{3})", s)
    if m:
        return "#" + "".join(ch * 2 for ch in m.group(1)).lower()
    return default


def overlay_ff_color(color):
    """تحويل اللون إلى الصيغة التي يقبلها ffmpeg (0xRRGGBB)."""
    return "0x" + normalize_overlay_color(color).lstrip("#")


def normalize_overlay_config(raw):
    """تنظيف/تصحيح إعدادات التعديلات القادمة من settings.json أو من نافذة التعديلات."""
    d = default_overlay_config()
    if not isinstance(raw, dict):
        return d
    lg = raw.get("logo") if isinstance(raw.get("logo"), dict) else {}
    d["logo"] = {
        "enabled": _ov_bool(lg.get("enabled"), False),
        "path": str(lg.get("path") or "").strip(),
        "x": _ov_int(lg.get("x"), 20, -4000, 10000),
        "y": _ov_int(lg.get("y"), 20, -4000, 10000),
        "scale": _ov_int(lg.get("scale"), 100, 1, 500),
    }
    info_raw = raw.get("info") if isinstance(raw.get("info"), dict) else {}
    info = {"enabled": _ov_bool(info_raw.get("enabled"), False)}
    for key in ("name", "next", "countdown"):
        dd = d["info"][key]
        it = info_raw.get(key) if isinstance(info_raw.get(key), dict) else {}
        info[key] = {
            "enabled": _ov_bool(it.get("enabled"), dd["enabled"]),
            "x": _ov_int(it.get("x"), dd["x"], -4000, 10000),
            "y": _ov_int(it.get("y"), dd["y"], -4000, 10000),
            "size": _ov_int(it.get("size"), dd["size"], 4, 400),
            "color": normalize_overlay_color(it.get("color"), dd["color"]),
        }
    d["info"] = info
    tk_raw = raw.get("ticker") if isinstance(raw.get("ticker"), dict) else {}
    dt = d["ticker"]
    dirs = {k for k, _ in OVERLAY_TICKER_DIRS}
    direction = str(tk_raw.get("direction") or "rtl").strip().lower()
    if direction not in dirs:
        direction = "rtl"
    d["ticker"] = {
        "enabled": _ov_bool(tk_raw.get("enabled"), False),
        "text": str(tk_raw.get("text") or "").replace("\r", " ").replace("\n", " ").strip(),
        "x": _ov_int(tk_raw.get("x"), dt["x"], -4000, 10000),
        "y": _ov_int(tk_raw.get("y"), dt["y"], -4000, 10000),
        "size": _ov_int(tk_raw.get("size"), dt["size"], 4, 400),
        "color": normalize_overlay_color(tk_raw.get("color"), dt["color"]),
        "speed": _ov_int(tk_raw.get("speed"), dt["speed"], 1, 3000),
        "direction": direction,
    }
    return d


def overlays_active(ov):
    """هل توجد أي تعديلات مفعّلة فعلياً (لتفعيل فلتر ffmpeg)؟"""
    cfg = normalize_overlay_config(ov)
    return bool(cfg["logo"]["enabled"] or cfg["info"]["enabled"] or cfg["ticker"]["enabled"])


_MEDIA_EXT_RE = re.compile(r"\.(?:mp4|mkv|avi|mov|flv|wmv|webm|ts|m4v|mpg|mpeg|m2ts|mts|3gp|ogv|vob|rm|rmvb)$",
                           re.I)


def overlay_display_name(name):
    """اسم الفيديو المعروض في «بيانات العرض» بدون امتداد الملف (.mp4/.mkv/...)."""
    s = str(name or "").strip()
    if not s:
        return ""
    return _MEDIA_EXT_RE.sub("", s)


def next_playlist_name(order, idx, loop):
    """اسم الملف التالي في قائمة التشغيل (يتجاوز الملفات غير الموجودة) أو None إن لم يوجد."""
    n = len(order or [])
    if n <= 0:
        return None
    limit = n if loop else n - 1
    for step in range(1, limit + 1):
        j = idx + step
        if j >= n:
            if not loop:
                break
            j %= n
        cand = str(order[j])
        if os.path.isfile(cand):
            return os.path.basename(cand)
    return None


def overlay_fontfile():
    """اختيار ملف خط يدعم العربية والإنجليزية إن وُجد."""
    cands = []
    if IS_WIN:
        cands = [r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\tahoma.ttf",
                 r"C:\Windows\Fonts\segoeui.ttf"]
    cands += ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
              "/System/Library/Fonts/Supplemental/Arial.ttf"]
    for p in cands:
        try:
            if os.path.isfile(p):
                return p
        except OSError:
            continue
    return ""


def image_dimensions(path):
    """أبعاد صورة (عرض، ارتفاع) عبر Pillow إن وُجدت أو Tk."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            return int(im.width), int(im.height)
    except Exception:  # noqa
        pass
    try:
        img = tk.PhotoImage(file=path)
        return int(img.width()), int(img.height())
    except Exception:  # noqa
        return None


def _ff_path_quote(p):
    """تهريب مسار داخل فلاتر ffmpeg (علامات اقتباس مفردة + هروب النقطتين)."""
    s = str(p).replace("\\", "/").replace(":", "\\:")
    return "'" + s + "'"


def overlay_countdown_expr(duration):
    """تعبير drawtext لعدّ عكسي حتى نهاية الفيديو بصيغة mm:ss (أو hh:mm:ss للفيديوهات الطويلة)."""
    dur = float(duration)
    rem = f"max(0\\,{dur:g}-t)"
    if dur >= 3600:
        h = f"trunc({rem}/3600)"
        m = f"trunc(mod(trunc({rem}/60)\\,60))"
        s = f"trunc(mod({rem}\\,60))"
        return (f"%{{eif\\:{h}\\:d\\:2}}\\:%{{eif\\:{m}\\:d\\:2}}"
                f"\\:%{{eif\\:{s}\\:d\\:2}}")
    m = f"trunc({rem}/60)"
    s = f"trunc(mod({rem}\\,60))"
    return f"%{{eif\\:{m}\\:d\\:2}}\\:%{{eif\\:{s}\\:d\\:2}}"


def _overlay_drawtext(fontfile, color, size, x, y, textfile=None, text_expr=None):
    """بناء فلتر drawtext واحد (نص من ملف مؤقت أو تعبير، لون، حجم، إحداثيات)."""
    opts = []
    if fontfile:
        opts.append("fontfile=" + _ff_path_quote(fontfile))
    if textfile is not None:
        opts.append("textfile=" + _ff_path_quote(textfile))
    else:
        opts.append("text='" + str(text_expr) + "'")
    opts.append("fontcolor=" + overlay_ff_color(color))
    opts.append("fontsize=" + str(int(size)))
    opts.append("x=" + str(int(x)))
    opts.append("y=" + str(int(y)))
    return "drawtext=" + ":".join(opts)


def _overlay_ticker_drawtext(tk_cfg, textfile, fontfile):
    """فلتر drawtext لسطر الإعلان المتحرك (الحركة عبر تعبير x/y يعتمد على الزمن t)."""
    direction = tk_cfg.get("direction", "rtl")
    speed = int(tk_cfg.get("speed", 120))
    x0, y0 = int(tk_cfg.get("x", 0)), int(tk_cfg.get("y", 660))
    if direction == "rtl":
        x, y = f"'w-mod(t*{speed},w+tw)'", str(y0)
    elif direction == "ltr":
        x, y = f"'-tw+mod(t*{speed},w+tw)'", str(y0)
    elif direction == "up":
        x, y = str(x0), f"'h-mod(t*{speed},h+th)'"
    else:  # down
        x, y = str(x0), f"'-th+mod(t*{speed},h+th)'"
    opts = []
    if fontfile:
        opts.append("fontfile=" + _ff_path_quote(fontfile))
    opts.append("textfile=" + _ff_path_quote(textfile))
    opts.append("fontcolor=" + overlay_ff_color(tk_cfg.get("color", "#ffffff")))
    opts.append("fontsize=" + str(int(tk_cfg.get("size", 30))))
    opts.append("x=" + x)
    opts.append("y=" + y)
    return "drawtext=" + ":".join(opts)


def build_overlay_graph(ov, base_vf="", now_name=None, next_name=None, duration=None,
                        logo_index=1, fontfile=None):
    """بناء فلتر ffmpeg (filter_complex) لتعديلات الفيديو.
    يرجع (graph, temp_files, logo_path)؛ graph = "" إذا لم توجد أي تعديلات مفعّلة.
    - اللوجو: منفذ إدخال إضافي رقم logo_index (صورة) يُكبَّر/يصغَّر ثم يُركَّب فوق الفيديو.
    - بيانات العرض: اسم الفيديو الحالي، اسم الفيديو التالي، وعدّ عكسي حتى نهاية الفيديو (drawtext).
    - الإعلان: سطر نصي متحرك باتجاه محدد (drawtext بإحداثيات متحركة).
    """
    cfg = normalize_overlay_config(ov)
    lg, info, tk_cfg = cfg["logo"], cfg["info"], cfg["ticker"]
    logo_path = ""
    if lg["enabled"] and lg["path"]:
        try:
            if os.path.isfile(lg["path"]):
                logo_path = lg["path"]
        except OSError:
            logo_path = ""
    draw_items = []  # (نوع, بيانات, إعدادات العنصر)
    if info["enabled"]:
        if info["name"]["enabled"] and now_name:
            draw_items.append(("text", overlay_display_name(now_name), info["name"]))
        if info["next"]["enabled"]:
            nxt = overlay_display_name(next_name) if next_name else "—"
            draw_items.append(("text", nxt, info["next"]))
        if info["countdown"]["enabled"] and duration is not None:
            try:
                dur_v = float(duration)
            except (TypeError, ValueError):
                dur_v = 0.0
            if dur_v > 0:
                draw_items.append(("countdown", dur_v, info["countdown"]))
    ticker_on = bool(tk_cfg["enabled"] and str(tk_cfg["text"]).strip())
    if not logo_path and not draw_items and not ticker_on:
        return "", [], ""

    font = overlay_fontfile() if fontfile is None else fontfile
    tmp_files = []
    tmpdir = {"d": None}

    def write_text(s):
        if tmpdir["d"] is None:
            tmpdir["d"] = tempfile.mkdtemp(prefix="udp_ov_")
        p = os.path.join(tmpdir["d"], f"text{len(tmp_files) + 1}.txt")
        txt = str(s).replace("\r", " ").replace("\n", " ").strip()
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(txt)
        tmp_files.append(p)
        return p

    dts = []
    for kind, data, it in draw_items:
        if kind == "countdown":
            dts.append(_overlay_drawtext(font, it["color"], it["size"], it["x"], it["y"],
                                         text_expr=overlay_countdown_expr(data)))
        else:
            tf = write_text(data)
            dts.append(_overlay_drawtext(font, it["color"], it["size"], it["x"], it["y"],
                                         textfile=tf))
    if ticker_on:
        tf = write_text(tk_cfg["text"])
        dts.append(_overlay_ticker_drawtext(tk_cfg, tf, font))

    total = int(bool(base_vf)) + int(bool(logo_path)) + int(bool(dts))
    step = [0]

    def next_label():
        step[0] += 1
        return "[vout]" if step[0] == total else f"[v{step[0]}]"

    parts = []
    cur = "[0:v:0]"
    if base_vf:
        o = next_label()
        parts.append(f"{cur}{base_vf}{o}")
        cur = o
    if logo_path:
        pct = lg["scale"] / 100.0
        k = f"{pct:.4f}".rstrip("0").rstrip(".") or "1"
        parts.append(f"[{int(logo_index)}:v]scale=iw*{k}:ih*{k}[logo]")
        o = next_label()
        parts.append(f"{cur}[logo]overlay=x={lg['x']}:y={lg['y']}:format=auto{o}")
        cur = o
    if dts:
        o = next_label()
        parts.append(cur + ",".join(dts) + o)
        cur = o
    return ";".join(parts), tmp_files, logo_path


def lbl(parent, text="", color=TEXT, size=13, bold=False, **kw):
    return PLabel(parent, text=text, text_color=color, font=font(size, bold), **kw)


def ent(parent, var, width=12, **kw):
    e = PEntry(parent, textvariable=var, width=cw(width), height=30, corner_radius=8,
                     border_width=1, fg_color=FIELD, border_color=BORDER, text_color=TEXT,
                     font=font(13), **kw)
    add_context_menu(e)
    return e


def cmb(parent, var, values, width=12, readonly=False, command=None):
    c = PCombo(parent, variable=var, values=list(values), width=cw(width) + 24, height=30,
                        corner_radius=8, border_width=1, fg_color=FIELD, border_color=BORDER,
                        button_color=BORDER, button_hover_color=ACCENT,
                        dropdown_fg_color="#121216", dropdown_hover_color=ACCENT,
                        dropdown_text_color=TEXT, text_color=TEXT, font=font(13),
                        dropdown_font=font(13), state="readonly" if readonly else "normal",
                        command=command)
    if not readonly:
        add_context_menu(c)
    return c


KINDS = {"primary": (ACCENT, ACCENT_H), "neutral": (GRAY, GRAY_H),
         "green": (GREEN, GREEN_H), "danger": (RED, RED_H)}


def btn(parent, text, command, kind="neutral", width=100, height=30, **kw):
    fg, hv = KINDS[kind]
    return PButton(parent, text=text, command=command, width=width, height=height,
                         corner_radius=8, fg_color=fg, hover_color=hv, text_color="#ffffff",
                         text_color_disabled="#777777", font=font(13, kind != "neutral"), **kw)


def chk(parent, text, var):
    return PCheck(parent, text=text, variable=var, onvalue=True, offvalue=False,
                           checkbox_width=20, checkbox_height=20, corner_radius=5, border_width=2,
                           fg_color=ACCENT, hover_color=ACCENT_H, border_color="#4a4a55",
                           text_color=TEXT, font=font(13))


class Card(PFrame):
    """بطاقة بعنوان؛ ضع المحتوى داخل card.body"""

    def __init__(self, master, title=None, **kw):
        super().__init__(master, fg_color=CARD, border_color=BORDER, border_width=1,
                         corner_radius=12, **kw)
        if title:
            lbl(self, title, color=ACCENT, size=13, bold=True).pack(anchor="w", padx=14, pady=(8, 0))
        self.body = PFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=8, pady=(2, 8))


def _modal(parent, title, message, buttons, entry_initial=None):
    """نافذة حوار سوداء. buttons = [(نص, قيمة, نوع)]. ترجع dict فيه v (الزر) و t (نص الحقل)."""
    root = parent.winfo_toplevel()
    top = PToplevel(root)
    top.title(title)
    top.configure(fg_color=CARD)
    top.resizable(False, False)
    out = {"v": None, "t": None}
    var = tk.StringVar(value=entry_initial or "")

    def close(val):
        out["v"] = val
        out["t"] = var.get()
        top.destroy()

    lbl(top, message, size=13, justify="left", wraplength=440).pack(padx=26, pady=(22, 10))
    if entry_initial is not None:
        e = ent(top, var, width=40)
        e.pack(padx=26, pady=(0, 10), fill="x")
        e.bind("<Return>", lambda ev: close(buttons[0][1]))
        top.after(250, e.focus_set)
    row = PFrame(top, fg_color="transparent")
    row.pack(pady=(4, 18))
    for text, val, kind in buttons:
        btn(row, text, lambda v=val: close(v), kind, width=100).pack(side="left", padx=6)

    top.update_idletasks()
    w, h = top.winfo_reqwidth(), top.winfo_reqheight()
    x = root.winfo_rootx() + max(0, (root.winfo_width() - w) // 2)
    y = root.winfo_rooty() + max(0, (root.winfo_height() - h) // 3)
    top.geometry(f"+{x}+{y}")
    top.transient(root)
    top.protocol("WM_DELETE_WINDOW", lambda: close(None))

    def grab():
        try:
            top.grab_set()
            top.focus_force()
        except tk.TclError:
            pass
    top.after(150, grab)
    top.wait_window()
    return out


def show_msg(parent, title, msg):
    _modal(parent, title, msg, [("حسناً", True, "primary")])


def ask_yes_no(parent, title, msg):
    return bool(_modal(parent, title, msg, [("نعم", True, "danger"), ("لا", False, "neutral")])["v"])


def ask_text(parent, title, prompt, initial=""):
    r = _modal(parent, title, prompt, [("موافق", True, "primary"), ("إلغاء", False, "neutral")],
               entry_initial=initial)
    return r["t"] if r["v"] else None


# ----------------------------------------------------------------------------
# لوحة إعدادات مشتركة (الشبكة + الفيديو + الصوت + وسائط إضافية)
# ----------------------------------------------------------------------------
class SettingsPanel(PFrame):
    def __init__(self, master, port, fps, vb, res, keep_aspect):
        super().__init__(master, fg_color=BG, corner_radius=0)
        v = self.v = SimpleNamespace()
        v.ip = tk.StringVar(value="224.2.2.2")
        v.port = tk.StringVar(value=str(port))
        v.ttl = tk.StringVar(value="16")
        v.pkt = tk.StringVar(value="1316")

        v.vcodec = tk.StringVar(value="libx264")
        v.res = tk.StringVar(value=res)
        v.fps = tk.StringVar(value=fps)
        v.vb = tk.StringVar(value=str(vb))
        v.auto_rate = tk.BooleanVar(value=True)
        v.maxrate = tk.StringVar(value=str(vb))
        v.bufsize = tk.StringVar(value=str(vb * 2))
        v.preset = tk.StringVar(value="veryfast")
        v.tune = tk.StringVar(value="zerolatency")
        v.profile = tk.StringVar(value="main")
        v.gop = tk.StringVar(value="40")
        v.cfr = tk.BooleanVar(value=True)
        v.keep_aspect = tk.BooleanVar(value=keep_aspect)

        v.noaudio = tk.BooleanVar(value=False)
        v.acodec = tk.StringVar(value="aac")
        v.ab = tk.StringVar(value="128")
        v.ar = tk.StringVar(value="44100")
        v.ac = tk.StringVar(value="2")
        self.extra = tk.StringVar()

        left = PFrame(self, fg_color=BG, corner_radius=0)
        left.pack(side="left", anchor="n")
        right = PFrame(self, fg_color=BG, corner_radius=0)
        right.pack(side="left", fill="x", expand=True, anchor="n", padx=(8, 0))

        # --- الشبكة
        net = Card(left, "الشبكة (الوجهة)")
        net.pack(fill="x", pady=(0, 6))
        b = net.body
        self._field(b, 0, 0, "عنوان IP", v.ip, width=14)
        self._field(b, 0, 1, "البورت", v.port, width=7)
        self._field(b, 1, 0, "TTL", v.ttl, width=14)
        self._field(b, 1, 1, "حجم الحزمة", v.pkt, width=7)
        lbl(b, "224.2.2.2 (Multicast) أو IP جهاز محدد (Unicast)", MUTED, 11).grid(
            row=2, column=0, columnspan=4, sticky="w", padx=8, pady=(0, 2))

        # --- الصوت
        aud = Card(left, "الصوت")
        aud.pack(fill="x")
        b = aud.body
        self._field(b, 0, 0, "Bitrate (k)", v.ab, ["64", "96", "128", "192", "256"], 7)
        self._field(b, 0, 1, "التردد Hz", v.ar, ["22050", "44100", "48000"], 7)
        self._field(b, 1, 0, "القنوات", v.ac, ["1", "2"], 7)
        self._field(b, 2, 0, "الترميز", v.acodec, AUDIO_CODECS, 9)
        lbl(b, "mp2 الأخف والأكثر توافقاً مع UDP/TS • opus يتطلب 48000Hz (يُضبط تلقائياً)", MUTED, 11).grid(
            row=3, column=0, columnspan=4, sticky="w", padx=8, pady=(0, 2))
        chk(b, "بدون صوت", v.noaudio).grid(row=1, column=2, columnspan=2, sticky="w", padx=8, pady=4)

        # --- الفيديو
        vid = Card(right, "الفيديو")
        vid.pack(fill="x", pady=(0, 6))
        b = vid.body
        self._field(b, 0, 0, "الترميز", v.vcodec, VIDEO_CODECS, 11)
        self._field(b, 0, 1, "الدقة", v.res, RES_VALUES, 10)
        self._field(b, 0, 2, "الفريم FPS", v.fps, FPS_VALUES, 7)
        self._field(b, 1, 0, "Bitrate (k)", v.vb, None, 11)
        self.e_max = self._field(b, 1, 1, "Maxrate (k)", v.maxrate, None, 10)
        self.e_buf = self._field(b, 1, 2, "Bufsize (k)", v.bufsize, None, 7)
        self._field(b, 2, 0, "Preset", v.preset, PRESETS, 11)
        self._field(b, 2, 1, "Tune", v.tune, TUNES, 10)
        self._field(b, 2, 2, "Profile", v.profile, PROFILES, 7)
        self._field(b, 3, 0, "GOP", v.gop, None, 11)
        row = PFrame(b, fg_color="transparent")
        row.grid(row=4, column=0, columnspan=6, sticky="w", padx=4, pady=(2, 2))
        chk(row, "Max/Buf تلقائي", v.auto_rate).pack(side="left", padx=6)
        chk(row, "فريم ثابت (cfr)", v.cfr).pack(side="left", padx=6)
        chk(row, "الحفاظ على النسبة", v.keep_aspect).pack(side="left", padx=6)

        # --- وسائط إضافية
        ex = Card(right, "وسائط ffmpeg إضافية للإخراج (اختياري)")
        ex.pack(fill="x")
        e = ent(ex.body, self.extra, width=40)
        e.pack(fill="x", padx=6, pady=4)

        v.vb.trace_add("write", self._sync_rate)
        v.auto_rate.trace_add("write", self._sync_rate)
        self._sync_rate()

    def _field(self, parent, r, c, text, var, values=None, width=10):
        lbl(parent, text, MUTED, 12).grid(row=r, column=c * 2, sticky="e", padx=(8, 4), pady=4)
        w = cmb(parent, var, values, width) if values else ent(parent, var, width)
        w.grid(row=r, column=c * 2 + 1, sticky="w", padx=(0, 6), pady=4)
        return w

    def _sync_rate(self, *_):
        auto = self.v.auto_rate.get()
        state = "disabled" if auto else "normal"
        self.e_max.configure(state=state)
        self.e_buf.configure(state=state)
        if auto:
            try:
                vb = int(self.v.vb.get())
                self.v.maxrate.set(str(vb))
                self.v.bufsize.set(str(vb * 2))
            except ValueError:
                pass

    def snapshot(self, ffmpeg=None):
        """يقرأ كل القيم ويتحقق منها ويرجع كائناً جاهزاً للاستخدام داخل الـ thread."""
        v = self.v

        def num(var, name, cast=int, minv=1):
            try:
                x = cast(str(var.get()).strip())
            except ValueError:
                raise ValueError(f"قيمة غير صحيحة في الحقل: {name}")
            if x < minv:
                raise ValueError(f"قيمة غير صحيحة في الحقل: {name}")
            return x

        ip = v.ip.get().strip()
        if not ip:
            raise ValueError("أدخل عنوان IP")
        port = num(v.port, "البورت")
        if port > 65535:
            raise ValueError("البورت يجب أن يكون بين 1 و 65535")
        ttl = num(v.ttl, "TTL", minv=0)
        pkt = num(v.pkt, "حجم الحزمة", minv=188)
        vb = num(v.vb, "بت ريت الفيديو")
        maxrate = num(v.maxrate, "Maxrate")
        bufsize = num(v.bufsize, "Bufsize")
        gop = num(v.gop, "GOP")

        fps_txt = v.fps.get().strip()
        fps = None if fps_txt in (ORIG, "") else num(v.fps, "الفريم", float)

        res_txt = v.res.get().strip()
        if res_txt in (ORIG, ""):
            res = None
        else:
            res = parse_res(res_txt)
            if not res:
                raise ValueError("الدقة يجب أن تكون بالشكل 1280x720 أو 'الأصلي'")
            if res[0] % 2 or res[1] % 2:
                raise ValueError("الدقة يجب أن تكون أرقاماً زوجية")

        codec = v.vcodec.get().strip() or "libx264"
        va = ["-c:v", codec]
        if codec in ("libx264", "libx265"):
            if v.preset.get().strip():
                va += ["-preset", v.preset.get().strip()]
            if v.tune.get().strip() not in ("", "none"):
                va += ["-tune", v.tune.get().strip()]
        prof = v.profile.get().strip()
        if prof not in ("", "auto"):
            is_hevc = "265" in codec or "hevc" in codec.lower()
            allowed = ("main", "main10") if is_hevc else ("baseline", "main", "high")
            if prof not in allowed:
                raise ValueError(f"البروفايل '{prof}' لا يناسب الترميز {codec}.\nاختر auto أو main.")
            va += ["-profile:v", prof]
        va += ["-pix_fmt", "yuv420p", "-b:v", f"{vb}k", "-maxrate", f"{maxrate}k",
               "-bufsize", f"{bufsize}k", "-g", str(gop)]
        if v.cfr.get():
            va += ffmpeg_cfr_args(ffmpeg or "ffmpeg")

        ar = ac = None
        if v.noaudio.get():
            aa = ["-an"]
        else:
            ab = num(v.ab, "بت ريت الصوت")
            ar = num(v.ar, "تردد الصوت")
            ac = num(v.ac, "قنوات الصوت")
            acodec = v.acodec.get().strip() or "aac"
            if acodec == "libopus" and ar not in (8000, 12000, 16000, 24000, 48000):
                ar = 48000  # opus لا يقبل 44100
            aa = ["-c:a", acodec, "-b:a", f"{ab}k", "-ar", str(ar), "-ac", str(ac)]

        return SimpleNamespace(
            ip=ip, port=port,
            url=f"udp://{ip}:{port}?ttl={ttl}&pkt_size={pkt}",
            vargs=va, aargs=aa, res=res, fps=fps, ar=ar, ac=ac,
            keep_aspect=v.keep_aspect.get(), noaudio=v.noaudio.get())


# ----------------------------------------------------------------------------
# قناة أساسية مشتركة
# ----------------------------------------------------------------------------
class BaseTab(PFrame):
    LABEL = "قناة"
    ROW_TEXT = "القناة:"
    ADD_TEXT = "+ إضافة"
    DEL_TEXT = "حذف"
    DEFAULT_PORT = 1025
    DEFAULT_FPS = "25"
    DEFAULT_VB = 1500
    DEFAULT_RES = ORIG
    DEFAULT_ASPECT = True

    def __init__(self, master, app, port=None, name=""):
        super().__init__(master, fg_color=BG, corner_radius=0)
        self.app = app
        self.ch_name = name or self.LABEL
        self.manager = None
        self.q = queue.Queue()
        self.proc = None
        self.proc2 = None  # عملية ثانية (الإرسال) في وضع البث المتصل
        self.extra_procs = []  # عمليات مساعدة (صوت منفصل + دمج)
        self.running = False
        self._restore_running = False  # كانت تعمل قبل إغلاق البرنامج (لاستئنافها تلقائياً عند الفتح)
        self.endpoint = None
        self.stop_event = threading.Event()
        self.skip_event = threading.Event()
        self.status_var = tk.StringVar(value="○ متوقف")
        self.stat_var = tk.StringVar(value="")
        self.now_var = tk.StringVar(value="—")
        # تعديلات الفيديو (لوجو / بيانات العرض / إعلان) — تُدار من زر «✎ التعديلات»
        self._ov = default_overlay_config()
        self._edits_dlg = None
        self._ov_tmp = []

        opt = PFrame(self, fg_color=BG, corner_radius=0)
        opt.pack(fill="x", pady=(2, 6))
        self.build_options(opt)

        ctl = PFrame(self, fg_color=BG, corner_radius=0)
        ctl.pack(fill="x", pady=(8, 2))
        self.btn_start = btn(ctl, "▶  بدء البث", self.start, "green", width=130, height=36)
        self.btn_start.pack(side="left", padx=(0, 6))
        self.btn_stop = btn(ctl, "■  إيقاف", self.stop, "danger", width=110, height=36, state="disabled")
        self.btn_stop.configure(fg_color="#3a1c1c")
        self.btn_stop.pack(side="left", padx=3)
        # زر «التعديلات» بجانب زر الإيقاف في كل الصفحات (يفتح نافذة اللوجو/بيانات العرض/الإعلان)
        self.btn_edits = btn(ctl, "✎  التعديلات", self.open_edits, "primary", width=110, height=36)
        self.btn_edits.pack(side="left", padx=3)
        self.build_controls(ctl)
        self.status_lbl = lbl(ctl, textvariable=self.status_var, color=MUTED, size=14, bold=True)
        self.status_lbl.pack(side="left", padx=14)
        lbl(ctl, "الحالي:", MUTED, 12).pack(side="left")
        lbl(ctl, textvariable=self.now_var, color=OK_COLOR, size=12).pack(side="left", padx=5)

        lbl(self, textvariable=self.stat_var, color=MUTED, size=11, anchor="w").pack(fill="x", padx=4)

        # الإعدادات تحت أزرار التحكم مباشرة
        self.settings = SettingsPanel(self, port or self.DEFAULT_PORT, self.DEFAULT_FPS,
                                      self.DEFAULT_VB, self.DEFAULT_RES, self.DEFAULT_ASPECT)
        self.settings.pack(fill="x", pady=(8, 0))

        # سجل التشغيل (بيانات الترمنل والأخطاء) في أسفل الصفحة
        lf = PFrame(self, fg_color=CARD, border_color=BORDER, border_width=1, corner_radius=12)
        lf.pack(fill="x", pady=(8, 0))
        # tk.Text الأصلي (أسرع بكثير من CTkTextbox عند السجل الطويل)
        self.log = tk.Text(lf, height=8, wrap="word", state="disabled", bg="#050507", fg="#c9d1d9",
                           bd=0, highlightthickness=0, relief="flat", padx=10, pady=8,
                           selectbackground=ACCENT, insertbackground="#ffffff",
                           font=("Consolas", 10) if IS_WIN else "TkFixedFont")
        self.log.tag_config("cmd", foreground="#7ee787")
        self.log.tag_config("err", foreground="#ff7b72")
        sb = PScrollbar(lf, command=self.log.yview, width=12)
        self.log.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y", padx=(0, 3), pady=8)
        self.log.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        add_text_menu(self.log)

        self._pump_job = self.after(150, self.pump)

    # ---- نقاط التخصيص
    def build_options(self, parent):
        pass

    def build_controls(self, parent):
        pass

    def on_running_changed(self, running):
        pass

    def on_now_changed(self, value):
        """يُستدعى عند تغيّر اسم الملف/المصدر الحالي للقناة (تُستخدم لتحديث صف القناة فقط)."""
        pass

    def on_stat_changed(self, value):
        """يُستدعى عند تغيّر سطر إحصاءات ffmpeg للقناة (FPS/البيتريت...) لتحديث صف القناة فقط."""
        pass

    # ---- تعديلات الفيديو (لوجو / بيانات العرض / إعلان) — مشتركة بين كل الصفحات
    def open_edits(self):
        """فتح نافذة «التعديلات» (اللوجو / بيانات العرض / إعلان) الخاصة بهذه القناة."""
        dlg = getattr(self, "_edits_dlg", None)
        if dlg is not None:
            try:
                if dlg.winfo_exists():
                    if dlg.state() == "withdrawn":
                        dlg.reload()   # نافذة مخفية محفوظة: نحدّث قيمها من إعدادات القناة ونعرضها فوراً
                    dlg.show()
                    return
            except Exception:  # noqa
                pass
        try:
            self._edits_dlg = PlaylistEditsDialog(self)
        except Exception as e:  # noqa
            show_msg(self, "التعديلات", f"تعذر فتح نافذة التعديلات:\n{e}")

    def overlay_config(self):
        """نسخة نظيفة من إعدادات تعديلات الفيديو المحفوظة لهذه القناة."""
        return normalize_overlay_config(getattr(self, "_ov", None))

    def set_overlay_config(self, cfg):
        """حفظ إعدادات تعديلات الفيديو (تُستخدم عند بدء البث وتُحفظ في settings.json)."""
        self._ov = normalize_overlay_config(cfg)

    def _cleanup_overlay_tmp(self):
        """حذف الملفات المؤقتة لنصوص الفلاتر بعد انتهاء الترميز."""
        paths = list(getattr(self, "_ov_tmp", []) or [])
        self._ov_tmp = []
        dirs = set()
        for p in paths:
            try:
                if p and os.path.exists(p):
                    os.remove(p)
            except OSError:
                pass
            try:
                dirs.add(os.path.dirname(p))
            except Exception:  # noqa
                pass
        for d in dirs:
            try:
                if os.path.basename(d).startswith("udp_ov_"):
                    os.rmdir(d)
            except OSError:
                pass

    def _build_overlay(self, base_vf, now_name=None, next_name=None, duration=None, logo_index=1):
        """بناء فلتر تعديلات الفيديو وتسجيل الملفات المؤقتة لتنظيفها بعد الترميز.
        يرجع (graph, logo_path)؛ graph = "" إذا لم تكن هناك تعديلات مفعّلة."""
        graph, tmp_files, logo_path = build_overlay_graph(
            self.overlay_config(), base_vf, now_name, next_name, duration,
            logo_index=logo_index, fontfile=None)
        if tmp_files:
            self._ov_tmp = list(getattr(self, "_ov_tmp", []) or []) + list(tmp_files)
        return graph, logo_path

    # ---- حفظ/استرجاع الإعدادات (القيم الإضافية غير المخزّنة في متغيرات tk)
    def extra_settings(self):
        """قيم إضافية خاصة بالقناة تُحفظ في settings.json (تُعاد كتابتها في الفئات الفرعية)."""
        return {"overlay": self.overlay_config()}

    def apply_extra_settings(self, data):
        """استرجاع القيم الإضافية المحفوظة (data = قاموس قد يكون فارغاً/ناقصاً)."""
        if isinstance(data, dict):
            ov = data.get("overlay")
            if isinstance(ov, dict):
                self._ov = normalize_overlay_config(ov)
            else:
                self._ov = default_overlay_config()

    def collect(self):
        cfg = SimpleNamespace()
        cfg.ffmpeg = self.app.ffmpeg.get().strip() or "ffmpeg"
        cfg.ytdlp = self.app.ytdlp.get().strip() or "yt-dlp"
        if not tool_exists(cfg.ffmpeg):
            raise ValueError("لم يتم العثور على ffmpeg. حدد مساره من أعلى النافذة أو أضفه إلى PATH.")
        cfg.s = self.settings.snapshot(cfg.ffmpeg)
        try:
            cfg.extra = split_args(self.settings.extra.get())
        except ValueError:
            raise ValueError("الوسائط الإضافية غير صحيحة (علامات اقتباس ناقصة)")
        ov = self.overlay_config()
        lg = ov["logo"]
        if lg["enabled"]:
            if not lg["path"]:
                raise ValueError("فعّلت اللوجو في «التعديلات» لكن لم تختر ملف صورة. اختر صورة للوجو أو ألغِ تفعيله.")
            if not os.path.isfile(lg["path"]):
                raise ValueError(f"ملف اللوجو غير موجود:\n{lg['path']}\nاختر صورة أخرى من زر «التعديلات».")
        self._ov = ov
        return cfg

    def run_job(self, cfg):
        raise NotImplementedError

    # ---- التحكم
    def start(self, quiet=False):
        self._restore_running = False
        if self.running:
            return
        try:
            cfg = self.collect()
        except ValueError as e:
            if quiet:
                self.q.put(("log", f"تعذر بدء البث تلقائياً: {e}"))
                try:
                    self.app._note(f"تعذر استئناف «{self.ch_name}»: {e}")
                except Exception:  # noqa
                    pass
            else:
                show_msg(self, "خطأ", str(e))
            return
        ep = (cfg.s.ip, cfg.s.port)
        for t in self.app.tabs:
            if t is not self and t.running and t.endpoint == ep:
                msg = f"قناة أخرى تبث حالياً على {ep[0]}:{ep[1]}\nغيّر البورت أو العنوان."
                if quiet:
                    self.q.put(("log", "تعذر بدء البث تلقائياً: " + msg.replace("\n", " — ")))
                    try:
                        self.app._note(f"تعذر استئناف «{self.ch_name}»: تعارض بورت {ep[1]}")
                    except Exception:  # noqa
                        pass
                else:
                    show_msg(self, "تعارض", msg)
                return
        self.endpoint = ep
        self.stop_event.clear()
        self.skip_event.clear()
        self.set_running(True)
        self.stat_var.set("")
        threading.Thread(target=self._worker, args=(cfg,), daemon=True).start()

    def _worker(self, cfg):
        try:
            self.run_job(cfg)
        except Exception as e:  # noqa
            self.q.put(("log", f"خطأ: {e}"))
        finally:
            self.q.put(("now", "—"))
            self.q.put(("stat", ""))
            self.q.put(("state", False))

    def stop(self):
        self._restore_running = False
        self.stop_event.set()
        self.terminate_proc()

    def terminate_proc(self):
        """يوقف كل العمليات التابعة للقناة (المرمّز + عملية الإرسال إن وُجدت)."""
        self._term(self.proc)
        self._term(self.proc2)
        for xp in list(getattr(self, "extra_procs", [])):
            self._term(xp)

    def _term(self, p):
        if p and p.poll() is None:
            try:
                p.terminate()
            except OSError:
                pass

            def killer():
                try:
                    p.wait(3)
                except subprocess.TimeoutExpired:
                    try:
                        p.kill()
                    except OSError:
                        pass
            threading.Thread(target=killer, daemon=True).start()

    def run_proc(self, cmd):
        """يشغّل أمراً ويبث مخرجاته للسجل. يرجع كود الخروج."""
        self.q.put(("log", "$ " + fmt_cmd(cmd)))
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                 errors="replace", bufsize=1, creationflags=PROC_FLAGS)
        except OSError as e:
            self.q.put(("log", f"تعذر التشغيل: {e}"))
            return -1
        self.proc = p
        if self.stop_event.is_set():
            self.terminate_proc()
        for line in p.stdout:
            line = line.strip()
            if not line:
                continue
            if line.startswith("frame=") or line.startswith("size="):
                self.q.put(("stat", line))
            else:
                self.q.put(("log", line))
        rc = p.wait()
        self.proc = None
        return rc

    # ---- الواجهة
    def set_running(self, r):
        self.running = r
        self.btn_start.configure(state="disabled" if r else "normal", fg_color="#1c2e22" if r else GREEN)
        self.btn_stop.configure(state="normal" if r else "disabled", fg_color=RED if r else "#3a1c1c")
        self.status_var.set("● يعمل" if r else "○ متوقف")
        self.status_lbl.configure(text_color=OK_COLOR if r else MUTED)
        self.on_running_changed(r)
        self.app.refresh_title(self)
        try:
            self.app.schedule_autosave()
        except Exception:  # noqa
            pass

    def destroy(self):
        # إغلاق نافذة التعديلات إن كانت مفتوحة لهذه القناة
        dlg = getattr(self, "_edits_dlg", None)
        if dlg is not None:
            try:
                if dlg.winfo_exists():
                    dlg.destroy()
            except Exception:  # noqa
                pass
            self._edits_dlg = None
        self._cleanup_overlay_tmp()
        # إلغاء مؤقّت pump قبل حذف القناة حتى لا يُستدعى على عنصر محذوف (استرجاع الافتراضيات/إعادة بناء القنوات)
        job = getattr(self, "_pump_job", None)
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:  # noqa
                pass
            self._pump_job = None
        super().destroy()

    def pump(self):
        self._pump_job = None
        try:
            if not self.winfo_exists():
                return
        except Exception:  # noqa
            return
        logs = []
        last_stat = None
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    logs.append(val)
                elif kind == "stat":
                    last_stat = val
                elif kind == "now":
                    val = str(val)[:220]
                    if self.now_var.get() != val:
                        self.now_var.set(val)
                        self.on_now_changed(val)
                elif kind == "state":
                    self.set_running(val)
        except queue.Empty:
            pass
        if last_stat is not None:
            sval = last_stat[:140]
            if self.stat_var.get() != sval:
                self.stat_var.set(sval)
                self.on_stat_changed(sval)
        if logs:
            self.append_logs(logs[-300:])
        self._pump_job = self.after(150, self.pump)

    def append_logs(self, lines):
        self.log.config(state="normal")
        for text in lines:
            low = text.lower()
            if text.startswith("$ "):
                tag = "cmd"
            elif "error" in low or "خطأ" in text or "failed" in low or "فشل" in text or "تعذر" in text:
                tag = "err"
            else:
                tag = ""
            self.log.insert("end", text + "\n", tag)
        total = int(self.log.index("end-1c").split(".")[0])
        if total > 600:
            self.log.delete("1.0", f"{total - 600}.0")
        self.log.see("end")
        self.log.config(state="disabled")


# ----------------------------------------------------------------------------
# قناة شاشة
# ----------------------------------------------------------------------------
class WindowPickerDialog(PToplevel):
    """نافذة اختيار نافذة سطح مكتب معيّنة لبث الشاشة (بدلاً من الشاشة كاملة)."""

    def __init__(self, tab):
        super().__init__(tab.winfo_toplevel())
        self.withdraw()
        self.tab = tab
        self.result = None
        self._wins = []
        self._filtered = []
        self.configure(fg_color=BG)
        self.title("اختيار نافذة للبث")
        try:
            self.transient(tab.winfo_toplevel())
        except Exception:  # noqa
            pass
        self._win_w = 780
        self._win_h = 480
        self.minsize(560, 360)

        top = Card(self, "النافذة المطلوب بثّها")
        top.pack(fill="x", padx=12, pady=(10, 4))
        b = top.body
        lbl(b, "اختر أي نافذة ظاهرة (متصفح، مشغّل وسائط، أي برنامج...) حتى لو كانت خلف نوافذ أخرى. "
               "يُبَث محتوى النافذة فقط دون بقية الشاشة، والنوافذ المصغّرة تُستعاد تلقائياً عند بدء البث.",
            MUTED, 11, wraplength=720).pack(anchor="w", padx=8, pady=(2, 4))

        r = PFrame(b, fg_color="transparent")
        r.pack(fill="x", padx=8, pady=(2, 4))
        lbl(r, "بحث:", MUTED, 12).pack(side="left", padx=(0, 4))
        self.q_var = tk.StringVar()
        ent(r, self.q_var, 30).pack(side="left")
        btn(r, "تحديث القائمة", self.refresh, "neutral", width=120).pack(side="right")

        lf = PFrame(self, fg_color=CARD, border_color=BORDER, border_width=1, corner_radius=12)
        lf.pack(fill="both", expand=True, padx=12, pady=4)
        self.lb = tk.Listbox(lf, height=10, selectmode="browse", activestyle="none",
                             bg="#050507", fg=TEXT, selectbackground=ACCENT,
                             selectforeground="#ffffff", bd=0, highlightthickness=0,
                             relief="flat", exportselection=False,
                             font=font(12))
        sb = PScrollbar(lf, command=self.lb.yview, width=12)
        self.lb.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y", padx=(0, 3), pady=8)
        self.lb.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        self.lb.bind("<<ListboxSelect>>", lambda e: self._update_sel())
        self.lb.bind("<Double-Button-1>", lambda e: self._choose())
        self.lb.bind("<Return>", lambda e: self._choose())

        self.sel_var = tk.StringVar(value="")
        lbl(self, textvariable=self.sel_var, color=MUTED, size=11, anchor="w",
            wraplength=740).pack(fill="x", padx=16, pady=(0, 4))

        bar = PFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=12, pady=(0, 10))
        btn(bar, "اختيار هذه النافذة", self._choose, "green", width=160, height=34).pack(side="left")
        btn(bar, "إلغاء", self._cancel, "neutral", width=90, height=34).pack(side="left", padx=8)

        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda e: self._cancel())
        self.q_var.trace_add("write", lambda *a: self._fill(None))
        self.refresh(select_hwnd=tab.win_hwnd.get())
        self.show()
        self.after(150, self._grab)
        self.wait_window(self)

    def show(self):
        root = self.tab.winfo_toplevel()
        try:
            self.update_idletasks()
            w, h = sc(self._win_w), sc(self._win_h)
            x = root.winfo_rootx() + max(0, (root.winfo_width() - w) // 2)
            y = root.winfo_rooty() + max(0, (root.winfo_height() - h) // 3)
            self.geometry(f"{self._win_w}x{self._win_h}+{x}+{y}")
            self.deiconify()
            self.lift()
            self.focus_force()
        except Exception:  # noqa
            pass

    def _grab(self):
        try:
            self.grab_set()
            self.focus_force()
            self.lb.focus_set()
        except tk.TclError:
            pass

    def _cancel(self):
        self.result = None
        try:
            self.destroy()
        except tk.TclError:
            pass

    def refresh(self, select_hwnd=None):
        self._wins = _win_enum_windows()
        self._fill(select_hwnd)

    def _fill(self, select_hwnd=None):
        q = self.q_var.get().strip().lower()
        self._filtered = [w for w in self._wins
                          if not q or q in w["title"].lower() or q in str(w["hwnd"])]
        self.lb.delete(0, "end")
        sel_idx = None
        if not self._filtered:
            self.lb.insert("end", "   (لا توجد نوافذ مطابقة — اضغط «تحديث القائمة»)")
        for i, w in enumerate(self._filtered):
            mark = "   [مصغّرة — ستُستعاد عند البث]" if w["minimized"] else ""
            self.lb.insert("end", f"  {w['title']}    ({w['w']}×{w['h']}){mark}   #{w['hwnd']}")
            if select_hwnd not in (None, "") and str(w["hwnd"]) == str(select_hwnd):
                sel_idx = i
        if sel_idx is None and self._filtered:
            sel_idx = 0
        if sel_idx is not None:
            self.lb.selection_clear(0, "end")
            self.lb.selection_set(sel_idx)
            self.lb.activate(sel_idx)
            self.lb.see(sel_idx)
            self._update_sel()
        else:
            self.sel_var.set("" if self._wins else "لا توجد نوافذ ظاهرة حالياً.")

    def _update_sel(self):
        cur = self.lb.curselection()
        if not cur or not self._filtered:
            self.sel_var.set("")
            return
        i = int(cur[0])
        if i < 0 or i >= len(self._filtered):
            self.sel_var.set("")
            return
        w = self._filtered[i]
        st = "مصغّرة — ستُستعاد عند بدء البث" if w["minimized"] else "ظاهرة"
        self.sel_var.set(f"{w['title']}   |   {w['w']}×{w['h']}   |   HWND {w['hwnd']}   |   {st}")

    def _choose(self):
        cur = self.lb.curselection()
        if not cur or not self._filtered:
            return
        i = int(cur[0])
        if i < 0 or i >= len(self._filtered):
            return
        self.result = self._filtered[i]
        try:
            self.destroy()
        except tk.TclError:
            pass


class ScreenTab(BaseTab):
    LABEL = "شاشة"
    ROW_TEXT = "قناة الشاشة:"
    ADD_TEXT = "+ إضافة قناة"
    DEL_TEXT = "حذف القناة"
    DEFAULT_PORT = 1025
    DEFAULT_FPS = "20"
    DEFAULT_VB = 1500
    DEFAULT_RES = "1280x720"
    DEFAULT_ASPECT = False

    def build_options(self, parent):
        card = Card(parent, "التقاط الشاشة")
        card.pack(fill="x")
        box = card.body
        self.draw_mouse = tk.BooleanVar(value=True)
        self.adev = tk.StringVar()
        self.display = tk.StringVar(value=":0.0")
        self.rx, self.ry, self.rw, self.rh = (tk.StringVar() for _ in range(4))
        # التقاط نافذة محددة فقط (بدلاً من الشاشة/المنطقة)
        self.use_window = tk.BooleanVar(value=False)
        self.win_title = tk.StringVar(value="")
        self.win_hwnd = tk.StringVar(value="")
        self._win_display = tk.StringVar(value="— (لم تُختر نافذة)")
        self.win_title.trace_add("write", lambda *a: self._update_win_label())
        self.win_hwnd.trace_add("write", lambda *a: self._update_win_label())

        r1 = PFrame(box, fg_color="transparent")
        r1.pack(fill="x", pady=2)
        chk(r1, "إظهار المؤشر (الماوس — للشاشة/المنطقة)", self.draw_mouse).pack(side="left", padx=8)
        if not IS_WIN:
            lbl(r1, "DISPLAY:", MUTED, 12).pack(side="left", padx=(8, 3))
            ent(r1, self.display, 6).pack(side="left")
        lbl(r1, "جهاز الصوت (اختياري):", MUTED, 12).pack(side="left", padx=(14, 4))
        ent(r1, self.adev, 28).pack(side="left")
        if IS_WIN:
            btn(r1, "عرض الأجهزة", self.list_devices, "neutral", width=110).pack(side="left", padx=8)

        rw = PFrame(box, fg_color="transparent")
        rw.pack(fill="x", pady=2)
        chk(rw, "التقاط نافذة محددة فقط (بدلاً من الشاشة كاملة)", self.use_window).pack(side="left", padx=8)
        btn(rw, "اختيار نافذة...", self.pick_window, "primary", width=120).pack(side="left", padx=(6, 8))
        lbl(rw, "النافذة:", MUTED, 12).pack(side="left")
        lbl(rw, "", ACCENT, 12, textvariable=self._win_display).pack(side="left", padx=(5, 8))
        self._update_win_label()

        r2 = PFrame(box, fg_color="transparent")
        r2.pack(fill="x", pady=2)
        lbl(r2, "التقاط منطقة من الشاشة فقط (فارغ = الشاشة كاملة؛ يُتجاهل عند اختيار نافذة)     X:", MUTED, 12).pack(side="left", padx=(8, 4))
        for var, text in ((self.rx, ""), (self.ry, "Y:"), (self.rw, "العرض:"), (self.rh, "الارتفاع:")):
            if text:
                lbl(r2, text, MUTED, 12).pack(side="left", padx=(10, 4))
            ent(r2, var, 5).pack(side="left")

    def _update_win_label(self):
        t = self.win_title.get().strip()
        h = self.win_hwnd.get().strip()
        if t and h:
            txt = f"{t}   [HWND {h}]"
        elif t:
            txt = t
        elif h:
            txt = f"HWND {h}"
        else:
            txt = "— (لم تُختر نافذة)"
        if len(txt) > 72:
            txt = txt[:69] + "…"
        self._win_display.set(txt)

    def pick_window(self):
        if not IS_WIN:
            show_msg(self, "نافذة محددة", "التقاط نافذة محددة مدعوم على ويندوز فقط حالياً.")
            return
        dlg = WindowPickerDialog(self)
        w = dlg.result
        if w:
            self.win_title.set(w["title"])
            self.win_hwnd.set(str(w["hwnd"]))
            self.use_window.set(True)
            self._update_win_label()

    def list_devices(self):
        ff = self.app.ffmpeg.get().strip() or "ffmpeg"
        self.q.put(("log", "جاري جلب أجهزة الصوت..."))

        def job():
            try:
                r = subprocess.run([ff, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   timeout=20, creationflags=NO_WINDOW)
                raw = r.stdout or b""
                try:
                    txt = raw.decode("utf-8")
                except UnicodeDecodeError:
                    txt = raw.decode("mbcs", errors="replace") if IS_WIN else raw.decode("utf-8", errors="replace")
                names, mode = [], None
                for line in txt.splitlines():
                    low = line.lower()
                    if "directshow audio devices" in low:
                        mode = "a"
                    elif "directshow video devices" in low:
                        mode = "v"
                    m = re.search(r'"([^"]+)"', line)
                    if not m or "alternative name" in low:
                        continue
                    if "(audio)" in low or mode == "a":
                        if m.group(1) not in names:
                            names.append(m.group(1))
                if names:
                    self.q.put(("log", "أجهزة الصوت المتاحة (انسخ الاسم كما هو إلى خانة جهاز الصوت):"))
                    for n in names:
                        self.q.put(("log", f'   {n}'))
                else:
                    self.q.put(("log", "لم أجد أجهزة صوت. الخرج الكامل من ffmpeg:"))
                    for line in txt.splitlines():
                        self.q.put(("log", line))
            except FileNotFoundError:
                self.q.put(("log", f"تعذر العثور على ffmpeg ({ff}). اضبط مساره في الإعدادات العامة."))
            except Exception as e:  # noqa
                self.q.put(("log", f"تعذر عرض أجهزة الصوت: {e}"))
        threading.Thread(target=job, daemon=True).start()

    def collect(self):
        cfg = super().collect()
        if cfg.s.fps is None:
            raise ValueError("حدد قيمة الفريم لبث الشاشة")
        cfg.draw_mouse = self.draw_mouse.get()
        cfg.adev = self.adev.get().strip()
        cfg.display = self.display.get().strip() or ":0.0"
        cfg.region = None
        cfg.window = None
        if self.use_window.get():
            if not IS_WIN:
                raise ValueError("التقاط نافذة محددة مدعوم على ويندوز فقط حالياً")
            win = resolve_window(self.win_hwnd.get(), self.win_title.get())
            cfg.window = win
            if str(self.win_hwnd.get()).strip() != str(win["hwnd"]):
                self.win_hwnd.set(str(win["hwnd"]))
            if self.win_title.get().strip() != win["title"]:
                self.win_title.set(win["title"])
        elif self.rw.get().strip() and self.rh.get().strip():
            try:
                cfg.region = (int(self.rx.get() or 0), int(self.ry.get() or 0),
                              int(self.rw.get()), int(self.rh.get()))
            except ValueError:
                raise ValueError("قيم المنطقة يجب أن تكون أرقاماً صحيحة")
            x, y, w, h = cfg.region
            if x < 0 or y < 0 or w <= 0 or h <= 0:
                raise ValueError("قيم المنطقة يجب أن تكون موجبة")
            if w % 2 or h % 2:
                raise ValueError("عرض وارتفاع المنطقة يجب أن يكونا عددين زوجيين")
        return cfg

    def _ff_log(self, p):
        """قراءة سجل ffmpeg (الإحصاءات/الأخطاء) من stderr وإرساله لسجل القناة."""
        try:
            for line in io.TextIOWrapper(p.stderr, encoding="utf-8", errors="replace"):
                line = line.strip()
                if not line:
                    continue
                if line.startswith("frame=") or line.startswith("size="):
                    self.q.put(("stat", line))
                else:
                    self.q.put(("log", line))
        except (OSError, ValueError):
            pass

    def _window_cmd(self, cfg, w, h, src_name):
        """أمر ffmpeg لالتقاط نافذة محددة: إطارات BGRA خام من PrintWindow عبر pipe:0."""
        s = cfg.s
        fps = f"{s.fps:g}"
        cmd = [cfg.ffmpeg, "-hide_banner", "-use_wallclock_as_timestamps", "1",
               "-f", "rawvideo", "-pix_fmt", "bgra", "-video_size", f"{w}x{h}",
               "-framerate", fps, "-i", "pipe:0"]
        if cfg.adev:
            cmd += ["-f", "dshow", "-rtbufsize", "256M", "-i", f"audio={cfg.adev}"]
        vf = build_vf(s, with_fps=True)
        graph, logo_path = self._build_overlay(vf, src_name, None, None,
                                               logo_index=(2 if cfg.adev else 1))
        if logo_path:
            cmd += ["-i", logo_path]
        if graph:
            cmd += ["-filter_complex", graph, "-map", "[vout]"]
        else:
            cmd += ["-map", "0:v:0"]
        if cfg.adev and not s.noaudio:
            cmd += ["-map", "1:a:0?"]
        if (not graph) and vf:
            cmd += ["-vf", vf]
        cmd += s.vargs
        cmd += s.aargs if (cfg.adev and not s.noaudio) else ["-an"]
        cmd += cfg.extra
        cmd += ["-f", "mpegts", s.url]
        return cmd

    def _run_window_job(self, cfg, win):
        """بث نافذة محددة عبر PrintWindow + أنبوب rawvideo إلى ffmpeg (يلتقط Chrome/VLC/النوافذ الخلفية).
        النوافذ المصغّرة تُؤوّى مؤقتاً خلف حافة الشاشة لاستمرار الرسم والالتقاط الحي."""
        s = cfg.s
        hwnd = int(win["hwnd"])
        src_name = "نافذة: " + win["title"]
        cap = None
        p = None
        parker = _WindowParker()
        try:
            act = parker.sync(hwnd)
            if act == "parked":
                self.q.put(("log", f"النافذة «{win['title']}» كانت مصغّرة — ستُبث عبر إيوائها خلف حافة "
                                   f"الشاشة مع شريحة ظاهرة، وستُعاد لحالتها الأصلية عند إيقاف البث "
                                   f"(لإظهارها أثناء البث اضغط زرها في شريط المهام)."))
            elif act == "failed":
                self.q.put(("log", "تعذر تجهيز النافذة المصغّرة للالتقاط (قد ترفض النقل/التفعيل) — "
                                   "قد يتعذر الالتقاط حتى استعادتها."))

            cap = _WinPrintCapture(hwnd)
            w, h = cap.size
            if w < 2 or h < 2:
                cap.close()
                time.sleep(0.3)
                cap = _WinPrintCapture(hwnd)
                w, h = cap.size
            if w < 2 or h < 2:
                self.q.put(("log", "تعذر قراءة حجم النافذة المختارة (قد تكون مصغّرة أو مغلقة)."))
                return

            fps = float(s.fps)
            # انتظار أول إطار صالح (بعد استعادة نافذة مصغّرة/أول رسم)
            deadline = time.monotonic() + 3.0
            got = False
            while not self.stop_event.is_set() and time.monotonic() < deadline:
                if not cap.alive():
                    self.q.put(("log", "أُغلقت النافذة المختارة قبل بدء البث."))
                    return
                if window_is_minimized(hwnd):
                    parker.sync(hwnd)
                if not window_is_minimized(hwnd) and cap.grab():
                    got = True
                    break
                time.sleep(0.05)
            if not got:
                self.q.put(("log", "تعذر التقاط محتوى النافذة: " + (cap.last_error or "سبب غير معروف") +
                                   "\nقد تكون محمية (DRM) أو لا تستجيب؛ جرّب نافذة أخرى أو التقاط الشاشة/المنطقة."))
                return

            self.q.put(("now", src_name))
            self.q.put(("log", f"التقاط نافذة «{win['title']}» عبر PrintWindow: {w}x{h} @ {fps:g} fps "
                               f"(HWND {hwnd}) — مؤشر الماوس لا يظهر في وضع النافذة."))
            cmd = self._window_cmd(cfg, w, h, src_name)
            self.q.put(("log", "$ " + fmt_cmd(cmd)))
            try:
                p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.PIPE, creationflags=PROC_FLAGS)
            except OSError as e:
                self.q.put(("log", f"تعذر تشغيل ffmpeg: {e}"))
                return
            self.proc = p
            threading.Thread(target=self._ff_log, args=(p,), daemon=True).start()
            if self.stop_event.is_set():
                self._term(p)

            interval = 1.0 / max(0.5, fps)
            next_t = time.monotonic()
            warned_min = False
            while not self.stop_event.is_set() and p.poll() is None:
                if not cap.alive():
                    self.q.put(("log", "أُغلقت النافذة المختارة — إيقاف البث."))
                    break
                act = parker.sync(hwnd)
                if act == "parked":
                    self.q.put(("log", "النافذة صُغّرت — نُقلت مؤقتاً خلف حافة الشاشة مع شريحة ظاهرة "
                                       "لاستمرار الالتقاط الحي، وستُعاد لحالتها الأصلية عند إيقاف البث "
                                       "(لإظهارها اضغط زرها في شريط المهام)."))
                    warned_min = False
                elif act == "restored":
                    self.q.put(("log", "أُعيد عرض النافذة على الشاشة في مكانها الأصلي — الالتقاط الحي مستمر."))
                    warned_min = False
                elif act == "reclaimed":
                    self.q.put(("log", "أعاد المستخدم النافذة إلى الشاشة — استئناف التقاطها في موضعها الجديد."))
                if window_is_minimized(hwnd):
                    if not warned_min:
                        msg = ("النافذة مصغّرة وتعذر إيواؤها مؤقتاً — يُعاد إرسال آخر إطار حتى استعادتها."
                               if act == "failed" else
                               "النافذة مصغّرة — يُعاد إرسال آخر إطار حتى استعادتها.")
                        self.q.put(("log", msg))
                        warned_min = True
                else:
                    if warned_min:
                        self.q.put(("log", "استُعيدت النافذة — استئناف الالتقاط الحي."))
                        warned_min = False
                    cap.grab()  # لو فشل مؤقتاً نُرسل آخر إطار صالح من نفس المخزن
                try:
                    p.stdin.write(cap.view)
                except (BrokenPipeError, OSError, ValueError):
                    break
                next_t += interval
                now = time.monotonic()
                wait = next_t - now
                if wait > 0:
                    if self.stop_event.wait(wait):
                        break
                elif wait < -interval * 2:
                    next_t = now

            try:
                p.stdin.close()
            except (OSError, ValueError):
                pass
            if self.stop_event.is_set() and p.poll() is None:
                self._term(p)
            try:
                rc = p.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self._term(p)
                try:
                    rc = p.wait(timeout=3)
                except Exception:  # noqa
                    rc = -1
            self.proc = None
            p = None
            if not self.stop_event.is_set():
                self.q.put(("log", f"توقف ffmpeg (الكود {rc})"))
        finally:
            if p is not None and p.poll() is None:
                self._term(p)
            self.proc = None
            if cap is not None:
                cap.close()
            if parker.active:
                try:
                    if parker.restore(hwnd):
                        self.q.put(("log", f"أُعيدت النافذة «{win['title']}» إلى حالتها الأصلية (تصغير/موضع)."))
                except Exception:  # noqa
                    pass
            self._cleanup_overlay_tmp()

    def run_job(self, cfg):
        win = getattr(cfg, "window", None)
        if IS_WIN and win:
            return self._run_window_job(cfg, win)
        s = cfg.s
        fps = f"{s.fps:g}"
        cmd = [cfg.ffmpeg, "-hide_banner"]
        if IS_WIN:
            cmd += ["-f", "gdigrab", "-framerate", fps, "-draw_mouse", "1" if cfg.draw_mouse else "0"]
            if cfg.region:
                x, y, w, h = cfg.region
                cmd += ["-offset_x", str(x), "-offset_y", str(y), "-video_size", f"{w}x{h}"]
            cmd += ["-i", "desktop"]
            if cfg.adev:
                cmd += ["-f", "dshow", "-rtbufsize", "256M", "-i", f"audio={cfg.adev}"]
        elif sys.platform.startswith("linux"):
            cmd += ["-f", "x11grab", "-framerate", fps, "-draw_mouse", "1" if cfg.draw_mouse else "0"]
            disp = cfg.display
            if cfg.region:
                x, y, w, h = cfg.region
                cmd += ["-video_size", f"{w}x{h}"]
                disp = f"{cfg.display}+{x},{y}"
            cmd += ["-i", disp]
            if cfg.adev:
                cmd += ["-f", "pulse", "-i", cfg.adev]
        else:
            raise RuntimeError("التقاط الشاشة مدعوم على ويندوز ولينكس فقط في هذا البرنامج")

        vf = build_vf(s, with_fps=False)
        # تعديلات الفيديو (لوجو/بيانات العرض/إعلان): اللوجو إدخال إضافي بعد إدخال الصوت إن وُجد
        # (الشاشة بلا مدة معروفة، لذا يظهر الاسم «الشاشة» و«—» للتالي ولا يظهر عدّ عكسي)
        src_name = "الشاشة"
        graph, logo_path = self._build_overlay(vf, src_name, None, None,
                                               logo_index=(2 if cfg.adev else 1))
        if logo_path:
            cmd += ["-i", logo_path]
        if graph:
            cmd += ["-filter_complex", graph, "-map", "[vout]"]
        elif vf:
            cmd += ["-vf", vf]
        cmd += s.vargs
        cmd += s.aargs if (cfg.adev and not s.noaudio) else ["-an"]
        cmd += cfg.extra
        cmd += ["-f", "mpegts", s.url]

        self.q.put(("now", src_name))
        try:
            rc = self.run_proc(cmd)
        finally:
            self._cleanup_overlay_tmp()
        if not self.stop_event.is_set():
            self.q.put(("log", f"توقف ffmpeg (الكود {rc})"))


# ----------------------------------------------------------------------------
# قناة رابط (yt-dlp)
# ----------------------------------------------------------------------------
class UrlTab(BaseTab):
    LABEL = "رابط"
    ROW_TEXT = "الرابط:"
    ADD_TEXT = "+ إضافة رابط"
    DEL_TEXT = "حذف الرابط"
    DEFAULT_PORT = 1026
    DEFAULT_FPS = ORIG
    DEFAULT_VB = 1500
    DEFAULT_RES = ORIG
    DEFAULT_ASPECT = True

    def build_options(self, parent):
        card = Card(parent, "المصدر")
        card.pack(fill="x")
        box = card.body
        self.url_var = tk.StringVar()
        self.use_ytdlp = tk.BooleanVar(value=True)
        self.pipe_mode = tk.BooleanVar(value=False)
        self.ytdlp_fmt = tk.StringVar(value="best[height<=720]/best")
        self.realtime = tk.BooleanVar(value=True)
        self.reconnect = tk.BooleanVar(value=True)
        self.restart = tk.BooleanVar(value=True)
        self.delay = tk.StringVar(value="3")
        self.ua = tk.StringVar(value=DEFAULT_UA)
        self.ytdlp_extra = tk.StringVar()
        self.in_extra = tk.StringVar()

        r0 = PFrame(box, fg_color="transparent")
        r0.pack(fill="x", pady=2)
        lbl(r0, "الرابط:", MUTED, 12).pack(side="left", padx=(8, 4))
        self.url_entry = ent(r0, self.url_var, 40)
        self.url_entry.pack(side="left", fill="x", expand=True)
        btn(r0, "لصق", self.paste_url, "primary", width=70).pack(side="left", padx=(8, 3))
        btn(r0, "مسح", lambda: self.url_var.set(""), "neutral", width=70).pack(side="left", padx=(3, 6))

        r1 = PFrame(box, fg_color="transparent")
        r1.pack(fill="x", pady=2)
        chk(r1, "استخراج الرابط المباشر بـ yt-dlp", self.use_ytdlp).pack(side="left", padx=8)
        lbl(r1, "الصيغة (-f):", MUTED, 12).pack(side="left", padx=(14, 4))
        cmb(r1, self.ytdlp_fmt, ["best[height<=720]/best", "best[height<=1080]/best",
                                 "best[height<=480]/best", "best", "best[ext=mp4]/best",
                                 "bestvideo+bestaudio/best", "worst"],
            width=24).pack(side="left")

        r1b = PFrame(box, fg_color="transparent")
        r1b.pack(fill="x", pady=2)
        chk(r1b, "وضع الأنبوب: yt-dlp -o - | ffmpeg -i pipe:0  (مثل أمر الترمنل تماماً)", self.pipe_mode).pack(
            side="left", padx=8)
        lbl(r1b, "يفتح الرابط عبر yt-dlp مباشرة إلى ffmpeg دون استخراج رابط منفصل", MUTED, 11).pack(
            side="left", padx=8)

        r2 = PFrame(box, fg_color="transparent")
        r2.pack(fill="x", pady=2)
        chk(r2, "سرعة طبيعية (-re)", self.realtime).pack(side="left", padx=8)
        chk(r2, "إعادة الاتصال (reconnect)", self.reconnect).pack(side="left", padx=8)
        chk(r2, "إعادة التشغيل عند الانقطاع بعد", self.restart).pack(side="left", padx=8)
        ent(r2, self.delay, 4).pack(side="left")
        lbl(r2, "ثانية", MUTED, 12).pack(side="left", padx=5)

        r3 = PFrame(box, fg_color="transparent")
        r3.pack(fill="x", pady=2)
        lbl(r3, "User-Agent:", MUTED, 12).pack(side="left", padx=(8, 4))
        ent(r3, self.ua, 20).pack(side="left")
        lbl(r3, "وسائط yt-dlp:", MUTED, 12).pack(side="left", padx=(12, 4))
        ent(r3, self.ytdlp_extra, 18).pack(side="left")
        lbl(r3, "وسائط إدخال ffmpeg:", MUTED, 12).pack(side="left", padx=(12, 4))
        ent(r3, self.in_extra, 16).pack(side="left")

    def paste_url(self):
        try:
            text = self.clipboard_get()
        except tk.TclError:
            return
        self.url_var.set(text.strip().replace("\r", "").replace("\n", ""))

    def collect(self):
        cfg = super().collect()
        cfg.url = self.url_var.get().strip()
        if not cfg.url:
            raise ValueError("أدخل الرابط أولاً")
        cfg.use_ytdlp = self.use_ytdlp.get()
        cfg.pipe_mode = self.pipe_mode.get()
        if cfg.pipe_mode:
            if not tool_exists(cfg.ytdlp):
                raise ValueError("وضع الأنبوب يحتاج yt-dlp. حدد مساره من أعلى النافذة.")
        elif needs_ytdlp(cfg.url, cfg.use_ytdlp) and not tool_exists(cfg.ytdlp):
            raise ValueError("لم يتم العثور على yt-dlp. حدد مساره من أعلى النافذة أو ألغِ خيار yt-dlp.\n"
                             "(الروابط المباشرة m3u8 / ts / mp4 / rtmp لا تحتاج yt-dlp)")
        cfg.fmt = self.ytdlp_fmt.get().strip() or "best"
        cfg.realtime = self.realtime.get()
        cfg.reconnect = self.reconnect.get()
        cfg.restart = self.restart.get()
        try:
            cfg.delay = max(1, float(self.delay.get()))
        except ValueError:
            raise ValueError("مدة إعادة المحاولة غير صحيحة")
        cfg.ua = self.ua.get().strip()
        try:
            cfg.ytdlp_extra = split_args(self.ytdlp_extra.get())
            cfg.in_extra = split_args(self.in_extra.get())
        except ValueError:
            raise ValueError("الوسائط الإضافية غير صحيحة (علامات اقتباس ناقصة)")
        return cfg

    def resolve(self, cfg):
        cmd = [cfg.ytdlp, "-g", "-f", cfg.fmt, "--no-playlist", "--no-warnings"] + cfg.ytdlp_extra + ["--", cfg.url]
        self.q.put(("log", "$ " + fmt_cmd(cmd)))
        self.q.put(("now", "جاري استخراج الرابط..."))
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        except OSError as e:
            self.q.put(("log", f"تعذر تشغيل yt-dlp: {e}"))
            return []
        self.proc = p
        try:
            out, err = p.communicate(timeout=90)
        except subprocess.TimeoutExpired:
            p.kill()
            out, err = p.communicate()
            self.q.put(("log", "انتهت مهلة yt-dlp"))
            return []
        finally:
            self.proc = None
        if self.stop_event.is_set():
            return []
        if p.returncode != 0:
            self.q.put(("log", (err or "فشل yt-dlp").strip()[-800:]))
            return []
        urls = [l.strip() for l in out.splitlines() if l.strip().lower().startswith("http")]
        if not urls:
            self.q.put(("log", "لم يرجع yt-dlp أي رابط"))
        return urls[:2]

    def build_cmd(self, cfg, urls):
        s = cfg.s
        cmd = [cfg.ffmpeg, "-hide_banner"]
        for u in urls:
            is_http = bool(re.match(r"^https?://", u, re.I))
            if cfg.realtime:
                cmd += ["-re"]
            if is_http:
                if cfg.reconnect:
                    cmd += ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5"]
                # مهلة قراءة: إذا تجمّد الاتصال يخرج ffmpeg فتعمل إعادة التشغيل التلقائية
                cmd += ["-rw_timeout", "20000000"]
            if cfg.ua and is_http:
                cmd += ["-user_agent", cfg.ua]
            cmd += cfg.in_extra
            cmd += ["-i", u]
        vf = build_vf(s, with_fps=True)
        # تعديلات الفيديو: اللوجو إدخال إضافي بعد كل روابط المصدر (الرابط بلا تالٍ/مدة معروفة)
        graph, logo_path = self._build_overlay(vf, cfg.url, None, None, logo_index=len(urls))
        if logo_path:
            cmd += ["-i", logo_path]
        if graph:
            cmd += ["-filter_complex", graph, "-map", "[vout]"]
        else:
            cmd += ["-map", "0:v:0?"]
        if not s.noaudio:
            cmd += ["-map", "1:a:0?" if len(urls) > 1 else "0:a:0?"]
        if (not graph) and vf:
            cmd += ["-vf", vf]
        cmd += s.vargs + s.aargs + cfg.extra + ["-f", "mpegts", s.url]
        return cmd

    # ---- وضع الأنبوب: yt-dlp -o - | ffmpeg -i pipe:0 (مثل أمر الترمنل)
    def build_pipe_cmds(self, cfg):
        s = cfg.s
        ycmd = ([cfg.ytdlp, "-f", cfg.fmt, "-o", "-", "--no-playlist", "--no-warnings"]
                + cfg.ytdlp_extra + ["--", cfg.url])
        fcmd = [cfg.ffmpeg, "-hide_banner"]
        if cfg.realtime:
            fcmd += ["-re"]
        fcmd += cfg.in_extra
        fcmd += ["-i", "pipe:0"]
        vf = build_vf(s, with_fps=True)
        # تعديلات الفيديو: اللوجو إدخال إضافي بعد pipe:0
        graph, logo_path = self._build_overlay(vf, cfg.url, None, None, logo_index=1)
        if logo_path:
            fcmd += ["-i", logo_path]
        if graph:
            fcmd += ["-filter_complex", graph, "-map", "[vout]"]
        else:
            fcmd += ["-map", "0:v:0?"]
        if not s.noaudio:
            fcmd += ["-map", "0:a:0?"]
        if (not graph) and vf:
            fcmd += ["-vf", vf]
        fcmd += s.vargs + s.aargs + cfg.extra + ["-f", "mpegts", s.url]
        return ycmd, fcmd

    def _ytdlp_log(self, p):
        try:
            for line in io.TextIOWrapper(p.stderr, encoding="utf-8", errors="replace"):
                line = line.strip()
                if not line:
                    continue
                low = line.lower()
                # خطأ متوقع عند إيقاف ffmpeg/انتهاء البث وإغلاق الأنبوب
                if "broken pipe" in low or "unable to write data" in low:
                    continue
                self.q.put(("log", "[yt-dlp] " + line))
        except (OSError, ValueError):
            pass

    def run_pipe(self, cfg):
        """يشغّل yt-dlp ويوجّه مخرجاته (stdout) إلى مدخل ffmpeg عبر أنبوب."""
        ycmd, fcmd = self.build_pipe_cmds(cfg)
        self.q.put(("log", "$ " + fmt_cmd(ycmd) + " | " + fmt_cmd(fcmd)))
        try:
            yp = subprocess.Popen(ycmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, creationflags=PROC_FLAGS)
        except OSError as e:
            self.q.put(("log", f"تعذر تشغيل yt-dlp: {e}"))
            return -1
        self.proc2 = yp
        threading.Thread(target=self._ytdlp_log, args=(yp,), daemon=True).start()
        if self.stop_event.is_set():
            self._term(yp)

        try:
            fp = subprocess.Popen(fcmd, stdin=yp.stdout, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                  errors="replace", bufsize=1, creationflags=PROC_FLAGS)
        except OSError as e:
            self.q.put(("log", f"تعذر تشغيل ffmpeg: {e}"))
            self._term(yp)
            self.proc2 = None
            return -1
        # نغلق نسخة الوالد من مخرج yt-dlp حتى يصل EOF/BrokenPipe بشكل صحيح
        try:
            yp.stdout.close()
        except (OSError, ValueError):
            pass
        self.proc = fp
        if self.stop_event.is_set():
            self.terminate_proc()
        for line in fp.stdout:
            line = line.strip()
            if not line:
                continue
            if line.startswith("frame=") or line.startswith("size="):
                self.q.put(("stat", line))
            else:
                self.q.put(("log", line))
        rc = fp.wait()
        self.proc = None
        # إذا انتهى ffmpeg (أو أُوقف) وما زال yt-dlp يعمل نوقفه
        if yp.poll() is None:
            try:
                yp.terminate()
            except OSError:
                pass
        try:
            yp.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                yp.kill()
            except OSError:
                pass
            try:
                yp.wait(timeout=2)
            except Exception:  # noqa
                pass
        self.proc2 = None
        return rc

    def run_job(self, cfg):
        fails = 0
        while not self.stop_event.is_set():
            self.q.put(("now", cfg.url[:70]))
            t0 = time.time()
            if cfg.pipe_mode:
                try:
                    rc = self.run_pipe(cfg)
                finally:
                    self._cleanup_overlay_tmp()
            else:
                urls = [cfg.url]
                if needs_ytdlp(cfg.url, cfg.use_ytdlp):
                    res = self.resolve(cfg)
                    if self.stop_event.is_set():
                        break
                    if res:
                        urls = res
                    else:
                        self.q.put(("log", "تعذّر استخراج الرابط عبر yt-dlp، سأجرّب الرابط مباشرة مع ffmpeg"))
                try:
                    rc = self.run_proc(self.build_cmd(cfg, urls))
                finally:
                    self._cleanup_overlay_tmp()
            if self.stop_event.is_set():
                break
            ran = time.time() - t0
            self.q.put(("log", f"توقف البث (الكود {rc}) بعد {ran:.0f} ثانية"))
            if not cfg.restart:
                break
            # إذا استمر البث مدة معقولة نعيد المحاولة بسرعة، وإلا نزيد الانتظار تدريجياً (حتى 60 ث)
            fails = 0 if ran >= 15 else min(fails + 1, 5)
            wait = cfg.delay if fails == 0 else min(cfg.delay * (2 ** (fails - 1)), 60)
            self.q.put(("log", f"إعادة المحاولة بعد {wait:g} ثانية..."))
            if self.stop_event.wait(wait):
                break

# ----------------------------------------------------------------------------
# قائمة تشغيل
# ----------------------------------------------------------------------------
class PlaylistTab(BaseTab):
    LABEL = "قائمة"
    ROW_TEXT = "قائمة التشغيل:"
    ADD_TEXT = "+ إضافة قائمة"
    DEL_TEXT = "حذف القائمة"
    DEFAULT_PORT = 1027
    DEFAULT_FPS = ORIG
    DEFAULT_VB = 800
    DEFAULT_RES = "1280x720"
    DEFAULT_ASPECT = True
    SIDEBAR_W = 520
    SIDEBAR_H = 300
    SIDEBAR_MIN = 360
    SIDEBAR_MAX = 920
    # متغيّرات حجم الخط: عدّلها لتكبير/تصغير الاسمين
    SIDEBAR_NAME_FONT_SIZE = 16      # حجم خط اسم القائمة/القناة في مربع عرض القوائم الجانبي
    ACTIVE_NAME_FONT_SIZE = 16       # حجم خط اسم القائمة التي تعمل أعلى مربع عرض المحتوى

    def build_options(self, parent):
        card = Card(parent, "قائمة الفيديوهات (تُشغَّل بالترتيب)")
        card.pack(fill="x")
        box = card.body
        self.loop = tk.BooleanVar(value=True)
        self.shuffle = tk.BooleanVar(value=False)
        self.continuous = tk.BooleanVar(value=True)
        self.realtime = tk.BooleanVar(value=True)
        self._skip_dir = 1  # اتجاه زر التالي/السابق للقناة (1 = تالٍ، -1 = سابق)
        # عرض الشريط الجانبي قيمة عامة واحدة مشتركة بين جميع قنوات قائمة التشغيل
        try:
            self._side_w = int(getattr(self.app, "playlist_sidebar_width", self.SIDEBAR_W))
        except Exception:  # noqa
            self._side_w = self.SIDEBAR_W
        self._side_w = max(self.SIDEBAR_MIN, min(self.SIDEBAR_MAX, self._side_w))
        self._drag_x = None
        self._drag_w = 0
        self._panel_sig = None
        self._panel_rows = []
        self._panel_tick = 0

        main = PFrame(box, fg_color="transparent")
        main.pack(fill="x", padx=4, pady=2)
        self._main_box = main

        # شريط جانبي أيسر كبير: كل قنوات قائمة التشغيل مع أزرار التشغيل/الإيقاف والتنقل واسم الملف الحالي
        side = PFrame(main, fg_color=CARD, border_color=BORDER, border_width=1,
                            corner_radius=8, width=self._side_w, height=self.SIDEBAR_H)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        self._side = side
        hdr = PFrame(side, fg_color="transparent")
        hdr.pack(fill="x", padx=6, pady=(5, 1))
        self.ch_count_var = tk.StringVar(value="قنوات قائمة التشغيل")
        lbl(hdr, textvariable=self.ch_count_var, color=ACCENT, size=12, bold=True).pack(side="left", padx=2)
        btn(hdr, "⟳", self.refresh_channels_panel, "neutral", width=28, height=22).pack(side="right")
        self.ch_panel = PScrollFrame(side, fg_color="transparent", corner_radius=0,
                                               scrollbar_button_color=GRAY,
                                               scrollbar_button_hover_color=ACCENT)
        self.ch_panel.pack(fill="both", expand=True, padx=2, pady=(0, 4))

        # مقبض فاصل قابل للسحب: يتحكم المستخدم بعرض الشريط الجانبي (نقر مزدوج = العرض الافتراضي)
        handle = tk.Frame(main, width=8, bg=BORDER, cursor="sb_h_double_arrow",
                          highlightthickness=0, bd=0)
        handle.pack(side="left", fill="y", padx=1)
        self._handle = handle
        handle.bind("<Enter>", lambda e: handle.configure(bg=ACCENT))
        handle.bind("<Leave>", lambda e: handle.configure(bg=BORDER))
        handle.bind("<Button-1>", self._drag_start)
        handle.bind("<B1-Motion>", self._drag_move)
        handle.bind("<ButtonRelease-1>", self._drag_end)
        handle.bind("<Double-Button-1>", lambda e: self._reset_sidebar_width())

        body = PFrame(main, fg_color="transparent")
        body.pack(side="left", fill="both", expand=True)
        lf = PFrame(body, fg_color=FIELD, border_color=BORDER, border_width=1, corner_radius=8)
        lf.pack(side="left", fill="both", expand=True)
        # عنوان أعلى مربع محتوى القائمة: اسم القائمة التي تعمل الآن فقط
        self.active_pl_var = tk.StringVar(value="—")
        self.active_pl_lbl = lbl(lf, textvariable=self.active_pl_var, color=MUTED,
                                 size=self.ACTIVE_NAME_FONT_SIZE, bold=True,
                                 anchor="w", height=self.ACTIVE_NAME_FONT_SIZE + 14)
        self.active_pl_lbl.pack(side="top", fill="x", padx=8, pady=(6, 2))
        # tk.Listbox الأصلي (سريع حتى مع مئات الملفات)
        self.lb = tk.Listbox(lf, height=8, selectmode="extended", activestyle="none", bg="#0a0a0d", fg=TEXT,
                             selectbackground=ACCENT, selectforeground="#ffffff", bd=0,
                             highlightthickness=0, relief="flat",
                             font=("Segoe UI", 10) if IS_WIN else "TkDefaultFont")
        sb = PScrollbar(lf, command=self.lb.yview, width=12)
        self.lb.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y", padx=(0, 3), pady=6)
        self.lb.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=6)

        bt = PFrame(body, fg_color="transparent")
        bt.pack(side="left", padx=(8, 0))
        for text, cmd in (("إضافة ملفات", self.add_files), ("إضافة مجلد", self.add_folder),
                          ("حذف المحدد", self.remove_sel), ("مسح الكل", self.clear_files),
                          ("▲ أعلى", lambda: self.move(-1)), ("▼ أسفل", lambda: self.move(1))):
            btn(bt, text, cmd, "neutral", width=110, height=26).pack(pady=1)

        op = PFrame(box, fg_color="transparent")
        op.pack(fill="x", pady=(4, 2))
        chk(op, "تكرار القائمة", self.loop).pack(side="left", padx=8)
        chk(op, "ترتيب عشوائي", self.shuffle).pack(side="left", padx=8)
        chk(op, "سرعة التشغيل الطبيعية (-re)", self.realtime).pack(side="left", padx=8)
        chk(op, "بث متصل بدون انقطاع بين الملفات", self.continuous).pack(side="left", padx=8)

    def build_controls(self, parent):
        # زر «✎ التعديلات» يُنشأ في BaseTab بجانب زر الإيقاف (لكل الصفحات)
        self.btn_all_start = btn(parent, "▶  بدء الكل", self.start_all, "green", width=112, height=36)
        self.btn_all_start.pack(side="left", padx=3)
        self.btn_all_stop = btn(parent, "■  إيقاف الكل", self.stop_all, "danger", width=112, height=36)
        self.btn_all_stop.pack(side="left", padx=3)

    def start_all(self):
        """تشغيل كل قنوات قائمة التشغيل (القنوات التي لم تكن تعمل)."""
        mgr = getattr(self, "manager", None)
        if mgr is None:
            return
        for t in list(getattr(mgr, "items", []) or []):
            if not getattr(t, "running", False):
                try:
                    t.start()
                except Exception:  # noqa
                    pass

    def stop_all(self):
        """إيقاف كل قنوات قائمة التشغيل العاملة."""
        mgr = getattr(self, "manager", None)
        if mgr is None:
            return
        for t in list(getattr(mgr, "items", []) or []):
            if getattr(t, "running", False):
                try:
                    t.stop()
                except Exception:  # noqa
                    pass
            try:
                self._notify_channel_changed(t)
            except Exception:  # noqa
                pass

    def start(self, quiet=False):
        self._skip_dir = 1
        super().start(quiet=quiet)

    def destroy(self):
        # إزالة متتبّعات متغيرات هذه القناة قبل الحذف
        for var, cbname in list(getattr(self, "_row_traces", []) or []):
            try:
                var.trace_remove("write", cbname)
            except Exception:  # noqa
                pass
        self._row_traces = []
        super().destroy()

    def on_running_changed(self, running):
        self._notify_channel_changed(self)

    def on_now_changed(self, value):
        self._notify_channel_changed(self)

    def on_stat_changed(self, value):
        # تغيّر البِتريت الفعلي للقناة: تحديث صفّها فقط
        self._notify_channel_changed(self)

    def skip_dir(self, d):
        """ينتقل للفيديو التالي (d > 0) أو السابق (d < 0) أثناء التشغيل."""
        if not self.running:
            return
        self._skip_dir = -1 if d < 0 else 1
        self.skip_event.set()
        self._term(self.proc)  # نوقف المرمّز فقط؛ عملية الإرسال تستمر

    # ---- الشريط الجانبي: كل قنوات قائمة التشغيل مع أزرار التحكم
    # ملاحظة: لا يوجد تحديث دوري لكل القنوات؛ عند تغيّر حالة/ملف/إعدادات قناة نحدّث صفّها هي فقط.

    def _drag_start(self, e):
        self._drag_x = e.x_root
        self._drag_w = int(getattr(self, "_side_w", self.SIDEBAR_W))
        self._drag_moved = False
        try:
            self._handle.configure(bg=ACCENT)
        except Exception:  # noqa
            pass

    def _drag_move(self, e):
        if getattr(self, "_drag_x", None) is None:
            return
        old = self._side_w
        self._set_sidebar_width(self._drag_w + (e.x_root - self._drag_x))
        if self._side_w != old:
            self._drag_moved = True

    def _drag_end(self, e):
        self._drag_x = None
        try:
            self._handle.configure(bg=BORDER)
        except Exception:  # noqa
            pass
        if getattr(self, "_drag_moved", False):
            self._drag_moved = False
            # إعادة قصّ أسماء الملفات الطويلة حسب العرض الجديد في جميع قنوات قائمة التشغيل
            self._refresh_all_playlist_panels()
            app = getattr(self, "app", None)
            if app is not None:
                try:
                    app.schedule_autosave(400)
                except Exception:  # noqa
                    pass

    def _reset_sidebar_width(self):
        """إرجاع عرض الشريط الجانبي للافتراضي في جميع قنوات قائمة التشغيل."""
        self._set_sidebar_width(self.SIDEBAR_W)
        self._refresh_all_playlist_panels()
        app = getattr(self, "app", None)
        if app is not None:
            try:
                app.schedule_autosave(400)
            except Exception:  # noqa
                pass

    def _refresh_all_playlist_panels(self):
        app = getattr(self, "app", None)
        for t in list(getattr(app, "tabs", []) or []):
            if isinstance(t, PlaylistTab) and t is not self:
                try:
                    t.refresh_channels_panel()
                except Exception:  # noqa
                    pass
        try:
            self.refresh_channels_panel()
        except Exception:  # noqa
            pass

    def _set_sidebar_width(self, w, propagate=True, clamp_avail=True):
        """تغيير عرض الشريط الجانبي (قيمة واحدة مشتركة تُطبَّق على جميع قنوات قائمة التشغيل)."""
        try:
            w = int(w)
        except (TypeError, ValueError):
            w = self.SIDEBAR_W
        lo, hi = self.SIDEBAR_MIN, self.SIDEBAR_MAX
        if clamp_avail:
            try:
                avail = int(self._main_box.winfo_width())
            except Exception:  # noqa
                avail = 0
            if avail > 80:
                hi = min(hi, max(lo, avail - 280))
        w = max(lo, min(hi, w))
        self._side_w = w
        try:
            self._side.configure(width=w)
        except Exception:  # noqa
            pass
        app = getattr(self, "app", None)
        if app is not None:
            try:
                app.playlist_sidebar_width = w
            except Exception:  # noqa
                pass
            if propagate:
                for t in list(getattr(app, "tabs", []) or []):
                    if isinstance(t, PlaylistTab) and t is not self:
                        try:
                            # القيمة مشتركة سبق ضبط حدودها؛ لا نعيد تقييدها بعرض تبويب غير ظاهر
                            t._set_sidebar_width(w, propagate=False, clamp_avail=False)
                        except Exception:  # noqa
                            pass

    def _notify_channel_changed(self, tab):
        """تحديث صفّ القناة tab فقط في الشريط الجانبي لكل تبويبات قائمة التشغيل الموجودة."""
        app = getattr(self, "app", None)
        if app is None:
            return
        for t in list(getattr(app, "tabs", []) or []):
            fn = getattr(t, "update_channel_row", None)
            if callable(fn):
                try:
                    fn(tab)
                except Exception:  # noqa
                    pass

    def _ensure_row_traces(self, tab):
        """تتبّع تغيّرات حقول القناة المعروضة في صفّها (المنفذ/FPS/معدل البت) مرة واحدة لكل قناة."""
        if getattr(tab, "_row_traced", False):
            return
        tab._row_traced = True
        tab._row_traces = []
        sv = getattr(getattr(tab, "settings", None), "v", None)
        if sv is None:
            return
        for name in ("port", "fps", "vb"):
            var = getattr(sv, name, None)
            if var is not None and hasattr(var, "trace_add"):
                try:
                    cbname = var.trace_add("write", lambda *a, t=tab: t._notify_channel_changed(t))
                    tab._row_traces.append((var, cbname))
                except Exception:  # noqa
                    pass

    def update_channel_row(self, tab):
        """تحديث صفّ قناة واحدة فقط (إن كانت ضمن القنوات المعروضة في هذا الشريط)."""
        mgr = getattr(self, "manager", None)
        if mgr is None:
            return
        try:
            if not self.winfo_exists():
                return
        except Exception:  # noqa
            return
        items = list(getattr(mgr, "items", []) or [])
        if tuple(id(t) for t in items) != self._panel_sig:
            return  # البنية تغيّرت؛ سيُعاد البناء عند العرض
        self._update_active_playlist_header()
        if tab not in items:
            return
        idx = items.index(tab)
        rows = self._panel_rows
        if idx < len(rows) and rows[idx] is not None:
            try:
                self._update_channel_row(idx, tab, rows[idx])
            except Exception:  # noqa
                pass

    def refresh_channels_panel(self):
        """تحديث كامل يدوي (زر ⟳) أو عند أول عرض: يبني الصفوف إن تغيّرت القنوات ثم يحدّثها كلها مرة."""
        self._sync_channels_panel(force_update=True)

    def sync_channels_panel(self):
        """مزامنة هيكلية فقط (بدون تحديث كل الصفوف): تُستدعى عند تبديل القناة/التسمية."""
        self._sync_channels_panel(force_update=False)

    def _sync_channels_panel(self, force_update):
        mgr = getattr(self, "manager", None)
        if mgr is None:
            return
        try:
            if not self.winfo_exists():
                return
        except Exception:  # noqa
            return
        items = list(getattr(mgr, "items", []) or [])
        sig = tuple(id(t) for t in items)
        if sig != self._panel_sig:
            self._panel_sig = sig
            try:
                for w in list(self.ch_panel.winfo_children()):
                    w.destroy()
            except Exception:  # noqa
                pass
            self._panel_rows = []
            self.ch_count_var.set(f"قنوات قائمة التشغيل ({len(items)})")
            for i, t in enumerate(items):
                try:
                    self._ensure_row_traces(t)
                    row = self._make_channel_row(i, t)
                    self._panel_rows.append(row)
                    self._update_channel_row(i, t, row)
                except Exception:  # noqa
                    self._panel_rows.append(None)
            if not items:
                lbl(self.ch_panel, "لا توجد قنوات — أضف قناة من الأعلى", MUTED, 11).pack(padx=6, pady=12)
            self._update_active_playlist_header()
            return
        if not force_update:
            self._update_active_playlist_header()
            return
        for i, (t, row) in enumerate(zip(items, self._panel_rows)):
            if row is None:
                continue
            try:
                self._ensure_row_traces(t)
                self._update_channel_row(i, t, row)
            except Exception:  # noqa
                pass
        self._update_active_playlist_header()

    def _make_channel_row(self, idx, tab):
        """صف قناة مضغوط: الاسم (بخط أكبر وواضح) وبجانبه اسم الملف العامل، والأزرار في سطر، والمعلومات في سطر."""
        row = PFrame(self.ch_panel, fg_color=FIELD, corner_radius=5)
        row.pack(fill="x", padx=2, pady=2)
        head = PFrame(row, fg_color="transparent")
        head.pack(fill="x", padx=6, pady=(2, 0))
        name = PLabel(head, text="", text_color=TEXT, font=font(self.SIDEBAR_NAME_FONT_SIZE, True), anchor="w",
                            justify="left", cursor="hand2", height=self.SIDEBAR_NAME_FONT_SIZE + 12)
        name.pack(side="left", padx=(0, 6))
        name.bind("<Button-1>", lambda e, t=tab: self._select_channel(t))
        b_next = btn(head, "⏭", lambda t=tab: self._channel_skip(t, 1), "neutral", width=28, height=21,
                     state="disabled")
        b_next.configure(font=font(10), corner_radius=4)
        b_next.pack(side="right", padx=0)
        b_prev = btn(head, "⏮", lambda t=tab: self._channel_skip(t, -1), "neutral", width=28, height=21,
                     state="disabled")
        b_prev.configure(font=font(10), corner_radius=4)
        b_prev.pack(side="right", padx=0)
        b_toggle = btn(head, "▶ تشغيل", lambda t=tab: self._toggle_channel(t), "green", width=76, height=21)
        b_toggle.configure(font=font(10, True), corner_radius=4)
        b_toggle.pack(side="right", padx=(3, 1))
        # اسم الملف الذي يعمل الآن بجانب اسم القائمة (بخط أكبر وأوضح)
        file_lbl = PLabel(head, text="📄 —", text_color=MUTED, font=font(11), anchor="w", justify="left",
                          height=self.SIDEBAR_NAME_FONT_SIZE + 12)
        file_lbl.pack(side="left", padx=(2, 4), fill="x", expand=True)
        tail = PFrame(row, fg_color="transparent")
        tail.pack(fill="x", padx=7, pady=(0, 2))
        info = PLabel(tail, text="", text_color=MUTED, font=font(9), anchor="e", justify="right", height=17)
        info.pack(side="right", padx=(5, 0))
        return {"name": name, "toggle": b_toggle, "prev": b_prev, "next": b_next,
                "file": file_lbl, "info": info, "_sig": None}

    def _update_channel_row(self, idx, tab, row):
        running = bool(getattr(tab, "running", False))
        name_text = f"{idx + 1}. {tab.ch_name}"
        sv = tab.settings.v
        try:
            nfiles = int(tab.lb.size())
        except Exception:  # noqa
            nfiles = 0
        port = sv.port.get().strip()
        try:
            stat_txt = tab.stat_var.get() or ""
        except Exception:  # noqa
            stat_txt = ""
        actual = parse_bitrate_kbps(stat_txt)
        if actual is not None:
            bit_text = f"{actual:.0f}k"
        else:
            vb = sv.vb.get().strip() or "?"
            bit_text = f"{vb}k (هدف)" if vb != "?" else "—"
        info_text = f"Bitrate {bit_text}  •  {nfiles} ملف  •  منفذ {port}"
        try:
            now = str(tab.now_var.get() or "").strip()
        except Exception:  # noqa
            now = ""
        name_px = len(name_text) * (self.SIDEBAR_NAME_FONT_SIZE * 0.66) + 16
        if now and now != "—":
            avail = (getattr(self, "_side_w", self.SIDEBAR_W) - 22) - 142 - name_px
            limit = max(10, min(70, int(avail / 6.8)))
            file_text = "📄 " + short_file(now, limit)
            file_col = OK_COLOR if running else MUTED
        else:
            file_text = "📄 —"
            file_col = MUTED
        sig = (name_text, running, file_text, info_text)
        if row.get("_sig") == sig:
            return  # لا تغيير في هذه القناة
        row["_sig"] = sig
        row["name"].configure(text=name_text, text_color=OK_COLOR if running else TEXT)
        b = row["toggle"]
        if running:
            b.configure(text="■ إيقاف", fg_color=RED, hover_color=RED_H)
        else:
            b.configure(text="▶ تشغيل", fg_color=GREEN, hover_color=GREEN_H)
        st = "normal" if running else "disabled"
        row["prev"].configure(state=st)
        row["next"].configure(state=st)
        row["file"].configure(text=file_text, text_color=file_col,
                              font=font(11, running and bool(now and now != "—")))
        row["info"].configure(text=info_text)

    def _update_active_playlist_header(self):
        """يعرض أعلى مربع المحتوى اسم القائمة (القناة) المعروضة نفسها فقط، بلا شروط تشغيل."""
        try:
            nm = str(getattr(self, "ch_name", "") or "").strip()
            self.active_pl_var.set(nm or "—")
            self.active_pl_lbl.configure(text_color=OK_COLOR if getattr(self, "running", False) else TEXT)
        except Exception:  # noqa
            pass

    def _toggle_channel(self, tab):
        """زر التشغيل/الإيقاف لقناة في الشريط الجانبي."""
        try:
            if getattr(tab, "running", False):
                tab.stop()
            else:
                tab.start()
        finally:
            self._notify_channel_changed(tab)

    def _channel_skip(self, tab, d):
        """زر السابق/التالي لقناة في الشريط الجانبي."""
        if getattr(tab, "running", False):
            tab.skip_dir(d)

    def _select_channel(self, tab):
        """النقر على اسم القناة يحددها في مدير القنوات لتعديل ملفاتها وإعداداتها."""
        mgr = getattr(self, "manager", None)
        if mgr is not None and tab in mgr.items:
            if tab is mgr.current:
                return  # القناة محددة أصلاً: لا إعادة رسم/تفريش للصفحة
            mgr.select(mgr.items.index(tab))

    def _sidebar_yview(self):
        """موضع تمرير قائمة قنوات قائمة التشغيل الحالي (0..1)."""
        try:
            return float(self.ch_panel._canvas.yview()[0])
        except Exception:  # noqa
            return None

    def _scroll_sidebar_to(self, y):
        """تطبيق موضع تمرير مشترك على قائمة قنوات قائمة التشغيل."""
        if y is None:
            return
        try:
            y = max(0.0, min(1.0, float(y)))
            self.ch_panel._canvas.yview_moveto(y)
        except Exception:  # noqa
            pass

    def add_files(self):
        types = [("ملفات الفيديو", " ".join("*" + e for e in VIDEO_EXTS)), ("كل الملفات", "*.*")]
        picked = filedialog.askopenfilenames(title="اختر ملفات الفيديو", filetypes=types)
        for f in picked:
            self.lb.insert("end", f)
        if picked:
            self._notify_channel_changed(self)

    def add_folder(self):
        d = filedialog.askdirectory(title="اختر مجلد الفيديوهات")
        if not d:
            return
        added = False
        for name in sorted(os.listdir(d), key=str.lower):
            if name.lower().endswith(VIDEO_EXTS):
                self.lb.insert("end", os.path.join(d, name))
                added = True
        if added:
            self._notify_channel_changed(self)

    def remove_sel(self):
        sel = list(self.lb.curselection())
        if not sel:
            return
        for i in reversed(sel):
            self.lb.delete(i)
        self._notify_channel_changed(self)

    def clear_files(self):
        if int(self.lb.size()) == 0:
            return
        self.lb.delete(0, "end")
        self._notify_channel_changed(self)

    def move(self, d):
        sel = list(self.lb.curselection())
        if not sel:
            return
        items = list(self.lb.get(0, "end"))
        selset = set(sel)
        for i in (sel if d < 0 else sel[::-1]):
            j = i + d
            if 0 <= j < len(items) and j not in selset:
                items[i], items[j] = items[j], items[i]
                selset.discard(i)
                selset.add(j)
        self.lb.delete(0, "end")
        for it in items:
            self.lb.insert("end", it)
        for i in selset:
            self.lb.selection_set(i)
        self._notify_channel_changed(self)

    def collect(self):
        cfg = super().collect()
        cfg.files = list(self.lb.get(0, "end"))
        if not cfg.files:
            raise ValueError("أضف ملف فيديو واحداً على الأقل إلى القائمة")
        cfg.loop = self.loop.get()
        cfg.shuffle = self.shuffle.get()
        cfg.continuous = self.continuous.get()
        cfg.realtime = self.realtime.get()
        return cfg

    # ---- حفظ/استرجاع قائمة الملفات وعرض الشريط الجانبي وتعديلات الفيديو
    def extra_settings(self):
        try:
            files = [str(x) for x in self.lb.get(0, "end")]
        except Exception:  # noqa
            files = []
        d = super().extra_settings()
        d.update({"files": files})
        # ملاحظة: عرض الشريط الجانبي (sidebar_width) قيمة عامة واحدة تُحفظ في إعدادات البرنامج
        # تحت المفتاح playlist_sidebar_width وليس منفصلاً لكل قناة.
        return d

    def apply_extra_settings(self, data):
        data = data or {}
        super().apply_extra_settings(data)
        files = data.get("files") or []
        try:
            self.lb.delete(0, "end")
            if isinstance(files, list):
                for f in files:
                    if isinstance(f, str) and f.strip():
                        self.lb.insert("end", f)
        except Exception:  # noqa
            pass
        try:
            self._notify_channel_changed(self)
        except Exception:  # noqa
            pass

    # ---- أمر ترميز ملف واحد (يُستخدم في الوضعين)
    def encoder_cmd(self, cfg, f, offset, has_audio, target, now_name=None,
                    next_name=None, duration=None):
        s = cfg.s
        vf = build_vf(s, with_fps=True)
        if now_name is None:
            now_name = os.path.basename(f)
        graph, logo_path = self._build_overlay(vf, now_name, next_name, duration, logo_index=1)
        cmd = [cfg.ffmpeg, "-hide_banner"]
        if cfg.realtime:
            cmd += ["-re"]
        cmd += ["-i", f]
        if logo_path:
            # إدخال إضافي لصورة اللوجو (يُركَّب فوق الفيديو بـ overlay)
            cmd += ["-i", logo_path]
        # ملف بلا صوت: نولّد صمتاً حتى تبقى بنية البث ثابتة بين الملفات
        fake_audio = (not s.noaudio) and (not has_audio)
        if fake_audio:
            cl = "mono" if s.ac == 1 else "stereo"
            cmd += ["-f", "lavfi", "-i", f"anullsrc=r={s.ar}:cl={cl}"]
        if graph:
            cmd += ["-filter_complex", graph, "-map", "[vout]"]
        else:
            cmd += ["-map", "0:v:0"]
        if not s.noaudio:
            # ترتيب الإدخالات: 0 = الفيديو، ثم اللوجو (إن وُجد)، ثم الصوت الصامت (إن وُجد)
            audio_idx = (2 if logo_path else 1) if fake_audio else 0
            cmd += ["-map", f"{audio_idx}:a:0"]
        if (not graph) and vf:
            cmd += ["-vf", vf]
        cmd += s.vargs + s.aargs + cfg.extra
        if fake_audio:
            cmd += ["-shortest"]
        cmd += ["-output_ts_offset", f"{offset:.3f}", "-f", "mpegts", target]
        return cmd

    def run_job(self, cfg):
        try:
            if cfg.continuous:
                self.run_continuous(cfg)
            else:
                self.run_separate(cfg)
        finally:
            self._cleanup_overlay_tmp()

    # ---- الوضع المتصل: عملية إرسال واحدة دائمة + مرمّز لكل ملف
    def start_relay(self, cfg):
        s = cfg.s
        cmd = [cfg.ffmpeg, "-hide_banner", "-loglevel", "warning", "-nostats",
               "-probesize", "2000000", "-analyzeduration", "2000000",
               "-f", "mpegts", "-i", "pipe:0", "-c", "copy", "-f", "mpegts", s.url]
        self.q.put(("log", "$ " + fmt_cmd(cmd)))
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.PIPE, creationflags=PROC_FLAGS)
        except OSError as e:
            self.q.put(("log", f"تعذر تشغيل ffmpeg: {e}"))
            return None
        self.proc2 = p
        threading.Thread(target=self._relay_log, args=(p,), daemon=True).start()
        return p

    def _relay_log(self, p):
        try:
            for line in io.TextIOWrapper(p.stderr, encoding="utf-8", errors="replace"):
                line = line.strip()
                if line:
                    self.q.put(("log", "[إرسال] " + line))
        except (OSError, ValueError):
            pass

    def _close_relay(self, relay):
        if relay is None:
            return
        try:
            relay.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            relay.wait(3)
        except subprocess.TimeoutExpired:
            self._term(relay)
        self.proc2 = None

    def run_encoder(self, cmd, relay):
        """يشغّل مرمّز ملف واحد ويمرّر مخرجه (MPEG-TS) إلى عملية الإرسال. يرجع (الكود، مدة الخرج)."""
        self.q.put(("log", "$ " + fmt_cmd(cmd)))
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, creationflags=PROC_FLAGS)
        except OSError as e:
            self.q.put(("log", f"تعذر التشغيل: {e}"))
            return -1, 0.0
        self.proc = p
        if self.stop_event.is_set():
            self._term(p)

        def copier():
            # نمرّر حزم TS كاملة فقط (مضاعفات 188 بايت) كي لا يتلف قطع الملف الحدود بين الملفات
            buf = bytearray()
            dead = False
            try:
                while True:
                    chunk = p.stdout.read1(65536)
                    if not chunk:
                        break
                    buf += chunk
                    n = len(buf) // 188 * 188
                    if n:
                        if not dead:
                            try:
                                relay.stdin.write(bytes(buf[:n]))
                                relay.stdin.flush()
                            except (OSError, ValueError):
                                dead = True
                        del buf[:n]
            except (OSError, ValueError):
                pass

        t = threading.Thread(target=copier, daemon=True)
        t.start()
        out_t = 0.0
        try:
            for line in io.TextIOWrapper(p.stderr, encoding="utf-8", errors="replace"):
                line = line.strip()
                if not line:
                    continue
                if line.startswith("frame=") or line.startswith("size="):
                    m = TIME_RE.search(line)
                    if m:
                        out_t = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
                    self.q.put(("stat", line))
                else:
                    self.q.put(("log", line))
        except (OSError, ValueError):
            pass
        rc = p.wait()
        t.join(5)
        self.proc = None
        return rc, out_t

    def run_continuous(self, cfg):
        relay = self.start_relay(cfg)
        if relay is None:
            return
        offset = 0.0  # الوقت المتراكم حتى تبقى الطوابع الزمنية متصلة بين الملفات
        try:
            while not self.stop_event.is_set():
                order = list(cfg.files)
                if cfg.shuffle:
                    random.shuffle(order)
                ok = 0
                idx = 0
                n = len(order)
                while idx < n and not self.stop_event.is_set():
                    f = order[idx]
                    if not os.path.isfile(f):
                        self.q.put(("log", f"الملف غير موجود: {f}"))
                        idx += 1
                        continue
                    dur, has_v, has_a = probe_info(cfg.ffmpeg, f)
                    if not has_v:
                        self.q.put(("log", f"الملف بلا فيديو، تم تخطيه: {os.path.basename(f)}"))
                        idx += 1
                        continue
                    if relay.poll() is not None:
                        self.q.put(("log", "توقفت عملية الإرسال، جاري إعادة تشغيلها..."))
                        relay = self.start_relay(cfg)
                        if relay is None:
                            return
                    now_name = os.path.basename(f)
                    next_name = next_playlist_name(order, idx, cfg.loop)
                    cmd = self.encoder_cmd(cfg, f, offset, has_a, "pipe:1",
                                           now_name, next_name, dur)
                    self.q.put(("now", now_name))
                    t0 = time.time()
                    try:
                        rc, out_t = self.run_encoder(cmd, relay)
                    finally:
                        self._cleanup_overlay_tmp()
                    el = time.time() - t0
                    skipped = self.skip_event.is_set()
                    self.skip_event.clear()
                    step = -1 if getattr(self, "_skip_dir", 1) < 0 else 1
                    self._skip_dir = 1
                    if self.stop_event.is_set():
                        break
                    if skipped or rc == 0:
                        ok += 1
                        offset += out_t if out_t > 0 else (el if (skipped or not dur) else dur)
                    else:
                        self.q.put(("log", f"فشل تشغيل الملف (الكود {rc})"))
                    # زر السابق يرجع للملف الذي قبله (مع الدوران)، والتالي/الطبيعي يتقدم
                    if skipped and step < 0:
                        idx = (idx - 1) % n
                    else:
                        idx += 1
                if not cfg.loop or self.stop_event.is_set():
                    break
                if ok == 0:
                    self.q.put(("log", "لم ينجح تشغيل أي ملف، تم إيقاف التكرار."))
                    break
        finally:
            self._close_relay(relay)

    # ---- الوضع القديم: عملية ffmpeg مستقلة لكل ملف (قد يحدث انقطاع بسيط بين الملفات)
    def run_separate(self, cfg):
        s = cfg.s
        offset = 0.0
        while not self.stop_event.is_set():
            order = list(cfg.files)
            if cfg.shuffle:
                random.shuffle(order)
            ok = 0
            idx = 0
            n = len(order)
            while idx < n and not self.stop_event.is_set():
                f = order[idx]
                if not os.path.isfile(f):
                    self.q.put(("log", f"الملف غير موجود: {f}"))
                    idx += 1
                    continue
                dur, has_v, has_a = probe_info(cfg.ffmpeg, f)
                if not has_v:
                    self.q.put(("log", f"الملف بلا فيديو، تم تخطيه: {os.path.basename(f)}"))
                    idx += 1
                    continue
                now_name = os.path.basename(f)
                next_name = next_playlist_name(order, idx, cfg.loop)
                cmd = self.encoder_cmd(cfg, f, offset, has_a, s.url,
                                       now_name, next_name, dur)
                self.q.put(("now", now_name))
                t0 = time.time()
                try:
                    rc = self.run_proc(cmd)
                finally:
                    self._cleanup_overlay_tmp()
                el = time.time() - t0
                skipped = self.skip_event.is_set()
                self.skip_event.clear()
                step = -1 if getattr(self, "_skip_dir", 1) < 0 else 1
                self._skip_dir = 1
                if self.stop_event.is_set():
                    break
                if skipped or rc == 0:
                    ok += 1
                    offset += el if (skipped or not dur) else dur
                else:
                    self.q.put(("log", f"فشل تشغيل الملف (الكود {rc})"))
                # زر السابق يرجع للملف الذي قبله (مع الدوران)، والتالي/الطبيعي يتقدم
                if skipped and step < 0:
                    idx = (idx - 1) % n
                else:
                    idx += 1
            if not cfg.loop or self.stop_event.is_set():
                break
            if ok == 0:
                self.q.put(("log", "لم ينجح تشغيل أي ملف، تم إيقاف التكرار."))
                break

class PlaylistEditsDialog(PToplevel):
    """نافذة «✎ التعديلات» لأي قناة (شاشة/رابط/قائمة تشغيل/تشويش): ثلاث صفحات (اللوجو / بيانات العرض / إعلان)."""

    def __init__(self, tab):
        super().__init__(tab.winfo_toplevel())
        self.withdraw()          # تُبنى مخفية ثم تُعرض دفعة واحدة (بدون وميض)
        self.tab = tab
        self.cfg = tab.overlay_config()
        self.configure(fg_color=BG)
        try:
            self.transient(tab.winfo_toplevel())
        except Exception:  # noqa
            pass
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self._win_w = max(720, min(840, sw - 60))
        self._win_h = max(540, min(600, sh - 90))
        self.minsize(680, 520)

        self._make_vars()

        top = PFrame(self, fg_color=CARD, border_color=BORDER, border_width=1, corner_radius=10)
        top.pack(fill="x", padx=10, pady=(10, 6))
        self._hdr = lbl(top, "", ACCENT, 14, True)
        self._hdr.pack(anchor="w", padx=12, pady=(8, 0))
        lbl(top, "تُضاف التعديلات فوق الفيديو عند بدء البث (أو إعادة تشغيل القناة)، وتُحفظ مع إعدادات القناة.",
            MUTED, 11).pack(anchor="w", padx=12, pady=(2, 8))

        self.tv = PTabview(self, fg_color=CARD, border_color=BORDER, border_width=1, corner_radius=10,
                           segmented_button_fg_color=FIELD,
                           segmented_button_selected_color=ACCENT,
                           segmented_button_selected_hover_color=ACCENT_H,
                           segmented_button_unselected_color=CARD,
                           segmented_button_unselected_hover_color="#1c1c22",
                           text_color="#ffffff")
        self.tv.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        self.tv.set_font(font(13, True))
        self.page_logo = self.tv.add("اللوجو")
        self.page_info = self.tv.add("بيانات العرض")
        self.page_ad = self.tv.add("إعلان")
        self._build_logo_page()
        self._build_info_page()
        self._build_ad_page()

        bot = PFrame(self, fg_color="transparent")
        bot.pack(fill="x", padx=12, pady=(0, 10))
        btn(bot, "استرجاع الافتراضي", self._reset_defaults, "neutral", width=130).pack(side="left", padx=2)
        btn(bot, "حفظ التعديلات", self._save, "green", width=130).pack(side="right", padx=2)
        btn(bot, "إلغاء", self._cancel, "neutral", width=90).pack(side="right", padx=2)

        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda e: self._cancel())
        self.reload(refresh_vars=False)
        self.show()

    def reload(self, refresh_vars=True):
        """تحديث النافذة من إعدادات القناة الحالية (اسم القناة + القيم المحفوظة)."""
        self.cfg = self.tab.overlay_config()
        if refresh_vars:
            self._set_vars_from(self.cfg)
        self.title(f"✎ التعديلات — {self.tab.ch_name}")
        self._hdr.configure(text=f"تعديلات الفيديو للقناة: {self.tab.ch_name}")
        self._refresh_logo_info()
        self._on_logo_scale(self.logo_scale.get())

    def show(self):
        """عرض النافذة في منتصف النافذة الرئيسية وإحضارها للأمام."""
        root = self.tab.winfo_toplevel()
        try:
            if self.state() == "withdrawn":
                self.update_idletasks()
                w, h = sc(self._win_w), sc(self._win_h)
                x = root.winfo_rootx() + max(0, (root.winfo_width() - w) // 2)
                y = root.winfo_rooty() + max(0, (root.winfo_height() - h) // 3)
                self.geometry(f"{self._win_w}x{self._win_h}+{x}+{y}")
                self.deiconify()
            self.lift()
            self.focus_force()
        except Exception:  # noqa
            pass

    # ---- المتغيّرات وقراءتها/كتابتها
    @staticmethod
    def _dir_label(code):
        for key, label in OVERLAY_TICKER_DIRS:
            if key == code:
                return label
        return OVERLAY_TICKER_DIRS[0][1]

    @staticmethod
    def _dir_code(label):
        for key, lbl_ in OVERLAY_TICKER_DIRS:
            if lbl_ == label:
                return key
        return "rtl"

    def _make_vars(self):
        d = default_overlay_config()
        self.logo_on = tk.BooleanVar(value=bool(d["logo"]["enabled"]))
        self.logo_path = tk.StringVar(value="")
        self.logo_x = tk.StringVar(value="")
        self.logo_y = tk.StringVar(value="")
        self.logo_scale = tk.DoubleVar(value=100.0)
        self.info_on = tk.BooleanVar(value=bool(d["info"]["enabled"]))
        for pre in ("name", "next", "cd"):
            setattr(self, f"{pre}_on", tk.BooleanVar(value=True))
            setattr(self, f"{pre}_x", tk.StringVar(value="0"))
            setattr(self, f"{pre}_y", tk.StringVar(value="0"))
            setattr(self, f"{pre}_size", tk.StringVar(value="24"))
            setattr(self, f"{pre}_color", tk.StringVar(value="#ffffff"))
        self.tick_on = tk.BooleanVar(value=bool(d["ticker"]["enabled"]))
        self.tick_text = tk.StringVar(value="")
        self.tick_x = tk.StringVar(value="0")
        self.tick_y = tk.StringVar(value="0")
        self.tick_size = tk.StringVar(value="24")
        self.tick_color = tk.StringVar(value="#ffffff")
        self.tick_speed = tk.StringVar(value="120")
        self.tick_dir = tk.StringVar(value=OVERLAY_TICKER_DIRS[0][1])
        self._set_vars_from(self.cfg)

    def _set_vars_from(self, c):
        lg = c["logo"]
        self.logo_on.set(bool(lg["enabled"]))
        self.logo_path.set(str(lg["path"]))
        self.logo_x.set(str(lg["x"]))
        self.logo_y.set(str(lg["y"]))
        self.logo_scale.set(float(lg["scale"]))
        self.info_on.set(bool(c["info"]["enabled"]))
        for key, pre in (("name", "name"), ("next", "next"), ("countdown", "cd")):
            it = c["info"][key]
            getattr(self, f"{pre}_on").set(bool(it["enabled"]))
            getattr(self, f"{pre}_x").set(str(it["x"]))
            getattr(self, f"{pre}_y").set(str(it["y"]))
            getattr(self, f"{pre}_size").set(str(it["size"]))
            getattr(self, f"{pre}_color").set(str(it["color"]))
        t = c["ticker"]
        self.tick_on.set(bool(t["enabled"]))
        self.tick_text.set(str(t["text"]))
        self.tick_x.set(str(t["x"]))
        self.tick_y.set(str(t["y"]))
        self.tick_size.set(str(t["size"]))
        self.tick_color.set(str(t["color"]))
        self.tick_speed.set(str(t["speed"]))
        self.tick_dir.set(self._dir_label(t["direction"]))

    def show_page(self, name):
        """تبديل الصفحة برمجياً (نفس ما يحدث عند الضغط على زر الصفحة في الأعلى)."""
        try:
            self.tv.set(name)
        except Exception:  # noqa
            pass

    # ---- صفحات النافذة
    def _color_row(self, parent, var):
        box = PFrame(parent, fg_color="transparent")
        ent(box, var, 8).pack(side="left")
        sw = PButton(box, text="", width=28, height=28, corner_radius=6, fg_color="#ffffff",
                           hover_color=GRAY_H, border_width=1, border_color=BORDER,
                           command=lambda v=var: self._pick_color(v))
        sw.pack(side="left", padx=(4, 0))

        def upd(*_a):
            try:
                col = normalize_overlay_color(var.get(), "")
                if col:
                    sw.configure(fg_color=col)
            except Exception:  # noqa
                pass
        var.trace_add("write", upd)
        upd()
        return box

    def _pick_color(self, var):
        try:
            from tkinter import colorchooser
            cur = normalize_overlay_color(var.get(), "#ffffff")
            res = colorchooser.askcolor(color=cur, parent=self, title="اختر لون الخط")
            if res and res[1]:
                var.set(str(res[1]).lower())
        except Exception:  # noqa
            pass

    def _build_logo_page(self):
        p = self.page_logo
        chk(p, "تفعيل اللوجو على الفيديو", self.logo_on).pack(anchor="w", padx=14, pady=(12, 8))
        r = PFrame(p, fg_color="transparent")
        r.pack(fill="x", padx=14, pady=3)
        lbl(r, "ملف اللوجو (PNG بخلفية شفافة أو JPG):", MUTED, 12).pack(side="left", padx=(0, 6))
        ent(r, self.logo_path, 34).pack(side="left", fill="x", expand=True)
        btn(r, "استعراض...", self._browse_logo, "primary", width=90).pack(side="left", padx=(6, 0))
        self.logo_info_lbl = lbl(p, "", MUTED, 11)
        self.logo_info_lbl.pack(anchor="w", padx=14, pady=(0, 6))
        self.logo_path.trace_add("write", lambda *a: self._refresh_logo_info())

        r2 = PFrame(p, fg_color="transparent")
        r2.pack(fill="x", padx=14, pady=4)
        lbl(r2, "الموضع X (بكسل):", MUTED, 12).pack(side="left")
        ent(r2, self.logo_x, 6).pack(side="left", padx=(4, 14))
        lbl(r2, "الموضع Y (بكسل):", MUTED, 12).pack(side="left")
        ent(r2, self.logo_y, 6).pack(side="left", padx=(4, 14))
        lbl(r2, "Scale الحجم %:", MUTED, 12).pack(side="left")
        self.logo_scale_lbl = lbl(r2, f"{int(round(self.logo_scale.get()))}%", TEXT, 12, True, width=52)
        self.logo_scale_lbl.pack(side="left", padx=(4, 0))
        r3 = PFrame(p, fg_color="transparent")
        r3.pack(fill="x", padx=14, pady=(2, 6))
        self.logo_slider = PSlider(r3, from_=5, to=300, number_of_steps=295,
                                         variable=self.logo_scale, command=self._on_logo_scale,
                                         progress_color=ACCENT, button_color=ACCENT,
                                         button_hover_color=ACCENT_H, fg_color=GRAY)
        self.logo_slider.pack(side="left", fill="x", expand=True)
        try:
            self.logo_slider.set(float(self.logo_scale.get()))
        except Exception:  # noqa
            pass
        self.logo_scale.trace_add("write", lambda *a: self._on_logo_scale(self.logo_scale.get()))
        lbl(p, "اللوجو يظهر أعلى الفيديو طوال مدة التشغيل. الإحداثيات بالبكسل من الزاوية العليا اليسرى للفيديو الناتج.",
            MUTED, 11).pack(anchor="w", padx=14, pady=(8, 0))
        lbl(p, "مقاس الفيديو الافتراضي: العرض 1280 بكسل، الارتفاع 720 بكسل.",
            MUTED, 11).pack(anchor="w", padx=14, pady=(2, 0))
        lbl(p, "Scale 100% = الحجم الأصلي للصورة؛ 50% = نصفه، 200% = ضعفه.",
            MUTED, 11).pack(anchor="w", padx=14, pady=(2, 4))

    def _on_logo_scale(self, value):
        try:
            iv = int(round(float(value)))
            self.logo_scale_lbl.configure(text=f"{iv}%")
        except Exception:  # noqa
            pass

    def _refresh_logo_info(self):
        try:
            p = self.logo_path.get().strip()
            if not p:
                self.logo_info_lbl.configure(text="لم يتم اختيار صورة بعد.", text_color=MUTED)
                return
            if not os.path.isfile(p):
                self.logo_info_lbl.configure(text="⚠ الملف غير موجود.", text_color=RED)
                return
            size = image_dimensions(p)
            if size:
                self.logo_info_lbl.configure(text=f"أبعاد الصورة: العرض {size[0]} بكسل، الارتفاع {size[1]} بكسل", text_color=MUTED)
            else:
                self.logo_info_lbl.configure(text="ملف صورة", text_color=MUTED)
        except Exception:  # noqa
            pass

    def _browse_logo(self):
        p = filedialog.askopenfilename(
            parent=self, title="اختر صورة اللوجو",
            filetypes=[("صور", "*.png *.jpg *.jpeg *.bmp *.gif *.webp"), ("كل الملفات", "*.*")])
        if p:
            self.logo_path.set(p)

    def _build_info_page(self):
        p = self.page_info
        chk(p, "تفعيل بيانات العرض على الفيديو (اسم الفيديو الحالي/التالي والعدّ العكسي)", self.info_on).pack(
            anchor="w", padx=14, pady=(10, 4))
        groups = (
            ("اسم الفيديو الحالي", "name"),
            ("اسم الفيديو التالي", "next"),
            ("العدّ العكسي حتى نهاية الفيديو (mm:ss)", "cd"),
        )
        for title, pre in groups:
            box = PFrame(p, fg_color=FIELD, corner_radius=8)
            box.pack(fill="x", padx=14, pady=4)
            r1 = PFrame(box, fg_color="transparent")
            r1.pack(fill="x", padx=10, pady=(6, 2))
            chk(r1, title, getattr(self, f"{pre}_on")).pack(side="left")
            r2 = PFrame(box, fg_color="transparent")
            r2.pack(fill="x", padx=10, pady=(0, 6))
            lbl(r2, "X (بكسل):", MUTED, 12).pack(side="left")
            ent(r2, getattr(self, f"{pre}_x"), 5).pack(side="left", padx=(4, 10))
            lbl(r2, "Y (بكسل):", MUTED, 12).pack(side="left")
            ent(r2, getattr(self, f"{pre}_y"), 5).pack(side="left", padx=(4, 10))
            lbl(r2, "حجم الخط (px):", MUTED, 12).pack(side="left")
            ent(r2, getattr(self, f"{pre}_size"), 5).pack(side="left", padx=(4, 10))
            lbl(r2, "لون الخط:", MUTED, 12).pack(side="left")
            self._color_row(r2, getattr(self, f"{pre}_color")).pack(side="left", padx=(4, 0))
        lbl(p, "اسم الفيديو الحالي = الملف أو المصدر الذي يُبث الآن (بدون امتداد الملف).",
            MUTED, 11).pack(anchor="w", padx=14, pady=(8, 0))
        lbl(p, "اسم الفيديو التالي = الملف التالي في قائمة التشغيل (أو — إن لم يوجد).",
            MUTED, 11).pack(anchor="w", padx=14, pady=(2, 0))
        lbl(p, "العدّ العكسي = الوقت المتبقي حتى نهاية الفيديو (دقائق:ثوانٍ).",
            MUTED, 11).pack(anchor="w", padx=14, pady=(2, 0))
        lbl(p, "يظهر العدّ العكسي في المصادر التي لها مدة معروفة فقط (ملفات الفيديو).",
            MUTED, 11).pack(anchor="w", padx=14, pady=(2, 0))
        lbl(p, "الإحداثيات بالبكسل من الزاوية العليا اليسرى للفيديو الناتج.",
            MUTED, 11).pack(anchor="w", padx=14, pady=(2, 4))

    def _build_ad_page(self):
        p = self.page_ad
        chk(p, "تفعيل السطر المتحرك (إعلان) على الفيديو", self.tick_on).pack(anchor="w", padx=14, pady=(12, 6))
        r1 = PFrame(p, fg_color="transparent")
        r1.pack(fill="x", padx=14, pady=3)
        lbl(r1, "نص الإعلان:", MUTED, 12).pack(side="left", padx=(0, 6))
        ent(r1, self.tick_text, 48).pack(side="left", fill="x", expand=True)
        r2 = PFrame(p, fg_color="transparent")
        r2.pack(fill="x", padx=14, pady=4)
        lbl(r2, "X (بكسل):", MUTED, 12).pack(side="left")
        ent(r2, self.tick_x, 5).pack(side="left", padx=(4, 12))
        lbl(r2, "Y (بكسل):", MUTED, 12).pack(side="left")
        ent(r2, self.tick_y, 5).pack(side="left", padx=(4, 12))
        lbl(r2, "حجم الخط (px):", MUTED, 12).pack(side="left")
        ent(r2, self.tick_size, 5).pack(side="left", padx=(4, 12))
        lbl(r2, "لون الخط:", MUTED, 12).pack(side="left")
        self._color_row(r2, self.tick_color).pack(side="left", padx=(4, 0))
        r3 = PFrame(p, fg_color="transparent")
        r3.pack(fill="x", padx=14, pady=4)
        lbl(r3, "السرعة (بكسل/ثانية):", MUTED, 12).pack(side="left")
        ent(r3, self.tick_speed, 5).pack(side="left", padx=(4, 14))
        lbl(r3, "اتجاه الحركة:", MUTED, 12).pack(side="left")
        self.tick_dir_cmb = cmb(r3, self.tick_dir, [lbl_ for _, lbl_ in OVERLAY_TICKER_DIRS],
                                width=22, readonly=True)
        self.tick_dir_cmb.pack(side="left", padx=(4, 0))
        lbl(p, "سطر نصي يتحرك باستمرار على الفيديو ويعود للبدء تلقائياً بعد خروجه من الشاشة.",
            MUTED, 11).pack(anchor="w", padx=14, pady=(8, 0))
        lbl(p, "في الحركة الأفقية (يمين إلى يسار): يحدَّد المكان الرأسي بإحداثي Y.",
            MUTED, 11).pack(anchor="w", padx=14, pady=(2, 0))
        lbl(p, "في الحركة العمودية (أعلى إلى أسفل): يحدَّد المكان الأفقي بإحداثي X.",
            MUTED, 11).pack(anchor="w", padx=14, pady=(2, 0))
        lbl(p, "السرعة = عدد البكسلات التي يتحركها النص في الثانية.",
            MUTED, 11).pack(anchor="w", padx=14, pady=(2, 4))

    # ---- الحفظ / الإلغاء / الافتراضي
    def _read_int(self, var, label, lo, hi):
        raw = str(var.get()).strip()
        try:
            if raw == "":
                raise ValueError
            v = int(round(float(raw)))
        except (TypeError, ValueError):
            show_msg(self, "قيمة غير صحيحة", f"«{label}» يجب أن يكون رقماً صحيحاً.")
            return None
        if v < lo or v > hi:
            show_msg(self, "قيمة خارج النطاق", f"«{label}» يجب أن يكون بين {lo} و {hi}.")
            return None
        return v

    def _read_color(self, var, label):
        s = str(var.get()).strip()
        if not re.fullmatch(r"#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})", s):
            show_msg(self, "لون غير صحيح",
                     f"«{label}»: اكتب اللون بصيغة hex مثل #ffffff أو #ffcc00، أو اختره بزر اللون.")
            return None
        return normalize_overlay_color(s, "#ffffff")

    def _reset_defaults(self):
        self._set_vars_from(default_overlay_config())
        self._refresh_logo_info()

    def _cancel(self):
        self.withdraw()   # إخفاء فقط: إعادة الفتح فورية بدون إعادة بناء

    def _save(self):
        specs = (
            ("logo_x", "الموضع X للوجو", -4000, 10000),
            ("logo_y", "الموضع Y للوجو", -4000, 10000),
            ("logo_scale", "Scale حجم اللوجو", 1, 500),
            ("name_x", "اسم الفيديو الحالي — X", -4000, 10000),
            ("name_y", "اسم الفيديو الحالي — Y", -4000, 10000),
            ("name_size", "اسم الفيديو الحالي — حجم الخط", 4, 400),
            ("next_x", "اسم الفيديو التالي — X", -4000, 10000),
            ("next_y", "اسم الفيديو التالي — Y", -4000, 10000),
            ("next_size", "اسم الفيديو التالي — حجم الخط", 4, 400),
            ("cd_x", "العدّ العكسي — X", -4000, 10000),
            ("cd_y", "العدّ العكسي — Y", -4000, 10000),
            ("cd_size", "العدّ العكسي — حجم الخط", 4, 400),
            ("tick_x", "الإعلان — X", -4000, 10000),
            ("tick_y", "الإعلان — Y", -4000, 10000),
            ("tick_size", "الإعلان — حجم الخط", 4, 400),
            ("tick_speed", "سرعة الإعلان", 1, 3000),
        )
        vals = {}
        for attr, label, lo, hi in specs:
            v = self._read_int(getattr(self, attr), label, lo, hi)
            if v is None:
                return
            vals[attr] = v
        colors = {}
        for attr, label in (("name_color", "اسم الفيديو الحالي"), ("next_color", "اسم الفيديو التالي"),
                            ("cd_color", "العدّ العكسي"), ("tick_color", "الإعلان")):
            c = self._read_color(getattr(self, attr), label)
            if c is None:
                return
            colors[attr] = c
        lp = self.logo_path.get().strip()
        if self.logo_on.get():
            if not lp:
                show_msg(self, "اللوجو", "اختر ملف صورة للوجو أولاً أو ألغِ تفعيل اللوجو.")
                return
            if not os.path.isfile(lp):
                show_msg(self, "اللوجو", "ملف صورة اللوجو غير موجود. اختر صورة أخرى أو ألغِ تفعيل اللوجو.")
                return
        cfg = {
            "logo": {"enabled": bool(self.logo_on.get()), "path": lp,
                     "x": vals["logo_x"], "y": vals["logo_y"], "scale": vals["logo_scale"]},
            "info": {
                "enabled": bool(self.info_on.get()),
                "name": {"enabled": bool(self.name_on.get()), "x": vals["name_x"], "y": vals["name_y"],
                         "size": vals["name_size"], "color": colors["name_color"]},
                "next": {"enabled": bool(self.next_on.get()), "x": vals["next_x"], "y": vals["next_y"],
                         "size": vals["next_size"], "color": colors["next_color"]},
                "countdown": {"enabled": bool(self.cd_on.get()), "x": vals["cd_x"], "y": vals["cd_y"],
                              "size": vals["cd_size"], "color": colors["cd_color"]},
            },
            "ticker": {"enabled": bool(self.tick_on.get()), "text": self.tick_text.get().strip(),
                       "x": vals["tick_x"], "y": vals["tick_y"], "size": vals["tick_size"],
                       "color": colors["tick_color"], "speed": vals["tick_speed"],
                       "direction": self._dir_code(self.tick_dir.get())},
        }
        self.tab.set_overlay_config(cfg)
        app = getattr(self.tab, "app", None)
        if app is not None and hasattr(app, "_note"):
            try:
                app._note("✓ حُفظت تعديلات الفيديو — تُطبَّق عند بدء/إعادة تشغيل القناة")
            except Exception:  # noqa
                pass
        self.withdraw()

    def destroy(self):
        try:
            if getattr(self.tab, "_edits_dlg", None) is self:
                self.tab._edits_dlg = None
        except Exception:  # noqa
            pass
        super().destroy()


# ----------------------------------------------------------------------------
# نافذة تحديد مناطق تجاهل OCR: إطار من الفيديو + مربعات قابلة للتحريك وتغيير الحجم
# ----------------------------------------------------------------------------
class IgnoreRegionsDialog(PToplevel):
    CLR_RECT = "#ff4d4f"
    CLR_BLUR = "#22c55e"
    CLR_SEL = "#ffcc00"
    CLR_NEW = "#00e5ff"
    KIND_IGNORE = "تجاهل OCR"
    KIND_BLUR = "تمويه دائم"

    def __init__(self, parent, cv2, Image, ImageTk):
        super().__init__(parent.winfo_toplevel())
        self.withdraw()
        self.tab = parent
        self.cv2 = cv2
        self.Image = Image
        self.ImageTk = ImageTk
        self.title("مناطق تجاهل/تمويه — تجاهل مربعات من فحص النصوص أو موّه مربعاً بعينه")
        self.configure(fg_color=BG)
        try:
            self.transient(parent.winfo_toplevel())
        except Exception:  # noqa
            pass
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = max(760, min(1180, sw - 60))
        h = max(520, min(800, sh - 70))
        self.geometry(f"{w}x{h}")
        self.minsize(700, 460)

        self.frame_bgr = None
        self.pil = None
        self.photo = None
        self.iw = self.ih = 0
        self.view = None  # (ox, oy, scale)
        self.desc = ""
        self.last_path = None
        self.regions = [tuple(r) for r in getattr(parent, "ignore_regions", [])]
        self.kinds = ["ignore"] * len(self.regions)
        blur_list = [tuple(r) for r in getattr(parent, "blur_regions", [])]
        self.regions += blur_list
        self.kinds += ["blur"] * len(blur_list)
        self.kind_var = tk.StringVar(value=self.KIND_IGNORE)
        self.sel = None
        self.drag = None
        self._resize_job = None

        top = PFrame(self, fg_color=CARD, corner_radius=10, border_width=1, border_color=BORDER)
        top.pack(fill="x", padx=10, pady=(10, 6))
        r1 = PFrame(top, fg_color="transparent")
        r1.pack(fill="x", padx=8, pady=(8, 4))
        self.time_var = tk.StringVar(value="0")
        btn(r1, "التقاط من المصدر الحالي", self._load_from_current, "primary", width=170).pack(side="left")
        lbl(r1, "الوقت (ثانية):", MUTED, 12).pack(side="left", padx=(10, 4))
        ent(r1, self.time_var, 6).pack(side="left")
        btn(r1, "فتح صورة/فيديو...", self._open_file, "neutral", width=135).pack(side="left", padx=(10, 4))
        btn(r1, "حذف المحدد", self._delete_selected, "neutral", width=95).pack(side="left", padx=4)
        btn(r1, "مسح الكل", self._clear_all, "danger", width=80).pack(side="left", padx=4)
        btn(r1, "إلغاء", self.destroy, "neutral", width=70).pack(side="right", padx=(4, 0))
        btn(r1, "حفظ المناطق", self._save, "primary", width=105).pack(side="right", padx=4)

        r1b = PFrame(top, fg_color="transparent")
        r1b.pack(fill="x", padx=8, pady=(0, 4))
        lbl(r1b, "نوع المربع الجديد:", MUTED, 12).pack(side="left")
        PSegmented(r1b, values=[self.KIND_IGNORE, self.KIND_BLUR], variable=self.kind_var,
                               fg_color=FIELD, selected_color=ACCENT, selected_hover_color=ACCENT_H,
                               unselected_color=GRAY, unselected_hover_color=GRAY_H,
                               text_color=TEXT, font=font(12)).pack(side="left", padx=(6, 10))
        btn(r1b, "تبديل نوع المحدد", self._toggle_kind, "neutral", width=125).pack(side="left", padx=(0, 8))
        lbl(r1b, "الأحمر: يُستبعد من فحص OCR  |  الأخضر: يُموَّه دائماً في كل الإطارات بلا حاجة لاكتشافه",
            MUTED, 12).pack(side="left")

        hint = PFrame(top, fg_color="transparent")
        hint.pack(fill="x", padx=8, pady=(0, 8))
        lbl(hint, "اسحب بالماوس لرسم مربع • انقر على مربع لتحديده ثم اسحبه للتحريك أو اسحب أحد المقابض لتغيير الحجم • Delete يحذف المحدد",
            MUTED, 12).pack(side="left")

        wrap = PFrame(self, fg_color=CARD, corner_radius=10, border_width=1, border_color=BORDER)
        wrap.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        self.canvas = tk.Canvas(wrap, bg="#050507", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True, padx=6, pady=6)
        self.canvas.bind("<Button-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_motion)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Delete>", self._on_delete_key)
        self.canvas.bind("<BackSpace>", self._on_delete_key)
        self.canvas.bind("<Escape>", self._on_escape)
        self.canvas.bind("<Configure>", self._on_canvas_configure)

        bot = PFrame(self, fg_color="transparent")
        bot.pack(fill="x", padx=14, pady=(0, 10))
        self.info_var = tk.StringVar(value="لم يتم تحميل إطار بعد")
        lbl(bot, textvariable=self.info_var, color=TEXT, size=12).pack(side="left")

        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", lambda e: self.destroy())
        self.update_idletasks()
        self.deiconify()
        self.lift()
        try:
            self.grab_set()
        except Exception:  # noqa
            pass
        self.after(60, self._load_from_current)

    # ---- تحميل الإطارات
    def _time_value(self):
        try:
            return max(0.0, float(str(self.time_var.get()).strip().replace(",", ".") or "0"))
        except ValueError:
            raise ValueError("قيمة الوقت غير صحيحة")

    def _load_from_current(self):
        try:
            frame, desc = self.tab._grab_preview_frame(self.cv2, self._time_value(), path=self.last_path)
        except Exception as e:  # noqa
            self.info_var.set(f"تعذر التقاط إطار من المصدر: {e} — استخدم زر «فتح صورة/فيديو...»")
            return
        self._set_frame(frame, desc)

    def _open_file(self):
        exts = " ".join("*" + e for e in VIDEO_EXTS)
        types = [("صور وفيديو", f"{exts} *.png *.jpg *.jpeg *.bmp *.webp"),
                 ("صور", "*.png *.jpg *.jpeg *.bmp *.webp"),
                 ("فيديو", exts), ("كل الملفات", "*.*")]
        path = filedialog.askopenfilename(parent=self, title="اختر صورة أو ملف فيديو", filetypes=types)
        if not path:
            return
        try:
            frame, desc = self.tab._grab_preview_frame(self.cv2, self._time_value(), path=path)
        except Exception as e:  # noqa
            self.info_var.set(f"تعذر فتح الملف: {e}")
            return
        self.last_path = path
        self._set_frame(frame, desc)

    def _set_frame(self, frame, desc):
        self.frame_bgr = frame
        self.ih, self.iw = frame.shape[:2]
        rgb = self.cv2.cvtColor(frame, self.cv2.COLOR_BGR2RGB)
        self.pil = self.Image.fromarray(rgb)
        self.desc = desc
        self._render()

    # ---- الإحداثيات والعرض
    def _n2c(self, nx, ny):
        ox, oy, sc = self.view
        return ox + nx * self.iw * sc, oy + ny * self.ih * sc

    def _c2n(self, cx, cy):
        ox, oy, sc = self.view
        nx = (cx - ox) / max(1e-9, self.iw * sc)
        ny = (cy - oy) / max(1e-9, self.ih * sc)
        return min(1.0, max(0.0, nx)), min(1.0, max(0.0, ny))

    def _in_image(self, cx, cy):
        if not self.view or not self.iw:
            return False
        ox, oy, sc = self.view
        return ox <= cx <= ox + self.iw * sc and oy <= cy <= oy + self.ih * sc

    def _handles(self, r):
        x1, y1 = self._n2c(r[0], r[1])
        x2, y2 = self._n2c(r[2], r[3])
        mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        return [("nw", x1, y1), ("n", mx, y1), ("ne", x2, y1), ("e", x2, my),
                ("se", x2, y2), ("s", mx, y2), ("sw", x1, y2), ("w", x1, my)]

    def _on_canvas_configure(self, event):
        if self._resize_job is not None:
            try:
                self.after_cancel(self._resize_job)
            except Exception:  # noqa
                pass
        self._resize_job = self.after(30, self._render)

    def _render(self):
        self._resize_job = None
        if self.pil is None:
            return
        cw = max(20, self.canvas.winfo_width())
        ch = max(20, self.canvas.winfo_height())
        sc = min(cw / float(self.iw), ch / float(self.ih))
        dw = max(1, int(round(self.iw * sc)))
        dh = max(1, int(round(self.ih * sc)))
        ox = (cw - dw) // 2
        oy = (ch - dh) // 2
        self.view = (ox, oy, sc)
        resample = getattr(self.Image, "Resampling", self.Image).BILINEAR
        self.photo = self.ImageTk.PhotoImage(self.pil.resize((dw, dh), resample))
        self.canvas.delete("all")
        self.canvas.create_image(ox, oy, anchor="nw", image=self.photo, tags="img")
        self._draw_overlays()
        self._update_info()

    def _draw_overlays(self):
        self.canvas.delete("ov")
        if not self.view:
            return
        for idx, r in enumerate(self.regions):
            x1, y1 = self._n2c(r[0], r[1])
            x2, y2 = self._n2c(r[2], r[3])
            selected = idx == self.sel
            is_blur = self.kinds[idx] == "blur"
            col = self.CLR_BLUR if is_blur else self.CLR_RECT
            outline = self.CLR_SEL if selected else col
            self.canvas.create_rectangle(x1, y1, x2, y2, outline=outline, width=3 if selected else 2,
                                         fill=col, stipple="gray25", tags="ov")
            self.canvas.create_text(x1 + 4, y1 + 3, anchor="nw",
                                    text=(f"T{idx + 1}" if is_blur else str(idx + 1)),
                                    fill="#ffffff", font=("Segoe UI", 10, "bold"), tags="ov")
            if selected:
                for _, hx, hy in self._handles(r):
                    self.canvas.create_rectangle(hx - 4, hy - 4, hx + 4, hy + 4,
                                                 fill=self.CLR_SEL, outline="#000000", tags="ov")
        d = self.drag
        if d and d.get("mode") == "new" and d.get("rect"):
            r = d["rect"]
            x1, y1 = self._n2c(r[0], r[1])
            x2, y2 = self._n2c(r[2], r[3])
            col = self.CLR_BLUR if self.kind_var.get() == self.KIND_BLUR else self.CLR_NEW
            self.canvas.create_rectangle(x1, y1, x2, y2, outline=col, width=2, tags="ov")

    def _update_info(self):
        if self.pil is None:
            return
        n_blur = sum(1 for k in self.kinds if k == "blur")
        txt = (f"{self.desc}  |  {self.iw}x{self.ih}  |  المناطق: {len(self.regions)} "
               f"(تجاهل {len(self.regions) - n_blur} | تمويه دائم {n_blur})")
        if self.sel is not None and 0 <= self.sel < len(self.regions):
            r = self.regions[self.sel]
            kind = "تمويه دائم (أخضر)" if self.kinds[self.sel] == "blur" else "تجاهل OCR (أحمر)"
            txt += (f"  |  المحدد (#{self.sel + 1}, {kind}): "
                    f"{int((r[2] - r[0]) * self.iw)}x{int((r[3] - r[1]) * self.ih)} px")
        self.info_var.set(txt)

    def _toggle_kind(self):
        """تبديل نوع المربع المحدد بين تجاهل OCR وتمويه دائم."""
        if self.sel is not None and 0 <= self.sel < len(self.regions):
            self.kinds[self.sel] = "ignore" if self.kinds[self.sel] == "blur" else "blur"
            self._draw_overlays()
            self._update_info()

    # ---- التعديل بالماوس
    def _on_press(self, event):
        self.canvas.focus_set()
        if self.pil is None or not self.view:
            return
        cx, cy = event.x, event.y
        # 1) مقابض المربع المحدد
        if self.sel is not None and 0 <= self.sel < len(self.regions):
            for hid, hx, hy in self._handles(self.regions[self.sel]):
                if abs(cx - hx) <= 7 and abs(cy - hy) <= 7:
                    self.drag = {"mode": "resize", "handle": hid, "idx": self.sel,
                                 "orig": tuple(self.regions[self.sel]), "start": (cx, cy)}
                    return
        # 2) النقر داخل مربع موجود => تحديد وتحريك
        if self._in_image(cx, cy):
            nx, ny = self._c2n(cx, cy)
            for idx in range(len(self.regions) - 1, -1, -1):
                r = self.regions[idx]
                if r[0] <= nx <= r[2] and r[1] <= ny <= r[3]:
                    self.sel = idx
                    self.drag = {"mode": "move", "idx": idx, "orig": tuple(r), "start": (cx, cy)}
                    self._draw_overlays()
                    self._update_info()
                    return
            # 3) بدء رسم مربع جديد
            self.sel = None
            self.drag = {"mode": "new", "origin": (nx, ny), "rect": (nx, ny, nx, ny)}
            self._draw_overlays()
            self._update_info()
        else:
            self.sel = None
            self._draw_overlays()
            self._update_info()

    def _on_motion(self, event):
        d = self.drag
        if not d or not self.view:
            return
        cx, cy = event.x, event.y
        if d["mode"] == "new":
            nx, ny = self._c2n(cx, cy)
            x0, y0 = d["origin"]
            d["rect"] = (min(x0, nx), min(y0, ny), max(x0, nx), max(y0, ny))
        elif d["mode"] == "move":
            ox, oy, sc = self.view
            dx = (cx - d["start"][0]) / max(1e-9, self.iw * sc)
            dy = (cy - d["start"][1]) / max(1e-9, self.ih * sc)
            x1, y1, x2, y2 = d["orig"]
            w, h = x2 - x1, y2 - y1
            nx1 = min(1.0 - w, max(0.0, x1 + dx))
            ny1 = min(1.0 - h, max(0.0, y1 + dy))
            self.regions[d["idx"]] = (nx1, ny1, nx1 + w, ny1 + h)
        elif d["mode"] == "resize":
            nx, ny = self._c2n(cx, cy)
            x1, y1, x2, y2 = d["orig"]
            hid = d["handle"]
            minx = 6.0 / max(1.0, self.iw)
            miny = 6.0 / max(1.0, self.ih)
            if "w" in hid:
                x1 = min(nx, x2 - minx)
            if "e" in hid:
                x2 = max(nx, x1 + minx)
            if "n" in hid:
                y1 = min(ny, y2 - miny)
            if "s" in hid:
                y2 = max(ny, y1 + miny)
            x1 = min(1.0 - minx, max(0.0, x1))
            y1 = min(1.0 - miny, max(0.0, y1))
            x2 = max(minx, min(1.0, x2))
            y2 = max(miny, min(1.0, y2))
            self.regions[d["idx"]] = (x1, y1, x2, y2)
        self._draw_overlays()
        self._update_info()

    def _on_release(self, event):
        d = self.drag
        if not d:
            return
        self.drag = None
        if d["mode"] == "new":
            r = d.get("rect")
            if r and r[2] - r[0] > 0 and r[3] - r[1] > 0:
                ox, oy, sc = self.view
                pw = (r[2] - r[0]) * self.iw * sc
                ph = (r[3] - r[1]) * self.ih * sc
                if pw >= 5 and ph >= 5:
                    self.regions.append(tuple(r))
                    self.kinds.append("blur" if self.kind_var.get() == self.KIND_BLUR else "ignore")
                    self.sel = len(self.regions) - 1
        self._draw_overlays()
        self._update_info()

    def _on_delete_key(self, event=None):
        self._delete_selected()
        return "break" if event is not None else None

    def _on_escape(self, event=None):
        if self.drag:
            if self.drag.get("mode") == "move" or self.drag.get("mode") == "resize":
                self.regions[self.drag["idx"]] = self.drag["orig"]
            self.drag = None
            self._draw_overlays()
            self._update_info()
        else:
            self.sel = None
            self._draw_overlays()
            self._update_info()
        return "break"

    def _delete_selected(self):
        if self.sel is not None and 0 <= self.sel < len(self.regions):
            del self.regions[self.sel]
            del self.kinds[self.sel]
            self.sel = None
            self._draw_overlays()
            self._update_info()

    def _clear_all(self):
        self.regions = []
        self.kinds = []
        self.sel = None
        self.drag = None
        self._draw_overlays()
        self._update_info()

    # ---- الحفظ
    def _save(self):
        clean_ign, clean_blur = [], []
        for r, kind in zip(self.regions, self.kinds):
            x1, x2 = sorted((min(1.0, max(0.0, float(r[0]))), min(1.0, max(0.0, float(r[2])))))
            y1, y2 = sorted((min(1.0, max(0.0, float(r[1]))), min(1.0, max(0.0, float(r[3])))))
            if x2 - x1 > 0.001 and y2 - y1 > 0.001:
                rect = (round(x1, 4), round(y1, 4), round(x2, 4), round(y2, 4))
                (clean_blur if kind == "blur" else clean_ign).append(rect)
        self.tab.ignore_regions = clean_ign
        self.tab.blur_regions = clean_blur
        try:
            self.tab._update_ignore_btn()
            self.tab.q.put(("log", f"تم حفظ المناطق: {len(clean_ign)} تجاهل OCR، {len(clean_blur)} تمويه دائم"))
        except Exception:  # noqa
            pass
        self.destroy()


# ----------------------------------------------------------------------------
# تشويش قناة: OpenCV لقراءة الإطارات + EasyOCR لاكتشاف النصوص + تمويه الصناديق
# ----------------------------------------------------------------------------
class CensorTab(BaseTab):
    LABEL = "تشويش"
    ROW_TEXT = "قناة التشويش:"
    ADD_TEXT = "+ إضافة قناة"
    DEL_TEXT = "حذف القناة"
    DEFAULT_PORT = 1028
    DEFAULT_FPS = "25"
    DEFAULT_VB = 1500
    DEFAULT_RES = "1280x720"
    DEFAULT_ASPECT = True

    MODE_CAPTURE = "جهاز التقاط (HDMI-USB)"
    MODE_FILE = "ملف فيديو (للتجربة)"
    BACKENDS = ["تلقائي", "DirectShow", "Media Foundation", "V4L2"]
    TARGET_RANDOM = "كود عشوائي (a-z / A-Z)"
    TARGET_RANDOM_MIX = "كود عشوائي (حروف وأرقام ورموز)"
    TARGET_PATTERNS = "كلمات/أنماط محددة"

    def build_options(self, parent):
        # ---- بطاقة المصدر
        cap_card = Card(parent, "المصدر (كرت التقاط HDMI إلى USB أو ملف فيديو للتجربة)")
        cap_card.pack(fill="x", pady=(0, 6))
        box = cap_card.body
        self.src_mode = tk.StringVar(value=self.MODE_CAPTURE)
        self.dev_index = tk.StringVar(value="0")
        self.backend = tk.StringVar(value="تلقائي")
        self.cap_w = tk.StringVar(value="0")
        self.cap_h = tk.StringVar(value="0")
        self.cap_fps = tk.StringVar(value="0")
        self.adev = tk.StringVar()
        self.file_path = tk.StringVar()
        self.file_loop = tk.BooleanVar(value=True)
        self.file_realtime = tk.BooleanVar(value=True)
        self.cap_fourcc = tk.StringVar(value="تلقائي")
        self.audio_sync = tk.StringVar(value=AUDIO_SYNC_MODES[0])
        self.split_audio = tk.BooleanVar(value=False)
        self.delay_sec = tk.StringVar(value="4")
        self.av_trim_ms = tk.StringVar(value="0")

        r0 = PFrame(box, fg_color="transparent")
        r0.pack(fill="x", pady=2)
        lbl(r0, "المصدر:", MUTED, 12).pack(side="left", padx=(8, 4))
        cmb(r0, self.src_mode, [self.MODE_CAPTURE, self.MODE_FILE], width=25).pack(side="left")
        lbl(r0, "فهرس الجهاز:", MUTED, 12).pack(side="left", padx=(14, 4))
        ent(r0, self.dev_index, 4).pack(side="left")
        lbl(r0, "Backend:", MUTED, 12).pack(side="left", padx=(14, 4))
        cmb(r0, self.backend, self.BACKENDS, width=15).pack(side="left")
        btn(r0, "فحص أجهزة الالتقاط", self.list_devices, "neutral", width=140).pack(side="left", padx=10)

        r1 = PFrame(box, fg_color="transparent")
        r1.pack(fill="x", pady=2)
        lbl(r1, "ملف الفيديو (للتجربة):", MUTED, 12).pack(side="left", padx=(8, 4))
        ent(r1, self.file_path, 34).pack(side="left", fill="x", expand=True)
        btn(r1, "استعراض", self.browse_file, "primary", width=80).pack(side="left", padx=(6, 3))
        chk(r1, "تكرار", self.file_loop).pack(side="left", padx=6)
        chk(r1, "سرعة طبيعية (ألغِها لأقصى سرعة)", self.file_realtime).pack(side="left", padx=6)

        r2 = PFrame(box, fg_color="transparent")
        r2.pack(fill="x", pady=2)
        lbl(r2, "دقة الالتقاط (0 = افتراضي الجهاز):  العرض", MUTED, 12).pack(side="left", padx=(8, 4))
        ent(r2, self.cap_w, 5).pack(side="left")
        lbl(r2, "الارتفاع", MUTED, 12).pack(side="left", padx=(10, 4))
        ent(r2, self.cap_h, 5).pack(side="left")
        lbl(r2, "FPS الالتقاط", MUTED, 12).pack(side="left", padx=(10, 4))
        ent(r2, self.cap_fps, 4).pack(side="left")
        lbl(r2, "جهاز الصوت للجهاز (اختياري):", MUTED, 12).pack(side="left", padx=(16, 4))
        ent(r2, self.adev, 22).pack(side="left")
        if IS_WIN:
            btn(r2, "عرض أجهزة الصوت", self.list_audio_devices, "neutral", width=125).pack(side="left", padx=8)

        r3 = PFrame(box, fg_color="transparent")
        r3.pack(fill="x", pady=2)
        lbl(r3, "صيغة الالتقاط:", MUTED, 12).pack(side="left", padx=(8, 4))
        cmb(r3, self.cap_fourcc, ["تلقائي", "MJPG", "YUY2"], width=9).pack(side="left")
        lbl(r3, "(MJPG يعطي فريمات أكثر وأخف على USB؛ نصيحة: حدّد دقة الالتقاط 1280x720 و FPS 25 لأخف حمل)",
            MUTED, 12).pack(side="left", padx=10)

        r4 = PFrame(box, fg_color="transparent")
        r4.pack(fill="x", pady=2)
        lbl(r4, "وضع مزامنة الصوت (جرّب الأوضاع لو تقطّع الصوت):", MUTED, 12).pack(side="left", padx=(8, 4))
        cmb(r4, self.audio_sync, AUDIO_SYNC_MODES, width=30, readonly=True).pack(side="left")
        chk(r4, "فصل الصوت في عملية مستقلة ثم دمجه (3 عمليات)", self.split_audio).pack(side="left", padx=14)

        r5 = PFrame(box, fg_color="transparent")
        r5.pack(fill="x", pady=2)
        lbl(r5, "تأخير البث (ثانية، 0 = بدون):", MUTED, 12).pack(side="left", padx=(8, 4))
        ent(r5, self.delay_sec, 5).pack(side="left")
        lbl(r5, "ضبط دقيق للصوت (ms، موجب = الصوت أبطأ):", MUTED, 12).pack(side="left", padx=(14, 4))
        ent(r5, self.av_trim_ms, 6).pack(side="left")
        lbl(r5, "(الصورة والصوت يتأخران معاً بنفس المدة؛ . "
                "يستهلك ذاكرة ≈ حجم الإطار × FPS × المدة)", MUTED, 12).pack(side="left", padx=10)

        # ---- بطاقة التشويش / OCR
        ocr_card = Card(parent, "التشويش: OpenCV + EasyOCR")
        ocr_card.pack(fill="x")
        box = ocr_card.body
        self.target_mode = tk.StringVar(value=self.TARGET_RANDOM)
        self.patterns = tk.StringVar()
        self.regex = tk.BooleanVar(value=True)
        self.code_min = tk.StringVar(value="6")
        self.code_max = tk.StringVar(value="16")
        # قبول الكود بحروف مختلطة مثل aasdasQEQ (بديله كان يرفض كل ما ليس كله كبيراً أو كله صغيراً)
        self.allow_mixed = tk.BooleanVar(value=True)
        self.code_pad = tk.StringVar(value="20")
        self.exclude = tk.StringVar()
        self.margin = tk.StringVar(value="2")
        self.edge_soft = tk.StringVar(value="10")
        self.glow_cut = tk.StringVar(value="60")
        self.max_box_w = tk.StringVar(value="700")
        self.max_box_h = tk.StringVar(value="180")
        self.max_blur_boxes = tk.StringVar(value="2")
        self.kernel = tk.StringVar(value="51")
        self.blur_type = tk.StringVar(value="GaussianBlur")
        self.passes = tk.StringVar(value="2")
        self.blur_strength = tk.StringVar(value="100")
        # نسب تصغير/تكبير صندوق التمويه حول مركزه: العرض والارتفاع كلٌّ على حدة (100 = دون تغيير)
        self.blur_box_scale_w = tk.StringVar(value="100")
        self.blur_box_scale_h = tk.StringVar(value="70")
        # شرط ثبات موضع النص على الشاشة: يمنع تمويه الكلمات المتحركة داخل المشهد
        self.static_only = tk.BooleanVar(value=True)
        self.static_px = tk.StringVar(value="16")
        self.static_need = tk.StringVar(value="2")
        self.max_tilt = tk.StringVar(value="8")
        self.langs = tk.StringVar(value="en")
        self.ocr_every = tk.StringVar(value="4")
        # مفتاح تشغيل/إيقاف OCR مباشرة أثناء البث (يُقرأ من خيط المعالجة عبر Event)
        self.ocr_enabled = tk.BooleanVar(value=True)
        self._ocr_flag = threading.Event()
        self._ocr_flag.set()
        self.ocr_enabled.trace_add("write", self._on_ocr_toggle)
        self.min_conf = tk.StringVar(value="0.3")
        self.ocr_max_w = tk.StringVar(value="640")
        self.gpu = tk.BooleanVar(value=True)
        self.cpu_threads = tk.StringVar(value="6")
        self.save_verify = tk.BooleanVar(value=False)
        self.hold_sec = tk.StringVar(value="2")
        self.priority_zone = tk.BooleanVar(value=True)
        self.prio_abs = tk.BooleanVar(value=False)
        self.prio_abs_sec = tk.StringVar(value="2")
        # مناطق تُستثنى من OCR: قائمة (x1, y1, x2, y2) بإحداثيات نسبية 0..1 من أبعاد الإطار
        self.ignore_regions = []
        # مناطق تمويه ثابتة (مربعات مختارة يدوياً): تُموَّه كل إطار بدون OCR
        self.blur_regions = []

        o0 = PFrame(box, fg_color="transparent")
        o0.pack(fill="x", pady=2)
        lbl(o0, "الهدف:", MUTED, 12).pack(side="left", padx=(8, 4))
        cmb(o0, self.target_mode, [self.TARGET_RANDOM, self.TARGET_RANDOM_MIX, self.TARGET_PATTERNS], width=30).pack(side="left")
        lbl(o0, "كلمات/أنماط (لوضع الأنماط، فارغ = كل النصوص):", MUTED, 12).pack(side="left", padx=(10, 4))
        ent(o0, self.patterns, 22).pack(side="left")
        chk(o0, "Regex", self.regex).pack(side="left", padx=6)
        lbl(o0, "طول الكود من:", MUTED, 12).pack(side="left", padx=(8, 4))
        ent(o0, self.code_min, 3).pack(side="left")
        lbl(o0, "إلى:", MUTED, 12).pack(side="left", padx=(4, 4))
        ent(o0, self.code_max, 3).pack(side="left")
        chk(o0, "قبول حروف مختلطة (Aa)", self.allow_mixed).pack(side="left", padx=(10, 4))

        o1 = PFrame(box, fg_color="transparent")
        o1.pack(fill="x", pady=2)
        lbl(o1, "هامش الحروف (px):", MUTED, 12).pack(side="left", padx=(8, 4))
        ent(o1, self.margin, 4).pack(side="left")
        lbl(o1, "نوع التمويه:", MUTED, 12).pack(side="left", padx=(10, 4))
        cmb(o1, self.blur_type, ["GaussianBlur", "medianBlur"], width=13).pack(side="left")
        lbl(o1, "Kernel:", MUTED, 12).pack(side="left", padx=(10, 4))
        ent(o1, self.kernel, 4).pack(side="left")
        lbl(o1, "مرات:", MUTED, 12).pack(side="left", padx=(8, 4))
        ent(o1, self.passes, 3).pack(side="left")
        lbl(o1, "شدة التمويه %:", MUTED, 12).pack(side="left", padx=(10, 4))
        ent(o1, self.blur_strength, 4).pack(side="left")
        lbl(o1, "حجم مربع البلور — العرض %:", MUTED, 12).pack(side="left", padx=(10, 4))
        ent(o1, self.blur_box_scale_w, 4).pack(side="left")
        lbl(o1, "الارتفاع %:", MUTED, 12).pack(side="left", padx=(6, 4))
        ent(o1, self.blur_box_scale_h, 4).pack(side="left")
        lbl(o1, "نعومة الحواف (px):", MUTED, 12).pack(side="left", padx=(10, 4))
        ent(o1, self.edge_soft, 3).pack(side="left")
        lbl(o1, "تخفيف توهّج التمويه %:", MUTED, 12).pack(side="left", padx=(10, 4))
        ent(o1, self.glow_cut, 4).pack(side="left")

        o2 = PFrame(box, fg_color="transparent")
        o2.pack(fill="x", pady=2)
        self.ocr_btn = btn(o2, "إيقاف التشويش (OCR)", self._toggle_censor, "danger", width=185)
        self.ocr_btn.pack(side="left", padx=(8, 10))
        self._update_censor_btn()
        lbl(o2, "لغات OCR:", MUTED, 12).pack(side="left", padx=(8, 4))
        ent(o2, self.langs, 8).pack(side="left")
        lbl(o2, "تشغيل OCR كل (إطارات):", MUTED, 12).pack(side="left", padx=(12, 4))
        ent(o2, self.ocr_every, 4).pack(side="left")
        lbl(o2, "حد الثقة:", MUTED, 12).pack(side="left", padx=(12, 4))
        ent(o2, self.min_conf, 4).pack(side="left")
        lbl(o2, "أقصى عرض للـ OCR (0 = كامل):", MUTED, 12).pack(side="left", padx=(12, 4))
        ent(o2, self.ocr_max_w, 5).pack(side="left")
        chk(o2, "استخدام GPU", self.gpu).pack(side="left", padx=(12, 6))
        lbl(o2, "أنوية المعالج لـ OCR:", MUTED, 12).pack(side="left", padx=(8, 4))
        ent(o2, self.cpu_threads, 3).pack(side="left")
        lbl(o2, "(0 = تلقائي)", MUTED, 11).pack(side="left", padx=(4, 4))
        chk(o2, "حفظ صور تحقق (قبل/بعد)", self.save_verify).pack(side="left", padx=6)

        o3 = PFrame(box, fg_color="transparent")
        o3.pack(fill="x", pady=2)
        lbl(o3, "هامش إضافي أفقياً للكود (px):", MUTED, 12).pack(side="left", padx=(8, 4))
        ent(o3, self.code_pad, 4).pack(side="left")
        lbl(o3, "أقصى عرض للنص المموَّه (px):", MUTED, 12).pack(side="left", padx=(14, 4))
        ent(o3, self.max_box_w, 5).pack(side="left")
        lbl(o3, "أقصى ارتفاع (px):", MUTED, 12).pack(side="left", padx=(10, 4))
        ent(o3, self.max_box_h, 5).pack(side="left")
        lbl(o3, "(0 = بلا حد)", MUTED, 12).pack(side="left", padx=(6, 4))
        lbl(o3, "أقصى عدد مربعات تمويه:", MUTED, 12).pack(side="left", padx=(14, 4))
        ent(o3, self.max_blur_boxes, 3).pack(side="left")
        lbl(o3, "كلمات مستبعدة من التشويش (اختياري، مفصولة بفاصلة):", MUTED, 12).pack(side="left", padx=(14, 4))
        ent(o3, self.exclude, 40).pack(side="left")

        o5 = PFrame(box, fg_color="transparent")
        o5.pack(fill="x", pady=2)
        lbl(o5, "مدة بقاء التمويه بعد آخر اكتشاف (ثانية):", MUTED, 12).pack(side="left", padx=(8, 4))
        ent(o5, self.hold_sec, 5).pack(side="left")
        lbl(o5, "(كلما وجد OCR الهدف في نفس المكان يُعاد عدّ المدة من جديد؛ 0 = بدون احتفاظ)",
            MUTED, 12).pack(side="left", padx=10)
        chk(o5, "أولوية منطقة الهدف ", self.priority_zone).pack(side="left", padx=(6, 6))
        chk(o5, "أولوية مطلقة", self.prio_abs).pack(side="left", padx=(6, 4))
        ent(o5, self.prio_abs_sec, 4).pack(side="left")
        lbl(o5, "ثواني", MUTED, 12).pack(side="left", padx=(2, 6))

        o6 = PFrame(box, fg_color="transparent")
        o6.pack(fill="x", pady=2)
        chk(o6, "اشترط ثبات الموضع على الشاشة (نص متراكب):", self.static_only).pack(side="left", padx=(8, 4))
        lbl(o6, "أقصى تحرك (px):", MUTED, 12).pack(side="left", padx=(8, 4))
        ent(o6, self.static_px, 4).pack(side="left")
        lbl(o6, "تأكيدات قبل التمويه:", MUTED, 12).pack(side="left", padx=(8, 4))
        ent(o6, self.static_need, 3).pack(side="left")
        lbl(o6, "أقصى ميل (درجة، 0 = بدون):", MUTED, 12).pack(side="left", padx=(8, 4))
        ent(o6, self.max_tilt, 4).pack(side="left")
        o6b = PFrame(box, fg_color="transparent")
        o6b.pack(fill="x", pady=(0, 2))
        #"لا يُموَّه إلا نص يبقى في نفس مكانه على الشاشة (كلمة متراكبة لا تتحرك مع الكاميرا)؛ "
        # "الكلمات المتحركة داخل المشهد تُتجاهل. «تأكيدات» = عدد قراءات OCR المتتالية في نفس الموضع (1 = فوري).",
        lbl(o6b, "لا يُموَّه إلا نص يبقى في نفس مكانه على الشاشة؛ "
                 "  في نفس الموضع (1 = فوري).",
            MUTED, 12).pack(side="left", padx=8)

        o4 = PFrame(box, fg_color="transparent")
        o4.pack(fill="x", pady=2)
        self.ignore_btn = btn(o4, "مناطق تجاهل/تمويه (0 تجاهل، 0 تمويه)...", self.edit_ignore_regions,
                              "neutral", width=250)
        self.ignore_btn.pack(side="left", padx=(8, 8))
        lbl(o4, "ارسم مربعات على إطار الفيديو: الأحمر يُستبعد من فحص OCR، والأخضر يُموَّه دائماً في كل الإطارات بدون OCR",
            MUTED, 12).pack(side="left")

    # ---- حفظ/استرجاع مناطق التجاهل والتمويه
    def extra_settings(self):
        def rects(rs):
            out = []
            for r in (rs or []):
                try:
                    out.append([round(float(r[0]), 4), round(float(r[1]), 4),
                                round(float(r[2]), 4), round(float(r[3]), 4)])
                except Exception:  # noqa
                    continue
            return out
        d = super().extra_settings()
        d.update({"ignore_regions": rects(self.ignore_regions),
                  "blur_regions": rects(getattr(self, "blur_regions", []))})
        return d

    def apply_extra_settings(self, data):
        data = data or {}
        super().apply_extra_settings(data)

        def clean(key):
            out = []
            raw = data.get(key) or []
            if not isinstance(raw, list):
                return out
            for r in raw:
                try:
                    if len(r) != 4:
                        continue
                    x1, x2 = sorted((max(0.0, min(1.0, float(r[0]))), max(0.0, min(1.0, float(r[2])))))
                    y1, y2 = sorted((max(0.0, min(1.0, float(r[1]))), max(0.0, min(1.0, float(r[3])))))
                except (TypeError, ValueError):
                    continue
                if x2 - x1 > 0.0005 and y2 - y1 > 0.0005:
                    out.append((round(x1, 4), round(y1, 4), round(x2, 4), round(y2, 4)))
            return out

        self.ignore_regions = clean("ignore_regions")
        self.blur_regions = clean("blur_regions")
        self._update_ignore_btn()

    # ---- أدوات مساعدة
    def _update_ignore_btn(self):
        try:
            ni = len(self.ignore_regions)
            nb = len(getattr(self, "blur_regions", []) or [])
            self.ignore_btn.configure(text=f"مناطق تجاهل/تمويه ({ni} تجاهل، {nb} تمويه)...")
        except Exception:  # noqa
            pass

    def edit_ignore_regions(self):
        """يفتح نافذة لاختيار إطار من المصدر ورسم/تعديل مناطق تُستثنى من OCR."""
        try:
            import cv2  # noqa
        except ImportError:
            show_msg(self, "مناطق تجاهل OCR", "مكتبة OpenCV غير مثبتة. ثبّتها بالأمر: pip install opencv-python")
            return
        try:
            from PIL import Image, ImageTk  # noqa
        except ImportError:
            show_msg(self, "مناطق تجاهل OCR", "مكتبة Pillow غير مثبتة. ثبّتها بالأمر: pip install Pillow")
            return
        IgnoreRegionsDialog(self, cv2, Image, ImageTk)

    def _grab_preview_frame(self, cv2, time_sec=0.0, path=None):
        """يرجع (frame, وصف) من صورة/فيديو (المسار المحدد أو المصدر الحالي) عند الزمن المطلوب."""
        import numpy as np

        def read_image(p):
            try:
                data = np.fromfile(p, dtype=np.uint8)
                img = cv2.imdecode(data, cv2.IMREAD_COLOR)
                return img if img is not None and img.size else None
            except Exception:  # noqa
                return None

        if path is None and self.src_mode.get() == self.MODE_FILE:
            path = self.file_path.get().strip()
        if path is not None:
            if not path:
                raise ValueError("اختر ملف فيديو أو صورة أولاً")
            if not os.path.isfile(path):
                raise ValueError("الملف غير موجود")
            img = read_image(path)
            if img is not None:
                return img, f"صورة: {os.path.basename(path)}"
            cap = cv2.VideoCapture(path)
            if not cap.isOpened():
                raise ValueError("تعذر فتح الملف")
            try:
                if time_sec > 0:
                    cap.set(cv2.CAP_PROP_POS_MSEC, float(time_sec) * 1000.0)
                ok, frame = cap.read()
                if (not ok or frame is None) and time_sec > 0:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    ok, frame = cap.read()
                if not ok or frame is None:
                    raise ValueError("تعذر قراءة إطار من الفيديو")
                return frame, f"فيديو: {os.path.basename(path)} @ {time_sec:g}s"
            finally:
                cap.release()
        if self.running:
            raise ValueError("أوقف البث أولاً لالتقاط إطار من جهاز الالتقاط")
        try:
            dev = int(str(self.dev_index.get()).strip())
        except ValueError:
            dev = 0
        try:
            cw = int(str(self.cap_w.get()).strip() or "0")
            ch = int(str(self.cap_h.get()).strip() or "0")
            cf = float(str(self.cap_fps.get()).strip() or "0")
        except ValueError:
            cw, ch, cf = 0, 0, 0.0
        be = self._backend_id(cv2, self.backend.get())
        cap = cv2.VideoCapture(dev, be) if be is not None else cv2.VideoCapture(dev)
        if not cap.isOpened():
            try:
                cap.release()
            except Exception:  # noqa
                pass
            raise ValueError("تعذر فتح جهاز الالتقاط")
        try:
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:  # noqa
                pass
            if cw > 0:
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, cw)
            if ch > 0:
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, ch)
            if cf > 0:
                cap.set(cv2.CAP_PROP_FPS, cf)
            frame = None
            for _ in range(15):
                ok, frame = cap.read()
                if ok and frame is not None:
                    break
            if frame is None:
                raise ValueError("تعذر قراءة إطار من جهاز الالتقاط")
            return frame, f"جهاز الالتقاط #{dev}"
        finally:
            cap.release()
    def browse_file(self):
        types = [("ملفات الفيديو", " ".join("*" + e for e in VIDEO_EXTS)), ("كل الملفات", "*.*")]
        p = filedialog.askopenfilename(title="اختر ملف فيديو للتجربة", filetypes=types)
        if p:
            self.file_path.set(p)
            self.src_mode.set(self.MODE_FILE)

    def _backend_id(self, cv2, name):
        table = {
            "DirectShow": getattr(cv2, "CAP_DSHOW", None),
            "Media Foundation": getattr(cv2, "CAP_MSMF", None),
            "V4L2": getattr(cv2, "CAP_V4L2", None),
        }
        return table.get(name)

    def list_devices(self):
        """فحص فهارس أجهزة الالتقاط المتاحة (0..7) وطباعة دقتها في السجل."""
        be_name = self.backend.get()

        def job():
            try:
                import cv2
            except ImportError:
                self.q.put(("log", "OpenCV غير مثبت. ثبّته بالأمر: pip install opencv-python easyocr"))
                return
            self.q.put(("log", "جاري فحص أجهزة الالتقاط (الفهارس 0 - 7)..."))
            found = False
            be = self._backend_id(cv2, be_name)
            for i in range(8):
                if self.stop_event.is_set():
                    break
                try:
                    cap = cv2.VideoCapture(i, be) if be is not None else cv2.VideoCapture(i)
                    if cap.isOpened():
                        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
                        self.q.put(("log", f"جهاز #{i}: متاح ({w}x{h} @ {fps:.2f} fps)"))
                        found = True
                    cap.release()
                except Exception as e:  # noqa
                    self.q.put(("log", f"جهاز #{i}: خطأ ({e})"))
            if not found:
                self.q.put(("log", "لم يتم العثور على أجهزة التقاط. تأكد من توصيل وصلة HDMI-USB."))
        threading.Thread(target=job, daemon=True).start()

    def list_audio_devices(self):
        ff = self.app.ffmpeg.get().strip() or "ffmpeg"
        self.q.put(("log", "جاري جلب أجهزة الصوت..."))

        def job():
            try:
                r = subprocess.run([ff, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   timeout=20, creationflags=NO_WINDOW)
                raw = r.stdout or b""
                try:
                    txt = raw.decode("utf-8")
                except UnicodeDecodeError:
                    txt = raw.decode("mbcs", errors="replace") if IS_WIN else raw.decode("utf-8", errors="replace")
                names, mode = [], None
                for line in txt.splitlines():
                    low = line.lower()
                    if "directshow audio devices" in low:
                        mode = "a"
                    elif "directshow video devices" in low:
                        mode = "v"
                    m = re.search(r'"([^"]+)"', line)
                    if not m or "alternative name" in low:
                        continue
                    if "(audio)" in low or mode == "a":
                        if m.group(1) not in names:
                            names.append(m.group(1))
                if names:
                    self.q.put(("log", "أجهزة الصوت المتاحة:"))
                    for n in names:
                        self.q.put(("log", f'   {n}'))
                    # اختيار جهاز الكبتشر تلقائياً: الأفضلية لاسم يحوي capture/usb/video/digital audio interface
                    pick = None
                    for key in ("capture", "usb", "video", "digital audio interface", "hdmi"):
                        pick = next((n for n in names if key in n.lower()), None)
                        if pick:
                            break
                    if pick:
                        self.after(0, lambda v=pick: self.adev.set(v))
                        self.q.put(("log", f"تم اختيار جهاز الصوت تلقائياً: {pick}"))
                    else:
                        self.q.put(("log", "لم أعرف أيها جهاز الكبتشر؛ انسخ الاسم المناسب يدوياً."))
                else:
                    self.q.put(("log", "لم أجد أجهزة صوت. الخرج الكامل من ffmpeg:"))
                    for line in txt.splitlines():
                        self.q.put(("log", line))
            except FileNotFoundError:
                self.q.put(("log", f"تعذر العثور على ffmpeg ({ff}). اضبط مساره في الإعدادات العامة."))
            except Exception as e:  # noqa
                self.q.put(("log", f"تعذر عرض أجهزة الصوت: {e}"))
        threading.Thread(target=job, daemon=True).start()

    def collect(self):
        cfg = super().collect()
        missing = []
        if not has_module("cv2"):
            missing.append("opencv-python")
        if not has_module("easyocr"):
            missing.append("easyocr")
        if missing:
            raise ValueError("صفحة التشويش تحتاج مكتبات إضافية. ثبّتها بالأمر:\n"
                             f"pip install {' '.join(missing)}")

        def inum(var, name, minv=0, maxv=None):
            try:
                x = int(str(var.get()).strip())
            except ValueError:
                raise ValueError(f"قيمة غير صحيحة في الحقل: {name}")
            if x < minv or (maxv is not None and x > maxv):
                raise ValueError(f"قيمة غير صحيحة في الحقل: {name}")
            return x

        cfg.mode = self.src_mode.get()
        cfg.file = self.file_path.get().strip()
        if cfg.mode == self.MODE_FILE:
            if not cfg.file:
                raise ValueError("اختر ملف فيديو للتجربة أو غيّر المصدر إلى جهاز الالتقاط")
            if not os.path.isfile(cfg.file):
                raise ValueError("ملف الفيديو غير موجود")
        cfg.file_loop = self.file_loop.get()
        cfg.file_realtime = self.file_realtime.get()

        cfg.device = inum(self.dev_index, "فهرس الجهاز", 0)
        cfg.backend = self.backend.get()
        cfg.cap_w = inum(self.cap_w, "عرض الالتقاط", 0)
        cfg.cap_h = inum(self.cap_h, "ارتفاع الالتقاط", 0)
        try:
            cfg.cap_fps = float(str(self.cap_fps.get()).strip() or "0")
        except ValueError:
            raise ValueError("قيمة غير صحيحة في الحقل: FPS الالتقاط")
        if cfg.cap_fps < 0:
            raise ValueError("قيمة غير صحيحة في الحقل: FPS الالتقاط")
        cfg.adev = self.adev.get().strip()
        cfg.fourcc = self.cap_fourcc.get().strip()
        cfg.audio_sync = self.audio_sync.get()
        cfg.split_audio = bool(self.split_audio.get())
        try:
            cfg.delay_sec = float(str(self.delay_sec.get()).strip().replace("،", ".").replace(",", ".") or "0")
        except ValueError:
            raise ValueError("قيمة غير صحيحة في الحقل: تأخير البث")
        if not (0.0 <= cfg.delay_sec <= 30.0):
            raise ValueError("تأخير البث يجب أن يكون بين 0 و 30 ثانية")
        try:
            cfg.av_trim_ms = float(str(self.av_trim_ms.get()).strip().replace("،", ".").replace(",", ".") or "0")
        except ValueError:
            raise ValueError("قيمة غير صحيحة في الحقل: ضبط الصوت (ms)")
        if not (-2000.0 <= cfg.av_trim_ms <= 2000.0):
            raise ValueError("ضبط الصوت يجب أن يكون بين -2000 و 2000 ms")

        self._collect_ocr(cfg)
        return cfg

    def _collect_ocr(self, cfg):
        """قراءة إعدادات التشويش/OCR والتحقق منها."""
        def inum(var, name, minv=0, maxv=None):
            try:
                x = int(str(var.get()).strip())
            except ValueError:
                raise ValueError(f"قيمة غير صحيحة في الحقل: {name}")
            if x < minv or (maxv is not None and x > maxv):
                raise ValueError(f"قيمة غير صحيحة في الحقل: {name}")
            return x

        cfg.target_mode = self.target_mode.get()
        cfg.code_min = inum(self.code_min, "طول الكود الأدنى", 1, 64)
        cfg.code_max = inum(self.code_max, "طول الكود الأقصى", 1, 64)
        if cfg.code_min > cfg.code_max:
            raise ValueError("طول الكود الأدنى يجب أن يكون أصغر من أو يساوي الأقصى")
        cfg.allow_mixed = bool(self.allow_mixed.get())
        cfg.code_pad = inum(self.code_pad, "الهامش الإضافي للكود", 0, 500)
        cfg.exclude = [w.strip().lower() for w in re.split(r"[,،;\n]+", self.exclude.get()) if w.strip()]
        pats_txt = self.patterns.get().strip()
        cfg.use_regex = self.regex.get()
        if cfg.target_mode == self.TARGET_PATTERNS and pats_txt:
            if cfg.use_regex:
                try:
                    cfg.patterns = [re.compile(pats_txt, re.I)]
                except re.error as e:
                    raise ValueError(f"نمط Regex غير صحيح: {e}")
            else:
                words = [w.strip() for w in re.split(r"[,،;\n]+", pats_txt) if w.strip()]
                cfg.patterns = [re.compile(re.escape(w), re.I) for w in words]
        else:
            cfg.patterns = []  # فارغ في وضع الأنماط = تشويش كل النصوص المكتشفة

        cfg.margin = inum(self.margin, "هامش الحروف", 0, 500)
        cfg.kernel = inum(self.kernel, "حجم الـ Kernel", 3, 255)
        if cfg.kernel % 2 == 0:
            raise ValueError("حجم الـ Kernel يجب أن يكون رقماً فردياً (مثل 51)")
        cfg.blur_type = self.blur_type.get()
        cfg.passes = inum(self.passes, "عدد مرات التمويه", 1, 10)
        cfg.blur_strength = inum(self.blur_strength, "شدة التمويه", 1, 100)
        cfg.blur_box_scale_w = inum(self.blur_box_scale_w, "عرض مربع البلور", 10, 200)
        cfg.blur_box_scale_h = inum(self.blur_box_scale_h, "ارتفاع مربع البلور", 10, 200)
        cfg.edge_soft = inum(self.edge_soft, "نعومة الحواف", 0, 40)
        cfg.glow_cut = inum(self.glow_cut, "تخفيف توهّج التمويه", 0, 100)
        cfg.max_box_w = inum(self.max_box_w, "أقصى عرض للنص المموَّه", 0, 20000)
        cfg.max_box_h = inum(self.max_box_h, "أقصى ارتفاع للنص المموَّه", 0, 20000)
        cfg.max_boxes = inum(self.max_blur_boxes, "أقصى عدد مربعات تمويه", 0, 50)
        cfg.static_only = bool(self.static_only.get())
        cfg.static_px = inum(self.static_px, "أقصى تحرك للنص", 0, 1000)
        cfg.static_need = inum(self.static_need, "تأكيدات ثبات النص", 1, 20)
        cfg.max_tilt = inum(self.max_tilt, "أقصى ميل للنص", 0, 45)

        langs = [x.strip().lower() for x in re.split(r"[,،\s]+", self.langs.get()) if x.strip()]
        if not langs:
            raise ValueError("أدخل لغة واحدة على الأقل لـ OCR (مثل ar,en)")
        cfg.langs = langs
        cfg.ocr_every = inum(self.ocr_every, "فاصل OCR", 1, 1000)
        try:
            cfg.min_conf = float(str(self.min_conf.get()).strip())
        except ValueError:
            raise ValueError("قيمة غير صحيحة في الحقل: حد الثقة")
        if not (0.0 <= cfg.min_conf <= 1.0):
            raise ValueError("حد الثقة يجب أن يكون بين 0 و 1")
        cfg.ocr_max_w = inum(self.ocr_max_w, "أقصى عرض للـ OCR", 0)
        cfg.ocr_flag = self._ocr_flag
        try:
            cfg.ocr_shared = bool(self.app.ocr_sync.get())
        except Exception:  # noqa
            cfg.ocr_shared = False
        cfg.gpu = self.gpu.get()
        cfg.priority_zone = bool(self.priority_zone.get())
        cfg.prio_abs = bool(self.prio_abs.get())
        try:
            cfg.prio_abs_sec = float(str(self.prio_abs_sec.get()).strip().replace("،", ".").replace(",", ".") or "0")
        except ValueError:
            raise ValueError("قيمة غير صحيحة في الحقل: ثواني الأولوية المطلقة")
        if not (0.0 <= cfg.prio_abs_sec <= 60.0):
            raise ValueError("ثواني الأولوية المطلقة يجب أن تكون بين 0 و 60 ثانية")
        cfg.cpu_threads = inum(self.cpu_threads, "أنوية المعالج لـ OCR", 0, 512)
        cfg.save_verify = self.save_verify.get()
        cfg.ignore_regions = [tuple(r) for r in getattr(self, "ignore_regions", [])]
        cfg.blur_regions = [tuple(r) for r in getattr(self, "blur_regions", [])]
        try:
            cfg.hold_sec = float(str(self.hold_sec.get()).strip().replace("،", ".").replace(",", ".") or "0")
        except ValueError:
            raise ValueError("قيمة غير صحيحة في الحقل: مدة بقاء التمويه")
        if not (0.0 <= cfg.hold_sec <= 60.0):
            raise ValueError("مدة بقاء التمويه يجب أن تكون بين 0 و 60 ثانية")
        return cfg

    # ---- التشغيل والتمويه (خيط العامل)
    def _open_capture(self, cv2, cfg):
        if cfg.mode == self.MODE_FILE:
            cap = cv2.VideoCapture(cfg.file)
        else:
            be = self._backend_id(cv2, cfg.backend)
            cap = cv2.VideoCapture(cfg.device, be) if be is not None else cv2.VideoCapture(cfg.device)
        if not cap.isOpened():
            try:
                cap.release()
            except Exception:  # noqa
                pass
            return None
        if cfg.mode == self.MODE_CAPTURE:
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:  # noqa
                pass
            fc = getattr(cfg, "fourcc", "")
            if fc in ("MJPG", "YUY2"):
                try:
                    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*fc))
                except Exception:  # noqa
                    pass
            if cfg.cap_w > 0:
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, cfg.cap_w)
            if cfg.cap_h > 0:
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg.cap_h)
            if cfg.cap_fps > 0:
                cap.set(cv2.CAP_PROP_FPS, cfg.cap_fps)
        return cap

    def _source_fps(self, cap, cv2, cfg):
        if cfg.mode == self.MODE_CAPTURE and cfg.cap_fps > 0:
            return cfg.cap_fps
        try:
            f = float(cap.get(cv2.CAP_PROP_FPS))
        except Exception:  # noqa
            f = 0.0
        if not (1.0 <= f <= 240.0):
            f = cfg.cap_fps if (cfg.mode == self.MODE_CAPTURE and cfg.cap_fps > 0) else 25.0
        return f

    def _tune_cpu_threads(self, cfg=None):
        """عدد أنوية المعالج التي يستخدمها OCR (PyTorch). القيمة من الخانة (الافتراضي 6، و0 = تلقائي: نصف الأنوية).
        الزيادة تسرّع القراءة لكن بعائد متناقص، وتجاوز عدد الأنوية الفعلية لا يفيد؛ ويُفضَّل ترك أنوية حرة
        لفك الترميز وx264 حتى لا تتجمد حلقة الفيديو."""
        try:
            import torch
            total = os.cpu_count() or 4
            want = int(getattr(cfg, "cpu_threads", 6) or 0) if cfg is not None else 6
            n = max(1, min(total, want)) if want > 0 else max(2, total // 2)
            torch.set_num_threads(n)
            try:
                torch.set_num_interop_threads(1)
            except Exception:  # noqa: لا يمكن تغييرها بعد بدء عمليات متوازية
                pass
            self.q.put(("log", f"OCR على المعالج: {n} أنوية من {total} (الباقي لفك الترميز والترميز)"))
        except Exception:  # noqa
            pass

    def _toggle_censor(self):
        """زر تشغيل/إيقاف التشويش (OCR) — يعمل كخانة اختيار: يبدّل ocr_enabled ويرسل الإشارة لخيط المعالجة."""
        try:
            self.ocr_enabled.set(not bool(self.ocr_enabled.get()))
        except Exception:  # noqa
            pass

    def _update_censor_btn(self):
        b = getattr(self, "ocr_btn", None)
        if b is None:
            return
        try:
            if bool(self.ocr_enabled.get()):
                b.configure(text="إيقاف التشويش (OCR)", fg_color=RED, hover_color=RED_H)
            else:
                b.configure(text="تشغيل التشويش (OCR)", fg_color=GREEN, hover_color=GREEN_H)
        except Exception:  # noqa
            pass

    def _on_ocr_toggle(self, *_):
        try:
            on = bool(self.ocr_enabled.get())
        except Exception:  # noqa
            return
        if on:
            self._ocr_flag.set()
        else:
            self._ocr_flag.clear()
        self._update_censor_btn()
        try:
            self.q.put(("log", "التشويش/OCR: يعمل" if on else
                               "التشويش/OCR: متوقف (لا قراءة OCR ولا تمويه تلقائي؛ استهلاك موارد أقل، وتبقى مناطق التمويه الثابتة)"))
        except Exception:  # noqa
            pass

    @staticmethod
    def _trim_ocr_memory():
        """يساعد على تحرير ذاكرة نموذج OCR بعد إزالته من الذاكرة (بما فيها ذاكرة GPU المخزنة)."""
        try:
            import gc
            gc.collect()
        except Exception:  # noqa
            pass
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:  # noqa
            pass

    def _release_reader(self, cfg, token=None):
        """يحرّر نموذج OCR الخاص بالقناة (أو يلغي استخدامها للنموذج المشترك).
        النموذج المشترك لا يُحرَّر إلا عندما لا تبقى أي قناة أخرى تستخدمه."""
        shared = bool(getattr(cfg, "ocr_shared", False))
        base_key = (tuple(getattr(cfg, "langs", ()) or ()), bool(getattr(cfg, "gpu", False)))
        token = token if token is not None else getattr(cfg, "ocr_token", id(self))
        freed = False
        with _OCR_LOCK:
            if shared:
                users = _OCR_SHARED_USERS.get(base_key)
                if users is not None:
                    users.discard(token)
                    if not users:
                        _OCR_SHARED_USERS.pop(base_key, None)
                        if _OCR_READERS.pop(base_key, None) is not None:
                            freed = True
            else:
                cache = getattr(self, "_ocr_cache", None)
                if cache and cache.pop(base_key + (token,), None) is not None:
                    freed = True
        if freed:
            self._trim_ocr_memory()
        return freed

    def _make_reader(self, easyocr, cfg):
        """يعيد (reader, lock) مع تخزين النموذج مؤقتاً لإعادة استخدامه دون تحميل بطيء.
        عند إيقاف «تزامن OCR» (الافتراضي): لكل قناة نموذجها المستقل المخزَّن في القناة نفسها (يُحرَّر عند إيقاف OCR/القناة).
        وعند تفعيل التزامن: نموذج عالمي واحد مشترك لكل القنوات بنفس اللغات وGPU/CPU، يُحرَّر عند إيقاف OCR في آخر قناة تستخدمه."""
        shared = bool(getattr(cfg, "ocr_shared", False))
        base_key = (tuple(cfg.langs), bool(cfg.gpu))
        token = getattr(cfg, "ocr_token", None) or id(self)
        if shared:
            cache = _OCR_READERS
            key = base_key
        else:
            cache = getattr(self, "_ocr_cache", None)
            if cache is None:
                cache = {}
                self._ocr_cache = cache
            key = base_key + (token,)
        with _OCR_LOCK:
            if shared:
                _OCR_SHARED_USERS.setdefault(base_key, set()).add(token)
            cached = cache.get(key)
            if cached is not None:
                self.q.put(("log", "استخدام نموذج EasyOCR المحمّل مسبقاً (بدون إعادة تحميل"
                                   + (" - مشترك بين القنوات)" if shared else " - خاص بهذه القناة)")))
                if not cfg.gpu:
                    self._tune_cpu_threads(cfg)
                return cached
            use_gpu = bool(cfg.gpu)
            if use_gpu:
                try:
                    prepare_frozen_cuda()
                    import torch
                    if torch.cuda.is_available():
                        try:
                            torch.backends.cudnn.benchmark = False  # True يسبب توقفات مع أحجام مدخلات متغيرة
                        except Exception:  # noqa
                            pass
                        try:
                            dev = torch.cuda.get_device_name(0)
                        except Exception:  # noqa
                            dev = "CUDA"
                        self.q.put(("log", f"GPU متاح: {dev} (CUDA {torch.version.cuda})"))
                    else:
                        self.q.put(("log", f"تنبيه: CUDA غير متاح في PyTorch ({torch.__version__})؛ "
                                           "سيتم استخدام CPU. لتشغيل GPU ثبّت نسخة CUDA من PyTorch"))
                        use_gpu = False
                except Exception as e:  # noqa
                    self.q.put(("log", f"تعذر فحص CUDA ({e})؛ سيتم استخدام CPU"))
                    use_gpu = False
            self.q.put(("log", f"جاري تحميل EasyOCR {'(نموذج مشترك)' if shared else '(نموذج خاص بهذه القناة)'} "
                               f"(اللغات: {', '.join(cfg.langs)}، GPU: "
                               f"{'نعم' if use_gpu else 'لا'})... أول تشغيل قد ينزّل النماذج"))
            if not use_gpu:
                self._tune_cpu_threads(cfg)
            try:
                reader = easyocr.Reader(cfg.langs, gpu=use_gpu, verbose=False)
            except Exception as e:  # noqa
                if use_gpu:
                    self.q.put(("log", f"تعذر استخدام GPU ({e})؛ سيتم استخدام CPU"))
                    self._tune_cpu_threads(cfg)
                    reader = easyocr.Reader(cfg.langs, gpu=False, verbose=False)
                else:
                    raise
            entry = (reader, threading.Lock())
            cache[key] = entry
            return entry

    def _is_excluded(self, cfg, text):
        low = str(text).strip().lower()
        for ex in getattr(cfg, "exclude", []):
            if low == ex:
                return True
        return False

    def _match_letters(self, cfg, t2, conf):
        """كود حروف إنجليزية فقط: كلها صغيرة أو كلها كبيرة، أو مختلطة مثل aasdasQEQ
        إذا كان خيار «قبول حروف مختلطة» مفعّلاً (كان المختلط يُرفض لتفادي الأسماء مثل PlayStation؛
        أضِف أي كلمة لا تريد تشويشها إلى «كلمات مستبعدة»)."""
        if not (t2.islower() or t2.isupper()) and not getattr(cfg, "allow_mixed", False):
            return False
        n = len(t2)
        lo, hi = cfg.code_min, cfg.code_max
        if lo <= n <= hi:
            return True
        # OCR قد يُسقط حرفاً طرفياً من الكود (مثل قراءة AZSFEWTF كـ ZSFEWTF)؛
        # نقبل طولاً أقل بحرف واحد فقط إذا كانت الثقة عالية والحروف لا تشبه كلمة عادية (قليلة المتحركات)
        if lo > 1 and n == lo - 1:
            vowels = sum(ch in "aeiouAEIOU" for ch in t2)
            return float(conf) >= 0.5 and vowels <= 2
        return False

    def _match(self, cfg, text, conf=1.0):
        t = str(text).strip()
        if self._is_excluded(cfg, t):
            return False
        if cfg.target_mode == self.TARGET_RANDOM:
            # كود عشوائي مثل kyzttlogeij أو AZSFEWTF: كلمة واحدة بأحرف إنجليزية
            if any(ch.isspace() for ch in t):
                return False
            t2 = t.strip(".,:;!?\"'()[]{}")
            if not re.fullmatch(r"[A-Za-z]+", t2 or ""):
                return False
            return self._match_letters(cfg, t2, conf)
        if cfg.target_mode == self.TARGET_RANDOM_MIX:
            # "كل الحروف والأرقام والرموز": يقبل أي كود من ASCII بلا مسافات
            #   - حروف فقط (AZSFEWTF) بنفس شرط الوضع الأول
            #   - أو يحتوي رقماً/رمزاً (AFAS@#$DSA ، !@#QWE121as ، QWE!@QWE)
            # ويستبعد الكلمات العادية المرتبطة بشرطة/فاصلة عليا مثل ZAIRE-EMERY والأرقام/الأوقات فقط (57:05)
            t2 = t.strip().strip("\"'()[]{}<>.,:;")
            if not t2 or len(t2) > 64:
                return False
            if any(ord(ch) < 33 or ord(ch) > 126 for ch in t2):
                return False
            if not any(ch.isalpha() for ch in t2):
                return False
            if all(ch.isalpha() for ch in t2):
                return self._match_letters(cfg, t2, conf)
            if re.fullmatch(r"[A-Za-z]+(?:['\u2019\-][A-Za-z]+)+", t2):
                return False
            n = len(t2)
            lo, hi = cfg.code_min, cfg.code_max
            if lo <= n <= hi:
                return True
            if lo > 1 and n == lo - 1:
                return float(conf) >= 0.5
            return False
        # وضع الكلمات/الأنماط
        if not cfg.patterns:
            return True
        for rx in cfg.patterns:
            if rx.search(t):
                return True
        return False

    def _ocr_kwargs(self, cfg):
        """وسائط readtext: تقييد الحروف المسموحة وضبط عتبات CRAFT يرفع دقة قراءة الأكواد البيضاء
        والرموز @#$ على خلفيات مزدحمة (مثل الشباك ولوحات الإعلانات)."""
        kw = {}
        if cfg.target_mode == self.TARGET_RANDOM_MIX:
            kw["allowlist"] = (string.ascii_letters + string.digits + " " +
                               "!@#$%^&*()-_=+[]{};:'\",.<>/?\\|`~")
            kw["width_ths"] = 0.8
            kw["low_text"] = 0.3
            kw["link_threshold"] = 0.3
            kw["text_threshold"] = 0.6
        elif cfg.target_mode == self.TARGET_RANDOM:
            kw["allowlist"] = string.ascii_letters + " "
            kw["width_ths"] = 0.8
            kw["low_text"] = 0.3
            kw["link_threshold"] = 0.3
            kw["text_threshold"] = 0.6
        return kw

    def _ocr_items(self, cv2, reader, cfg, frame, max_w=None, skip_ignore=False):
        """OCR خام على الإطار؛ يرجع قائمة {box, text, conf} بإحداثيات الإطار الأصلي.
        max_w: تجاوز «أقصى عرض للـ OCR» لهذه القراءة (يستخدمه الضبط التلقائي على المعالج)."""
        h, w = frame.shape[:2]
        scale = 1.0
        img = frame
        limit = cfg.ocr_max_w if max_w is None else max_w
        if limit and w > limit:
            scale = w / float(limit)
            nh = max(1, int(round(h / scale)))
            img = cv2.resize(frame, (int(limit), nh), interpolation=cv2.INTER_AREA)
        regions = [] if skip_ignore else (getattr(cfg, "ignore_regions", None) or [])
        if regions:
            # تغطية مناطق التجاهل بلون موحّد قبل OCR حتى لا يكتشف النصوص داخلها
            img = img.copy()
            ih, iw = img.shape[:2]
            fill = 0 if img.ndim == 2 else (0, 0, 0)
            for r in regions:
                try:
                    rx1 = max(0, min(iw, int(round(float(r[0]) * iw))))
                    ry1 = max(0, min(ih, int(round(float(r[1]) * ih))))
                    rx2 = max(0, min(iw, int(round(float(r[2]) * iw))))
                    ry2 = max(0, min(ih, int(round(float(r[3]) * ih))))
                except Exception:  # noqa
                    continue
                if rx2 > rx1 and ry2 > ry1:
                    img[ry1:ry2, rx1:rx2] = fill
        # في أوضاع الكود العشوائي: تحويل الإطار للرمادي يقلل تشتت الألوان (العشب/الإعلانات)
        # فيرفع دقة التقاط النصوص البيضاء ويسرّع EasyOCR على المعالج بنحو 25-30%.
        if img.ndim == 3 and cfg.target_mode in (self.TARGET_RANDOM, self.TARGET_RANDOM_MIX):
            img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        kw = self._ocr_kwargs(cfg)
        try:
            with cfg.ocr_lock:
                try:
                    results = reader.readtext(img, detail=1, paragraph=False, **kw)
                except TypeError:
                    results = reader.readtext(img, detail=1, paragraph=False)
        except Exception as e:  # noqa
            self.q.put(("log", f"تعذر تشغيل OCR: {e}"))
            return []
        items = []
        for item in results:
            try:
                bbox, text, conf = item[0], str(item[1]).strip(), float(item[2])
            except Exception:  # noqa
                continue
            if not text:
                continue
            xs = [float(p[0]) * scale for p in bbox]
            ys = [float(p[1]) * scale for p in bbox]
            x1 = max(0, int(min(xs)))
            y1 = max(0, int(min(ys)))
            x2 = min(w, int(max(xs)) + 1)
            y2 = min(h, int(max(ys)) + 1)
            if x2 - x1 < 2 or y2 - y1 < 2:
                continue
            if regions:
                # تجاهل أي نتيجة مركزها داخل منطقة تجاهل (احتياطاً)
                ncx = (x1 + x2) / (2.0 * max(1, w))
                ncy = (y1 + y2) / (2.0 * max(1, h))
                ignored = False
                for r in regions:
                    try:
                        if float(r[0]) <= ncx <= float(r[2]) and float(r[1]) <= ncy <= float(r[3]):
                            ignored = True
                            break
                    except Exception:  # noqa
                        continue
                if ignored:
                    continue
            items.append({"box": (x1, y1, x2, y2), "text": text, "conf": conf,
                          "tilt": self._quad_tilt(bbox)})
        return items

    @staticmethod
    def _quad_tilt(quad):
        """أقصى ميل للخط العلوي/السفلي لصندوق EasyOCR بالدرجات (0 = أفقي تماماً).
        النص المتراكب أفقي دائماً، أما نص المشهد المائل/المنحني فيظهر بميل واضح."""
        try:
            def ang(p, q):
                a = math.degrees(math.atan2(float(q[1]) - float(p[1]), float(q[0]) - float(p[0])))
                while a > 90.0:
                    a -= 180.0
                while a < -90.0:
                    a += 180.0
                return abs(a)
            return max(ang(quad[0], quad[1]), ang(quad[3], quad[2]))
        except Exception:  # noqa
            return 0.0

    @staticmethod
    def _group_lines(items):
        """تجميع قطع OCR في أسطر (نفس الارتفاع تقريباً ونفس المحور الرأسي)، كل سطر مرتب من اليسار."""
        lines = []
        for it in sorted(items, key=lambda i: (i["box"][1] + i["box"][3]) / 2.0):
            b = it["box"]
            cy = (b[1] + b[3]) / 2.0
            hh = max(1, b[3] - b[1])
            for ln in lines:
                if abs(cy - ln["cy"]) <= 0.5 * max(hh, ln["h"]) and 0.5 <= hh / float(ln["h"]) <= 2.0:
                    ln["items"].append(it)
                    n = len(ln["items"])
                    ln["cy"] = (ln["cy"] * (n - 1) + cy) / n
                    ln["h"] = (ln["h"] * (n - 1) + hh) / n
                    break
            else:
                lines.append({"cy": cy, "h": float(hh), "items": [it]})
        for ln in lines:
            ln["items"].sort(key=lambda i: i["box"][0])
        return [ln["items"] for ln in lines]

    def _candidates(self, cfg, items):
        """يختار القطع المطابقة للهدف. في وضع (حروف وأرقام ورموز) يلصق القطع المتجاورة على نفس السطر
        لأن EasyOCR كثيراً ما يقطع الكود عند الرموز (مثل 'AFAS@#$' + 'DSA') فلا تطابق أي قطعة وحدها.
        يرجع [(box, text, conf)]."""
        out = []
        if cfg.target_mode != self.TARGET_RANDOM_MIX:
            for it in items:
                if it["conf"] >= cfg.min_conf and self._match(cfg, it["text"], it["conf"]):
                    out.append((it["box"], it["text"], it["conf"]))
            return out
        # القطع منخفضة الثقة (غالباً الرموز) تدخل في اللصق فقط؛ الثقة النهائية تُحسب للكود كاملاً
        floor = cfg.min_conf * 0.4
        pool = [it for it in items if it["conf"] >= floor]
        for line in self._group_lines(pool):
            i = 0
            n = len(line)
            while i < n:
                best = None
                for j in range(min(n - 1, i + 5), i - 1, -1):
                    chain = line[i:j + 1]
                    ok = True
                    for k in range(1, len(chain)):
                        a, b = chain[k - 1]["box"], chain[k]["box"]
                        ha, hb = max(1, a[3] - a[1]), max(1, b[3] - b[1])
                        cya, cyb = (a[1] + a[3]) / 2.0, (b[1] + b[3]) / 2.0
                        gap = b[0] - a[2]
                        if gap > 0.8 * max(ha, hb):
                            ok = False
                            break
                        # منع لصق لافتة/خلفية كبيرة ومنحرفة رأسياً بالكود (مثل RIS بجانب QWE!@QWE)
                        if not (0.65 <= hb / float(ha) <= 1.54) or abs(cya - cyb) > 0.35 * min(ha, hb):
                            ok = False
                            break
                    if not ok:
                        continue
                    text = "".join(c["text"] for c in chain)
                    # إزالة شظية منفصلة بمسافة في الطرف (مثل ضجيج لوحة إعلان ملاصقة للكود)
                    if any(ch.isspace() for ch in text):
                        parts = [p for p in text.split() if len(p) >= 2]
                        if len(parts) == 1 and j == i:
                            text = parts[0]
                        else:
                            continue
                    if j > i and all(ch.isalpha() for ch in text):
                        continue  # لا نلصق كلمات عادية؛ اللصق فقط عند وجود رمز/رقم في القطع
                    tot = sum(max(1, len(c["text"])) for c in chain)
                    conf = sum(c["conf"] * max(1, len(c["text"])) for c in chain) / float(tot)
                    if conf < cfg.min_conf:
                        continue
                    if j > i and len(text) > cfg.code_max:
                        continue
                    if self._match(cfg, text, conf):
                        box = (min(c["box"][0] for c in chain), min(c["box"][1] for c in chain),
                               max(c["box"][2] for c in chain), max(c["box"][3] for c in chain))
                        best = (j, box, text, conf)
                        break
                if best is not None:
                    out.append((best[1], best[2], best[3]))
                    i = best[0] + 1
                else:
                    i += 1
        return out

    def _detect_details(self, cv2, reader, cfg, frame, raw_out=None, max_w=None, skip_ignore=False):
        """OCR على الإطار؛ يرجع قائمة (صندوق موسّع، صندوق النص الخام، النص، الثقة)."""
        h, w = frame.shape[:2]
        items = self._ocr_items(cv2, reader, cfg, frame, max_w=max_w, skip_ignore=skip_ignore)
        if raw_out is not None:
            raw_out.extend(items)
        if getattr(cfg, "static_only", False):
            mt = float(getattr(cfg, "max_tilt", 0.0) or 0.0)
            if mt > 0.0:
                # النص المتراكب لا يميل مع الكاميرا؛ نستبعد النص المائل/المنحني داخل المشهد
                # مع إبقاء قطع الرموز الصغيرة غير الأبجدية لتدخل في اللصق دون أن ينقطع الكود
                items = [
                    it for it in items
                    if float(it.get("tilt", 0.0)) <= mt
                    or (cfg.target_mode == self.TARGET_RANDOM_MIX
                        and len(it.get("text", "")) <= 2
                        and not any(ch.isalpha() for ch in it.get("text", "")))
                ]
        m = cfg.margin
        details = []
        for (rbox, text, conf) in self._candidates(cfg, items):
            rx1, ry1, rx2, ry2 = rbox
            th = max(1, ry2 - ry1)
            # في أوضاع الكود العشوائي: هامش أفقي متناسب مع ارتفاع النص عندما يُشتبه بقصّ حرف أو رمز طرفي
            # (أقصر من الحد الأدنى أو يبدأ/ينتهي برمز مثل # أو @)
            ml = mr = m
            if cfg.target_mode in (self.TARGET_RANDOM, self.TARGET_RANDOM_MIX):
                base_pad = max(m, cfg.code_pad)
                ml = mr = base_pad
                t_clean = text.strip()
                if t_clean and len(t_clean) < cfg.code_min:
                    extra = int(round(th * 0.5))
                    ml = max(ml, extra)
                    mr = max(mr, extra)
                if cfg.target_mode == self.TARGET_RANDOM_MIX and t_clean:
                    if not t_clean[0].isalnum():
                        ml = max(ml, int(round(th * 0.6)))
                    if not t_clean[-1].isalnum():
                        mr = max(mr, int(round(th * 0.6)))
            x1 = max(0, rx1 - ml)
            y1 = max(0, ry1 - m)
            x2 = min(w, rx2 + mr)
            y2 = min(h, ry2 + m)
            if rx2 - rx1 < 4 or ry2 - ry1 < 4 or x2 - x1 < 2 or y2 - y1 < 2:
                continue
            # حد أقصى لأبعاد النص: ما تجاوزه (عرضاً أو ارتفاعاً) لا يُموَّه (0 = بلا حد)
            mbw = int(getattr(cfg, "max_box_w", 0) or 0)
            mbh = int(getattr(cfg, "max_box_h", 0) or 0)
            if (mbw and rx2 - rx1 > mbw) or (mbh and ry2 - ry1 > mbh):
                continue
            details.append(((x1, y1, x2, y2), (rx1, ry1, rx2, ry2), text.strip(), conf))
        return details

    def _build_tracks(self, cv2, frame, details, hit=0, cfg=None, confirm=False):
        """يبني قوالب تتبّع من إطار OCR: قالب النص + هامش التمويه لكل جهة.
        مع «ثبات الموضع»: anchor = موضع النص على الشاشة، وok = هل تأكد ثباته (يُموَّه) بعد."""
        if not details:
            return []
        static = bool(cfg is not None and getattr(cfg, "static_only", False))
        need = max(1, int(getattr(cfg, "static_need", 2) or 1)) if static else 1
        gray = frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        tracks = []
        for exp, raw, text, conf in details:
            rx1, ry1, rx2, ry2 = raw
            tpl = gray[ry1:ry2, rx1:rx2]
            if tpl.size == 0 or tpl.shape[0] < 4 or tpl.shape[1] < 4:
                continue
            tracks.append({
                "tpl": tpl.copy(),
                "raw": [rx1, ry1, rx2, ry2],
                "m": (rx1 - exp[0], ry1 - exp[1], exp[2] - rx2, exp[3] - ry2),
                "text": text,
                "conf": conf,
                "miss": 0,
                "hit": hit,   # رقم الإطار الذي رأى فيه OCR هذا الهدف آخر مرة (لحساب مدة الاحتفاظ)
                "static": static,
                "anchor": [rx1, ry1, rx2, ry2] if static else None,
                "seen": 1,
                # القراءة الأولى (قبل بدء البث) مؤكدة، وما يظهر لاحقاً يحتاج «تأكيدات» متتالية
                "ok": (not static) or bool(confirm) or need <= 1,
            })
        return tracks

    @staticmethod
    def _texts_overlap(a, b):
        """هل النصان يمثلان نفس النص تقريباً؟ (يتسامح مع قراءة OCR جزئية مثل 'zttlogeij')"""
        a = re.sub(r"\s+", "", str(a)).lower()
        b = re.sub(r"\s+", "", str(b)).lower()
        if not a or not b:
            return False
        if a in b or b in a:
            return True
        # أطول سلسلة فرعية مشتركة
        prev = [0] * (len(b) + 1)
        best = 0
        for ca in a:
            cur = [0] * (len(b) + 1)
            for j, cb in enumerate(b, 1):
                if ca == cb:
                    v = prev[j - 1] + 1
                    cur[j] = v
                    if v > best:
                        best = v
            prev = cur
        return best >= max(4, min(len(a), len(b)) // 2)

    @staticmethod
    def _box_overlap(a, b):
        """نسبة التقاطع إلى مساحة الأصغر بين صندوقين."""
        ix = min(a[2], b[2]) - max(a[0], b[0])
        iy = min(a[3], b[3]) - max(a[1], b[1])
        if ix <= 0 or iy <= 0:
            return 0.0
        area = min(max(1, (a[2] - a[0]) * (a[3] - a[1])), max(1, (b[2] - b[0]) * (b[3] - b[1])))
        return (ix * iy) / float(area)

    @staticmethod
    def _same_place(a, b, tol):
        """هل الصندوقان في نفس موضع الشاشة؟ يتسامح مع اهتزاز OCR وتغيّر دقة القراءة
        (قراءة أوسع/أضيق/أزاح بضع نقاط لنفس النص ليست حركة): تقارب المركز بمسموح
        إضافي 15% من أبعاد الصندوق، أو تداخل ≥ 60% من مساحة أصغرهما."""
        aw, ah = max(1, a[2] - a[0]), max(1, a[3] - a[1])
        bw, bh = max(1, b[2] - b[0]), max(1, b[3] - b[1])
        acx, acy = (a[0] + a[2]) / 2.0, (a[1] + a[3]) / 2.0
        bcx, bcy = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
        t = max(0.0, float(tol))
        if (abs(acx - bcx) <= t + 0.15 * max(aw, bw)
                and abs(acy - bcy) <= t + 0.15 * max(ah, bh)):
            return True
        ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
        iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
        return ix * iy >= 0.6 * min(aw * ah, bw * bh)

    def _merge_tracks(self, old_tracks, new_tracks, now, cfg=None):
        """دمج نتائج OCR الجديدة مع المسارات الحالية. كل مسار يقابل منطقة تمويه؛ كلما وجد OCR
        الهدف في نفس المنطقة يُحدَّث رقم إطار آخر اكتشاف (hit=now) فتُعاد مدة الاحتفاظ من الصفر.

        مع «ثبات الموضع»: المسار لا يُموَّه حتى يُقرأ النص في نفس موضع الشاشة «تأكيدات» مرات،
        ويُلغى فوراً إذا ظهر نفس النص في موضع آخر (كلمة تتحرك داخل المشهد) فلا يبقى تمويه خاطئ."""
        static = bool(cfg is not None and getattr(cfg, "static_only", False))
        tol = float(getattr(cfg, "static_px", 16.0) or 0.0) if static else 0.0
        need = max(1, int(getattr(cfg, "static_need", 2) or 1)) if static else 1
        fresh = []
        used = set()
        dead = set()
        for nt in new_tracks:
            ncx = (nt["raw"][0] + nt["raw"][2]) / 2.0
            ncy = (nt["raw"][1] + nt["raw"][3]) / 2.0
            nw = max(1, nt["raw"][2] - nt["raw"][0])
            nh = max(1, nt["raw"][3] - nt["raw"][1])
            best = None
            for idx, ot in enumerate(old_tracks):
                if idx in used or idx in dead:
                    continue
                ov = self._box_overlap(ot["raw"], nt["raw"])
                same_text = self._texts_overlap(ot.get("text", ""), nt.get("text", ""))
                score = None
                if ov >= 0.3 and (same_text or not static):
                    score = -ov  # نفس المنطقة (أفضلية للأكبر تقاطعاً)
                elif same_text:
                    ow = max(1, ot["raw"][2] - ot["raw"][0])
                    oh = max(1, ot["raw"][3] - ot["raw"][1])
                    ocx = (ot["raw"][0] + ot["raw"][2]) / 2.0
                    ocy = (ot["raw"][1] + ot["raw"][3]) / 2.0
                    dx = abs(ocx - ncx)
                    dy = abs(ocy - ncy)
                    if dx <= 3.0 * max(ow, nw) + 80 and dy <= 2.5 * max(oh, nh) + 60:
                        score = dx + dy
                if score is not None and (best is None or score < best[0]):
                    best = (score, idx)
            if best is None:
                nt["hit"] = now
                fresh.append(nt)
                continue
            ot = old_tracks[best[1]]
            used.add(best[1])
            ref_box = ot.get("anchor") or ot["raw"]
            if static and not self._same_place(ref_box, nt["raw"], tol):
                if ot.get("ok"):
                    # لا نلغي التمويه المؤكّد من قراءة واحدة متذبذبة (مثل تداخل الشبكة أو الإعلان خلف الكود)؛
                    # ننتظر قراءتين متتاليتين خارج الموضع الثابت حتى لا يقطع التمويه ويظهر الهدف لحظياً.
                    mm = int(ot.get("miss_move", 0)) + 1
                    ot["miss_move"] = mm
                    if mm >= 2:
                        dead.add(best[1])  # تحرّك فعلياً عن موضعه الثابت: أوقف التمويه
                else:
                    # مسار غير مؤكد بعد: ننقله لأحدث موضع (نص متحرك) ونصفّر التأكيدات
                    ot["raw"] = list(nt["raw"])
                    ot["tpl"] = nt["tpl"]
                    ot["m"] = nt["m"]
                    ot["text"] = nt["text"]
                    ot["conf"] = nt["conf"]
                    ot["seen"] = 1
                    ot["hit"] = now
                    ot["miss_move"] = 0
                continue
            ot["miss_move"] = 0
            ot["hit"] = now
            ot["text"] = nt["text"]
            ot["conf"] = nt["conf"]
            if static:
                ot["seen"] = int(ot.get("seen", 1)) + 1
                if not ot.get("ok") and ot["seen"] >= need:
                    ot["ok"] = True
                    ot["anchor"] = list(ot["raw"])
                    ot["m"] = nt["m"]
            else:
                om, nm = ot["m"], nt["m"]
                ot["m"] = (max(om[0], nm[0]), max(om[1], nm[1]), max(om[2], nm[2]), max(om[3], nm[3]))
                if ot.get("miss", 0) >= 3:
                    # كان التتبّع ضائعاً: نعتمد موضع/قالب القراءة الجديدة
                    ot["raw"] = list(nt["raw"])
                    ot["tpl"] = nt["tpl"]
                    ot["miss"] = 0
        merged = [t for i, t in enumerate(old_tracks) if i not in dead] + fresh
        # إزالة المسارات المكرّرة (صندوق داخل صندوق آخر)
        keep = []
        for i, t in enumerate(merged):
            dup = False
            for j, u in enumerate(merged):
                if i == j:
                    continue
                if self._box_overlap(t["raw"], u["raw"]) >= 0.85:
                    ta = (t["raw"][2] - t["raw"][0]) * (t["raw"][3] - t["raw"][1])
                    ua = (u["raw"][2] - u["raw"][0]) * (u["raw"][3] - u["raw"][1])
                    if ta < ua or (ta == ua and i > j):
                        u["hit"] = max(u.get("hit", 0), t.get("hit", 0))
                        dup = True
                        break
            if not dup:
                keep.append(t)
        mx = int(getattr(cfg, "max_boxes", 0) or 0) if cfg is not None else 0
        if mx > 0 and len(keep) > mx:
            # المسارات الحالية (المؤكدة أولاً) تحتفظ بمكانها، وما زاد من اكتشافات جديدة يُتجاهل
            keep = sorted(keep, key=lambda t: 0 if t.get("ok", True) else 1)[:mx]
        return keep

    def _track_boxes(self, cv2, frame, tracks, cfg):
        """يتبع كل قالب نص في الإطار الحالي ويعيد صناديقه الموسّعة بالهامش.
        بحث محلي ضيق حول آخر موضع معروف + تحديث بطيء للقالب عند التطابق القوي
        (لمواكبة تغيّر الخلفية خلف النص الشفاف). لا ينتقل الصندوق بعيداً عن موضعه
        حتى لا يعلق على منطقة خاطئة؛ وعند فشل التتبّع يبقى في آخر موضع معروف
        حتى وصول نتيجة OCR جديدة."""
        fh, fw = frame.shape[:2]
        boxes = []
        if not tracks:
            return boxes
        pad = 24
        for tr in tracks:
            if tr.get("static") and tr.get("anchor"):
                # نص ثابت على الشاشة (متراكب): لا نبحث عن القالب ولا نحرّك الصندوق
                rx1, ry1, rx2, ry2 = tr["anchor"]
            else:
                tpl = tr["tpl"]
                th, tw = tpl.shape[:2]
                if tw < 4 or th < 4:
                    continue
                rx1, ry1 = tr["raw"][0], tr["raw"][1]
                sx1 = max(0, rx1 - pad)
                sy1 = max(0, ry1 - pad)
                sx2 = min(fw, rx1 + tw + pad)
                sy2 = min(fh, ry1 + th + pad)
                if sx2 - sx1 >= tw and sy2 - sy1 >= th:
                    win = frame[sy1:sy2, sx1:sx2]
                    gray = win if win.ndim == 2 else cv2.cvtColor(win, cv2.COLOR_BGR2GRAY)
                    try:
                        res = cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED)
                        _, maxv, _, maxloc = cv2.minMaxLoc(res)
                    except cv2.error:
                        maxv, maxloc = 0.0, (0, 0)
                    if maxv >= 0.55:
                        nx = sx1 + maxloc[0]
                        ny = sy1 + maxloc[1]
                        tr["raw"] = [nx, ny, nx + tw, ny + th]
                        tr["miss"] = 0
                        if maxv >= 0.80:
                            cur = gray[maxloc[1]:maxloc[1] + th, maxloc[0]:maxloc[0] + tw]
                            if cur.shape[:2] == tpl.shape[:2]:
                                tr["tpl"] = cv2.addWeighted(tpl, 0.85, cur, 0.15, 0)
                    else:
                        tr["miss"] = tr.get("miss", 0) + 1
                rx1, ry1, rx2, ry2 = tr["raw"]
            ml, mt, mr, mb = tr["m"]
            x1 = max(0, rx1 - ml)
            y1 = max(0, ry1 - mt)
            x2 = min(fw, rx2 + mr)
            y2 = min(fh, ry2 + mb)
            if x2 - x1 < 2 or y2 - y1 < 2:
                continue
            boxes.append((x1, y1, x2, y2))
        return boxes

    def _detect_hot(self, cv2, reader, cfg, frame, hot, ref_w=0):
        """قراءة سريعة لمناطق صغيرة حول آخر مكان ظهر فيه الهدف بنفس مقياس المسح الكامل (ref_w)
        بدلاً من دقة 1000px البطيئة، فتكون أسرع بـ 5-7 مرات مع الحفاظ على اتساق نتائج EasyOCR."""
        h, w = frame.shape[:2]
        out = []
        scale_ratio = (float(ref_w) / float(w)) if (ref_w and w > ref_w) else 1.0
        for z in hot:
            bw, bh = z[2] - z[0], z[3] - z[1]
            px = max(40, int(bw * 0.25))
            py = max(30, int(bh * 0.8))
            cx1, cy1 = max(0, z[0] - px), max(0, z[1] - py)
            cx2, cy2 = min(w, z[2] + px), min(h, z[3] + py)
            crop = frame[cy1:cy2, cx1:cx2]
            if crop.shape[0] < 8 or crop.shape[1] < 8:
                continue
            crop_max_w = max(160, int(round(crop.shape[1] * scale_ratio))) if scale_ratio < 1.0 else 0
            for (exp, raw, text, conf) in self._detect_details(cv2, reader, cfg, crop, max_w=crop_max_w, skip_ignore=True):
                e = (max(0, exp[0] + cx1), max(0, exp[1] + cy1), min(w, exp[2] + cx1), min(h, exp[3] + cy1))
                r = (raw[0] + cx1, raw[1] + cy1, raw[2] + cx1, raw[3] + cy1)
                if any(self._same_place(r, o[1], 6) for o in out):
                    continue
                out.append((e, r, text, conf))
        return out

    def _ocr_worker(self, cv2, reader, cfg, st, lock, evt, stop_ev):
        """خيط OCR خلفي: يعالج أحدث إطار مطلوب دون إيقاف تدفق الإطارات إلى ffmpeg.

        على المعالج يضبط نفسه: يقيس زمن كل قراءة ويخفض دقة الإدخال تلقائياً إن كانت القراءة
        أبطأ من أن تُبقي التمويه متصلاً، ويقلّل فترات الراحة بحيث تأتي نتيجة OCR جديدة
        ثلاث مرات على الأقل داخل مدة الاحتفاظ (hold_sec) فلا ينقطع التمويه."""
        hold = max(0.0, float(getattr(cfg, "hold_sec", 0.0) or 0.0))
        if getattr(cfg, "gpu", False):
            # GPU سريع أصلاً: لا نخفض الدقة إلا إذا صارت القراءة بطيئة فعلاً
            target = max(0.05, min(0.35, hold / 3.0)) if hold > 0 else 0.35
        else:
            # على المعالج: الهدف ألا تتجاوز القراءة ثلث مدة الاحتفاظ (حتى لا ينقطع التمويه)
            target = max(0.05, hold / 3.0) if hold > 0 else 0.5
        conf_max = int(getattr(cfg, "ocr_max_w", 0) or 0)
        hot, cycle, hot_logged = [], 0, False
        prio_abs = bool(getattr(cfg, "prio_abs", False))
        prio_abs_sec = max(0.0, float(getattr(cfg, "prio_abs_sec", 0.0) or 0.0))
        abs_until = 0.0
        hot_keep = max(2.0, prio_abs_sec) if (prio_abs and prio_abs_sec > 0) else 2.0  # ثوانٍ: تُهمل المنطقة سريعاً إذا اختفى الهدف منها
        full_every = max(2, int(getattr(cfg, "prio_full_every", 3) or 3))   # مسح كامل كل N قراءات
        hi = lo = 0
        cur_w = None
        ema = 0.0
        last_tune = 0.0
        while not stop_ev.is_set():
            if not evt.wait(0.2):
                continue
            evt.clear()
            with lock:
                job = st.get("pending")
                st["pending"] = None
                if job is None:
                    continue
                flag = getattr(cfg, "ocr_flag", None)
                if flag is not None and not flag.is_set():
                    st["busy"] = False
                    continue
                st["busy"] = True
                trig = st.get("trig_frame")
            if reader is None:
                # التحميل المتأخر: بدأ البث والتشويش متوقف، ثم فُعّل من الزر أثناء العمل
                try:
                    import easyocr
                    reader, ocr_lock = self._make_reader(easyocr, cfg)
                    cfg.ocr_lock = ocr_lock
                except Exception as e:  # noqa
                    self.q.put(("log", f"تعذر تحميل EasyOCR عند تشغيل التشويش: {e}"))
                    with lock:
                        st["busy"] = False
                        st["load_failed"] = True
                    continue
            if cur_w is None:
                w0 = int(job.shape[1])
                hi = min(w0, conf_max) if conf_max > 0 else w0
                # أرضية الدقة: لا ننزل أكثر من الربع حتى لا تفقد القراءة النص الصغير (وبحد أدنى 320px)
                lo = min(hi, max(320, min(640, hi * 3 // 4)))
                cur_w = hi
                st["ocr_w"] = cur_w
            t0 = time.monotonic()
            full_scan = True
            try:
                prio = bool(getattr(cfg, "priority_zone", False)) or (prio_abs and prio_abs_sec > 0)
                now_t = time.monotonic()
                if prio:
                    hot = [z for z in hot if now_t - z[4] <= hot_keep]
                cycle += 1
                details = []
                in_abs = bool(prio_abs and prio_abs_sec > 0 and hot and now_t < abs_until)
                if prio and hot and (in_abs or cycle % full_every != 0):
                    # أولوية المنطقة / الأولوية المطلقة: نبدأ بقراءة سريعة حول مكان آخر ظهور للهدف بنفس مقياس المسح الكامل
                    details = self._detect_hot(cv2, reader, cfg, job, hot, ref_w=cur_w)
                    full_scan = not details       # لم نجده هناك؟ مسح كامل فوراً (ربما تحرك أو اختفى)
                if full_scan:
                    details = self._detect_details(cv2, reader, cfg, job, max_w=cur_w)
                if prio and details:
                    for d in details:
                        r = d[1]
                        hot = [z for z in hot if not self._same_place(r, z[:4], 6)]
                        hot.append([r[0], r[1], r[2], r[3], now_t])
                    hot = hot[-max(1, int(getattr(cfg, "max_boxes", 0) or 4)):]
                    if prio_abs and prio_abs_sec > 0 and (full_scan or not in_abs):
                        abs_until = now_t + prio_abs_sec
                    if not hot_logged:
                        hot_logged = True
                        if prio_abs and prio_abs_sec > 0:
                            self.q.put(("log", f"أولوية مطلقة ({prio_abs_sec:g}ث): التركيز على منطقة الهدف المكتشَفة دون مسح كامل خلال هذه المدة"))
                        else:
                            self.q.put(("log", "أولوية المنطقة: سأقرأ مكان الهدف أولاً بقراءة سريعة، ومسح كامل دوري للبحث عن أهداف جديدة"))
                tracks = self._build_tracks(cv2, job, details, cfg=cfg) if details else []
            except Exception as e:  # noqa
                self.q.put(("log", f"خطأ في OCR: {e}"))
                tracks = []
            ms = (time.monotonic() - t0) * 1000.0
            if full_scan:
                ema = ms if ema <= 0.0 else (ema * 0.65 + ms * 0.35)
            # ضبط تلقائي لعرض القراءة حتى يبقى زمن الإطار قريباً من الهدف (يقيسه المسح الكامل فقط)
            if full_scan and hi > lo:
                now = time.monotonic()
                if ema > 1.25 * target * 1000.0 and cur_w > lo and now - last_tune > 1.2:
                    ratio = max(0.45, min(0.85, (target * 1000.0 / ema) ** 0.5))
                    new_w = max(lo, int(cur_w * ratio) // 8 * 8)
                    if new_w < cur_w:
                        cur_w = new_w
                        last_tune = now
                        self.q.put(("log", f"تسريع OCR: خفض عرض القراءة إلى {cur_w}px "
                                           f"(كان {ema:.0f}ms للإطار)"))
                elif ema < 0.55 * target * 1000.0 and cur_w < hi and now - last_tune > 5.0:
                    new_w = min(hi, int(cur_w * 1.3) // 8 * 8)
                    if new_w > cur_w:
                        cur_w = new_w
                        last_tune = now
                        self.q.put(("log", f"رفع دقة OCR إلى {cur_w}px ({ema:.0f}ms للإطار)"))
            with lock:
                st["ocr_ms"] = ms
                st["ocr_w"] = cur_w
                st["jobs"] = st.get("jobs", 0) + 1
                st["last_frame"] = trig
                if tracks:
                    st["incoming"] = tracks
                    st["matched"] = [t["text"] for t in tracks]
                else:
                    # لا نمسح مناطق التمويه هنا: الحلقة الرئيسية تُبقيها حتى تنتهي مدة الاحتفاظ
                    st["matched"] = []
                st["busy"] = False
            # سقف حمل OCR: نرتاح بنصف زمن المعالجة (و%20 على الأقل حتى تجد حلقة الفيديو
            # و x264 أنوية حرة)، لكن لا ندع الفاصل يتجاوز ثلث مدة الاحتفاظ وإلا انقضت
            # مدة التمويه قبل وصول النتيجة التالية (وهذا سبب انقطاعه طويلاً على المعالج).
            # عند اكتشاف هدف جديد (tracks) نختصر الاستراحة لتسريع التأكيد الثاني فوراً.
            ms_s = ms / 1000.0
            if tracks and getattr(cfg, "static_only", False) and int(getattr(cfg, "static_need", 2) or 1) > 1:
                gap = min(0.15, 0.2 * ms_s)
            elif hold > 0:
                gap = min(0.5 * ms_s, max(0.2 * ms_s, hold / 3.0 - ms_s))
            else:
                gap = 0.5 * ms_s
            gap = min(2.0, max(0.0, gap))
            with lock:
                st["period"] = ms_s + gap
            if stop_ev.wait(gap):
                break
            if stop_ev.is_set():
                break

    def _apply_blur(self, cv2, cfg, frame, boxes):
        """تمويه كل صندوق ثم دمجه مع الأصل بقناع ناعم الحواف.
        الصندوق نفسه (النص + الهامش) يُمَوَّه بالكامل 100%، والتدرّج يمتد للخارج فقط بمقدار
        «نعومة الحواف» (px)، فلا يغطي التمويه مساحة أكبر من الكلام ولا تظهر حدود مستطيلة حادة.
        لأحجام النواة الكبيرة يُنفَّذ التمويه على نسخة مصغّرة ثم يُعاد تكبيرها خطياً (نفس النتيجة
        البصرية الناعمة ولكن أسرع بنحو 8-12 مرة لمنع تقطّع الفيديو على المعالج).
        يمكن تصغير/تكبير صندوق التمويه حول مركزه بنسبتين مستقلتين للعرض والارتفاع (100 = دون تغيير)."""
        import numpy as np
        k = cfg.kernel
        st = max(1, min(100, int(getattr(cfg, "blur_strength", 100) or 100)))
        if st < 100:
            k = 3 + int(round((cfg.kernel - 3) * st / 100.0))
            if k % 2 == 0:
                k += 1
            k = max(3, min(k, cfg.kernel if cfg.kernel % 2 == 1 else cfg.kernel - 1))
        soft = max(0, int(getattr(cfg, "edge_soft", 10) or 0))
        glow = max(0.0, min(1.0, float(getattr(cfg, "glow_cut", 60) or 0) / 100.0))
        sigma = max(0.5, soft / 3.0)
        e = int(round(soft / 2.0))              # توسيع القناع الكامل قبل التدرّج
        rad = int(np.ceil(3 * sigma)) + 1 if soft > 0 else 0
        pad = e + rad                           # منطقة العمل حول الصندوق
        fh, fw = frame.shape[:2]
        mask_cache = getattr(self, "_blur_mask_cache", None)
        if mask_cache is None:
            mask_cache = {}
            self._blur_mask_cache = mask_cache
        # تصغير ذكي للأنوية الكبيرة: التمويه القوي لا يحتاج دقة البكسل الكاملة
        if k >= 25:
            ds_pref = 4
        elif k >= 11:
            ds_pref = 2
        else:
            ds_pref = 1
        def _box_scale(attr):
            val = getattr(cfg, attr, None)
            if val is None:
                val = getattr(cfg, "blur_box_scale", 100)  # توافق مع الإعدادات القديمة (نسبة واحدة للاثنين)
            try:
                f = float(val or 100) / 100.0
            except (TypeError, ValueError):
                f = 1.0
            return max(0.1, min(2.0, f))
        box_scale_w = _box_scale("blur_box_scale_w")
        box_scale_h = _box_scale("blur_box_scale_h")
        for (x1, y1, x2, y2) in boxes:
            x1 = float(x1); y1 = float(y1)
            x2 = float(x2); y2 = float(y2)
            if box_scale_w != 1.0 or box_scale_h != 1.0:
                cx = (x1 + x2) * 0.5
                cy = (y1 + y2) * 0.5
                hw = max(1.0, (x2 - x1) * 0.5 * box_scale_w)
                hh = max(1.0, (y2 - y1) * 0.5 * box_scale_h)
                x1, x2 = cx - hw, cx + hw
                y1, y2 = cy - hh, cy + hh
            x1 = max(0, int(round(x1))); y1 = max(0, int(round(y1)))
            x2 = min(fw, int(round(x2))); y2 = min(fh, int(round(y2)))
            if x2 - x1 < 2 or y2 - y1 < 2:
                continue
            X1 = max(0, x1 - pad); Y1 = max(0, y1 - pad)
            X2 = min(fw, x2 + pad); Y2 = min(fh, y2 + pad)
            orig = frame[Y1:Y2, X1:X2]
            mh, mw = orig.shape[:2]
            # اختيار عامل التصغير بحيث تبقى النسخة المصغّرة ذات أبعاد كافية
            ds = ds_pref
            while ds > 1 and (mw // ds < 16 or mh // ds < 16):
                ds //= 2
            if ds > 1:
                sw = max(8, mw // ds)
                sh = max(8, mh // ds)
                work = cv2.resize(orig, (sw, sh), interpolation=cv2.INTER_AREA)
                k_eff = max(3, int(round(k / float(ds))) | 1)
            else:
                work = orig
                k_eff = k
            # النص الفاتح يُذيب بياضه في كل المربع فيظهر مستطيلاً أفتح من الخلفية (يبدو كحافة حادة مهما نعّمناها).
            # نخفف ذلك بخلط الأصل مع خلفية مقدَّرة بالوسيط (الوسيط يتجاهل خطوط الحروف الرفيعة) قبل التمويه.
            if glow > 0:
                km = max(15, min(81, int((y2 - y1) * 0.9) | 1))
                if ds > 1:
                    km_w = max(3, int(round(km / float(ds))) | 1)
                    mn_w = min(work.shape[0], work.shape[1])
                    if km_w >= mn_w:
                        km_w = max(3, (mn_w - 1) | 1)
                    bg = cv2.medianBlur(work, km_w)
                else:
                    mn_w = min(work.shape[0], work.shape[1])
                    km_w = min(km, mn_w if mn_w % 2 == 1 else mn_w - 1)
                    bg = cv2.medianBlur(work, max(3, km_w | 1))
                base_w = cv2.addWeighted(work, 1.0 - glow, bg, glow, 0)
            else:
                base_w = work.copy()
            roi_w = base_w.copy()
            for _ in range(cfg.passes):
                if cfg.blur_type == "medianBlur":
                    mn = min(roi_w.shape[0], roi_w.shape[1])
                    if mn < 3:
                        roi_w = cv2.GaussianBlur(roi_w, (3, 3), 0)
                    else:
                        kk = min(k_eff, mn if mn % 2 == 1 else mn - 1)
                        if kk < 3:
                            kk = 3
                        roi_w = cv2.medianBlur(roi_w, kk)
                else:
                    kk = min(k_eff, (min(roi_w.shape[0], roi_w.shape[1]) * 2) | 1)
                    kk = max(3, kk if kk % 2 == 1 else kk - 1)
                    roi_w = cv2.GaussianBlur(roi_w, (kk, kk), 0)
            roi = cv2.resize(roi_w, (mw, mh), interpolation=cv2.INTER_LINEAR) if ds > 1 else roi_w
            if soft <= 0:
                frame[Y1:Y2, X1:X2] = roi
                continue
            # تدرّج على مرحلتين (أصلي ← تمويه خفيف ← تمويه كامل) كي تبدو الحافة بلورية لا مجرد تلاشٍ
            kl_w = max(3, (k_eff // 4) | 1)
            light_w = cv2.GaussianBlur(base_w, (kl_w, kl_w), 0)
            light = cv2.resize(light_w, (mw, mh), interpolation=cv2.INTER_LINEAR) if ds > 1 else light_w
            key = (mh, mw, x1 - X1, y1 - Y1, x2 - X1, y2 - Y1, soft)
            cached = mask_cache.get(key)
            if cached is None:
                def soft_mask(expand, sg):
                    # مستطيل كامل (1.0) يتلاشى للخارج؛ داخل الصندوق نفسه دائماً 1.0
                    m = np.zeros((mh, mw), np.float32)
                    cv2.rectangle(m, (x1 - X1 - expand, y1 - Y1 - expand),
                                  (x2 - X1 + expand - 1, y2 - Y1 + expand - 1), 1.0, -1)
                    r = int(np.ceil(3 * sg)) + 1
                    m = cv2.GaussianBlur(m, (r * 2 + 1, r * 2 + 1), sg, borderType=cv2.BORDER_REPLICATE)
                    m[y1 - Y1:y2 - Y1, x1 - X1:x2 - X1] = 1.0
                    return m
                m_out = soft_mask(e, sigma)
                m_in = soft_mask(int(round(soft / 4.0)), max(0.5, sigma / 2.0))
                if len(mask_cache) >= 24:
                    mask_cache.clear()
                cached = (m_out, m_in)
                mask_cache[key] = cached
            else:
                m_out, m_in = cached
            mid = cv2.blendLinear(light, orig, m_out, 1.0 - m_out)
            frame[Y1:Y2, X1:X2] = cv2.blendLinear(roi, mid, m_in, 1.0 - m_in)
        return frame

    def _delay_of(self, cfg):
        """مدة تأخير البث الفعلية (ثانية) في الوضعين: التقاط حي أو ملف.
        في وضع الملف تعمل كمخزن jitter: تُنتج الإطارات قبل موعد إرسالها فتمتص أي هفوة
        في OCR/التمويه دون أن تتوقف نبضات الفيديو (وبالتالي الصوت)."""
        return max(0.0, float(getattr(cfg, "delay_sec", 0.0) or 0.0))

    def _audio_offset(self, cfg):
        """إزاحة طوابع الصوت = تأخير الصورة + الضبط اليدوي (ms).
        للالتقاط الحي فقط: في وضع الملف يُشبك ffmpeg الصوت مع الفيديو تلقائياً
        حسب الطوابع، فلا نزيح الصوت وإلا انفصل عن الصورة بمقدار التأخير."""
        if cfg.mode != self.MODE_CAPTURE:
            return 0.0
        return self._delay_of(cfg) + float(getattr(cfg, "av_trim_ms", 0.0) or 0.0) / 1000.0

    def _ffmpeg_cmd(self, cfg, w, h, fps, has_audio, split=None,
                    ov_now=None, ov_next=None, ov_dur=None):
        s = cfg.s
        cmd = [cfg.ffmpeg, "-hide_banner"]
        # طابور أكبر للأنبوب: الافتراضي (8 رسائل) يمتلئ عند أي تأخّر بسيط فيتقطّع الصوت
        tq512 = ["-thread_queue_size", "512"] if ffmpeg_input_tq(cfg.ffmpeg) else []
        tq4096 = ["-thread_queue_size", "4096"] if ffmpeg_input_tq(cfg.ffmpeg) else []
        cmd += tq512
        if cfg.mode == self.MODE_CAPTURE:
            # طوابع زمنية بساعة الحائط للبث المباشر من كرت الالتقاط (تبقى متزامنة مع الصوت)
            cmd += ["-use_wallclock_as_timestamps", "1"]
        cmd += ["-f", "rawvideo", "-pix_fmt", "yuv420p", "-video_size", f"{w}x{h}",
                "-framerate", f"{fps:g}", "-i", "pipe:0"]
        audio_map = []
        audio_on = False
        a_mode = getattr(cfg, "audio_sync", AUDIO_SYNC_MODES[0])
        wc_a = [] if a_mode == AUDIO_SYNC_MODES[1] else ["-use_wallclock_as_timestamps", "1"]
        # الصورة تُؤخَّر في بايثون (طابور زمني) فنزيح طوابع الصوت بنفس المدة ليبقى التطابق ثابتاً
        a_off = self._audio_offset(cfg)
        ia = ["-itsoffset", f"{a_off:.3f}"] if abs(a_off) > 0.0005 else []
        if not s.noaudio and not split:
            if cfg.mode == self.MODE_FILE:
                if has_audio:
                    cmd += ["-i", cfg.file]
                    audio_map = ["-map", "1:a:0?"]
                    audio_on = True
            elif cfg.adev:
                if IS_WIN:
                    cmd += ia + ["-f", "dshow"] + tq4096 + wc_a + [
                            "-rtbufsize", "256M", "-audio_buffer_size", "250", "-i", f"audio={cfg.adev}"]
                    audio_map = ["-map", "1:a:0?"]
                    audio_on = True
                elif sys.platform.startswith("linux"):
                    cmd += ia + ["-f", "pulse"] + tq4096 + wc_a + ["-i", cfg.adev]
                    audio_map = ["-map", "1:a:0?"]
                    audio_on = True
        vf = build_vf(s, with_fps=True)
        # تعديلات الفيديو (لوجو/بيانات العرض/إعلان): اللوجو إدخال إضافي بعد مدخل الصوت إن وُجد
        graph, logo_path = self._build_overlay(vf, ov_now, ov_next, ov_dur,
                                               logo_index=(2 if audio_on else 1))
        if logo_path:
            cmd += ["-i", logo_path]
        if graph:
            cmd += ["-filter_complex", graph, "-map", "[vout]"]
        else:
            cmd += ["-map", "0:v:0"]
        cmd += audio_map
        if (not graph) and vf:
            cmd += ["-vf", vf]
        if split:
            # cfr مع الطوابع المطلقة يُسقط كل الإطارات (تم اختباره) ← نستبدله بـ passthrough
            va, i = [], 0
            while i < len(s.vargs):
                if s.vargs[i] in ("-fps_mode", "-vsync") and i + 1 < len(s.vargs) and s.vargs[i + 1] == "cfr":
                    i += 2
                    continue
                va.append(s.vargs[i])
                i += 1
            cmd += va + [ffmpeg_cfr_args(cfg.ffmpeg)[0], "passthrough"]
        else:
            cmd += s.vargs
        if audio_on:
            # تصحيح انجراف/فجوات الصوت بسلاسة بدل القطع المسموع
            if a_mode == AUDIO_SYNC_MODES[0]:
                cmd += ["-af", "aresample=async=100"]
            elif a_mode == AUDIO_SYNC_MODES[1]:
                cmd += ["-af", "aresample=async=1"]
            cmd += s.aargs
        else:
            cmd += ["-an"]
        # الصوت يسبق الصورة بمدة التأخير داخل الدمج ← طابور أكبر كي لا يُسقط ffmpeg حزماً
        cmd += ["-max_muxing_queue_size", "8192" if self._delay_of(cfg) > 0 else "1024"]
        cmd += cfg.extra
        if split:
            cmd += ["-copyts", "-output_ts_offset", str(-split["t0"]), "-f", "mpegts",
                    f"udp://127.0.0.1:{split['pv']}?pkt_size=1316"]
        else:
            cmd += ["-f", "mpegts", s.url]
        return cmd

    # ---------------- الصوت المنفصل: صوت ← UDP محلي، فيديو ← UDP محلي، دمج (copy) ← الوجهة ----------------
    def _aux_log(self, p, tag):
        try:
            for line in io.TextIOWrapper(p.stderr, encoding="utf-8", errors="replace"):
                line = line.strip()
                # تحذيرات متوقعة عند انضمام الدمج لمنتصف بث الفيديو قبل أول إطار مفتاحي
                if not line or any(k in line for k in ("non-existing PPS", "decode_slice_header", "no frame!",
                                                         "Last message repeated", "co located POCs")):
                    continue
                self.q.put(("log", f"[{tag}] {line}"))
        except (OSError, ValueError):
            pass

    def _stop_extras(self):
        for xp in list(self.extra_procs):
            self._term(xp)
        for xp in list(self.extra_procs):
            try:
                xp.wait(timeout=3)
            except Exception:  # noqa
                pass
        self.extra_procs = []

    def _split_audio_input(self, cfg, tq):
        """معاملات مدخل الصوت (جهاز الالتقاط) أو None إن لم يُدعم."""
        wc = ["-use_wallclock_as_timestamps", "1"]
        if IS_WIN:
            return ["-f", "dshow"] + tq + wc + ["-rtbufsize", "256M", "-audio_buffer_size", "250",
                                              "-i", f"audio={cfg.adev}"]
        if sys.platform.startswith("linux"):
            return ["-f", "pulse"] + tq + wc + ["-i", cfg.adev]
        return None

    def _start_split_audio(self, cfg):
        """يشغّل عملية الدمج ثم عملية الصوت. يعيد معلومات المنافذ أو None عند الفشل."""
        s = cfg.s
        tq = ffmpeg_input_tq(cfg.ffmpeg)
        tq4096 = ["-thread_queue_size", "4096"] if tq else []
        tq2048 = ["-thread_queue_size", "2048"] if tq else []
        ain = self._split_audio_input(cfg, tq4096)
        if ain is None:
            self.q.put(("log", "الصوت المنفصل غير مدعوم على هذا النظام؛ سيُستخدم الوضع العادي"))
            return None
        pa, pv, t0 = free_udp_port(), free_udp_port(), int(time.time())
        while pv == pa:
            pv = free_udp_port()

        def uin(port):
            return (tq2048 + ["-probesize", "500000", "-analyzeduration", "1000000", "-i",
                              f"udp://127.0.0.1:{port}?fifo_size=100000&overrun_nonfatal=1&buffer_size=4000000"])

        quiet = ["-hide_banner", "-nostats", "-loglevel", "warning"]
        mcmd = ([cfg.ffmpeg] + quiet + ["-copyts"] + uin(pa) + uin(pv) +
                ["-map", "1:v:0", "-map", "0:a:0", "-c", "copy", "-max_interleave_delta", "0",
                 "-f", "mpegts", s.url])
        acmd = ([cfg.ffmpeg] + quiet + ain + ["-vn"] + s.aargs +
                ["-copyts", "-output_ts_offset", f"{-t0 + self._audio_offset(cfg):.3f}", "-f", "mpegts",
                 f"udp://127.0.0.1:{pa}?pkt_size=1316"])
        self.q.put(("log", "صوت منفصل: [دمج] $ " + fmt_cmd(mcmd)))
        self.q.put(("log", "صوت منفصل: [صوت] $ " + fmt_cmd(acmd)))
        started = []
        try:
            for tag, c in (("دمج", mcmd), ("صوت", acmd)):
                xp = subprocess.Popen(c, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.PIPE, creationflags=PROC_FLAGS)
                started.append(xp)
                self.extra_procs.append(xp)
                threading.Thread(target=self._aux_log, args=(xp, tag), daemon=True).start()
                time.sleep(0.4)
        except OSError as e:
            self.q.put(("log", f"تعذر تشغيل عمليات الصوت المنفصل: {e}"))
            self._stop_extras()
            return None
        return {"pa": pa, "pv": pv, "t0": t0}

    def _ff_log(self, p):
        try:
            for line in io.TextIOWrapper(p.stderr, encoding="utf-8", errors="replace"):
                line = line.strip()
                if not line:
                    continue
                if line.startswith("frame=") or line.startswith("size="):
                    self.q.put(("stat", line))
                else:
                    self.q.put(("log", line))
        except (OSError, ValueError):
            pass

    @staticmethod
    def _pipe_size(cfg, w, h):
        """حجم الإطار المرسل إلى ffmpeg: نصغّر في بايثون (INTER_AREA) إلى دقة البث إن كانت أصغر،
        فينخفض حجم الأنبوب وحمل ffmpeg كثيراً (1080p -> 720p = أقل من نصف البيانات)."""
        res = getattr(cfg.s, "res", None)
        if not res:
            return w, h
        tw, th = res
        if tw * th >= w * h:
            return w, h
        if cfg.s.keep_aspect:
            sc = min(tw / float(w), th / float(h))
            if sc >= 1.0:
                return w, h
            return max(2, int(w * sc) // 2 * 2), max(2, int(h * sc) // 2 * 2)
        return tw, th

    @staticmethod
    def _pipe_writer(p, wq, werr, stop_ev=None):
        """خيط مستقل لكتابة الإطارات إلى ffmpeg: بطء ffmpeg/الشبكة لا يوقف الحلقة الرئيسية.
        كل عنصر = (موعد_الإطلاق بساعة monotonic أو 0، البايتات). الإطار يُحجَز حتى موعده فيصل إلى
        ffmpeg بإيقاع منتظم تماماً (مخزن تأخير/jitter buffer)، وأي تأخّر لحظي في OCR/التمويه يُمتصّ."""
        mono = time.monotonic
        try:
            while True:
                item = wq.get()
                if item is None:
                    break
                due, payload = item
                if due:
                    while True:
                        wait = due - mono()
                        if wait <= 0:
                            break
                        if stop_ev is not None and stop_ev.is_set():
                            return
                        time.sleep(min(wait, 0.05))
                p.stdin.write(payload)
                p.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            werr.set()

    def _run_source(self, cfg, reader, cv2):
        """يفتح المصدر (جهاز/ملف)، يعالج الإطارات، ويرسلها إلى ffmpeg عبر pipe:0.

        البنية (لمنع التهنيج وتقطيع الصوت):
          خيط التقاط (أحدث إطار فقط)  ->  حلقة رئيسية بإيقاع ثابت (تتبّع + تمويه)  ->  طابور  ->  خيط كتابة إلى ffmpeg
                                                 ^ نتائج OCR من خيط OCR خلفي مستقل
        الحلقة الرئيسية لا تنتظر الجهاز ولا ffmpeg ولا OCR أبداً، فيصل الفيديو إلى ffmpeg بمعدل ثابت."""
        cap = self._open_capture(cv2, cfg)
        if cap is None:
            self.q.put(("log", f"تعذر فتح المصدر: {os.path.basename(cfg.file) if cfg.mode == self.MODE_FILE else 'الجهاز #' + str(cfg.device)}"))
            return -1
        _win_timer(True)
        grab_stop = threading.Event()
        grabber = None
        try:
            ok, frame = cap.read()
            tries = 0
            while (not ok or frame is None) and tries < 10 and not self.stop_event.is_set():
                tries += 1
                time.sleep(0.2)
                ok, frame = cap.read()
            if not ok or frame is None:
                self.q.put(("log", "تعذر قراءة أول إطار من المصدر"))
                return -1

            h, w = frame.shape[:2]
            use_grab = cfg.mode == self.MODE_CAPTURE
            fps = self._source_fps(cap, cv2, cfg)
            # لا نرسل أكثر من فريمات البث المطلوبة (أخف على الأنبوب والمعالج): من الجهاز نأخذ
            # الأحدث، وفي الملف نتخطّى فريمات المصدر الزائدة بـ grab (بلا فك ترميز) كي لا يتأخر
            # الإرسال عن الزمن الحقيقي فيتقطّع الصوت (50fps مصدر ← 25fps بث)
            pipe_fps = fps
            if getattr(cfg.s, "fps", None):
                pipe_fps = min(fps, float(cfg.s.fps))
            src_step = (fps / pipe_fps) if (not use_grab and pipe_fps > 0 and fps > pipe_fps) else 1.0
            ow, oh = self._pipe_size(cfg, w, h)
            ow -= ow % 2  # yuv420p يحتاج أبعاداً زوجية
            oh -= oh % 2
            has_audio = False
            ov_now = f"جهاز التقاط #{cfg.device}"
            ov_dur = None
            if cfg.mode == self.MODE_FILE:
                dur, has_v, has_a = probe_info(cfg.ffmpeg, cfg.file)
                has_audio = bool(has_a)
                ov_now = os.path.basename(cfg.file)
                ov_dur = dur if dur and dur > 0 else None
                send_info = (f"، إرسال {ow}x{oh} @ {pipe_fps:g} fps"
                             if ((ow, oh) != (w, h) or src_step > 1.0) else "")
                self.q.put(("log", f"ملف التجربة: {os.path.basename(cfg.file)}  ({w}x{h} @ {fps:g} fps{send_info})  "
                                   f"OCR كل {cfg.ocr_every} إطار  |  سرعة طبيعية: "
                                   f"{'نعم (ألغِ التحديد لأقصى سرعة)' if cfg.file_realtime else 'لا (أقصى سرعة)'}"))
            else:
                self.q.put(("log", f"جهاز الالتقاط #{cfg.device}: {w}x{h} @ {fps:g} fps "
                                   f"(إرسال {pipe_fps:g} fps"
                                   f"{'، تصغير إلى ' + str(ow) + 'x' + str(oh) if (ow, oh) != (w, h) else ''})  "
                                   f"OCR كل {cfg.ocr_every} إطار  |  بقاء التمويه {cfg.hold_sec:g}ث"))

            # OCR أولي متزامن على أول إطار حتى يبدأ البث مشوّشاً من أول لحظة (يُتخطّى تماماً إذا كان التشويش متوقفاً)
            ocr_on = cfg.ocr_flag.is_set() if getattr(cfg, "ocr_flag", None) is not None else True
            t0 = time.monotonic()
            if ocr_on and reader is not None:
                self.q.put(("log", "OCR أولي على أول إطار... (على المعالج قد يستغرق ثانية)"))
                details = self._detect_details(cv2, reader, cfg, frame)
                first_ms = (time.monotonic() - t0) * 1000.0
                tracks0 = self._build_tracks(cv2, frame, details, hit=0, cfg=cfg, confirm=True)
                texts0 = [t["text"] for t in tracks0]
                if tracks0:
                    self.q.put(("log", f"OCR أولي ({first_ms:.0f}ms): تشويش {len(texts0)} نص ← {', '.join(texts0[:6])}"))
                else:
                    self.q.put(("log", f"OCR أولي ({first_ms:.0f}ms): لا توجد نصوص مطابقة حالياً"))
            else:
                tracks0 = []
                texts0 = []
                first_ms = 0.0

            if cfg.mode == self.MODE_CAPTURE and not cfg.s.noaudio and not cfg.adev:
                self.q.put(("log", "تنبيه: خانة «جهاز الصوت» فارغة، لذلك سيُبث الفيديو بدون صوت. "
                                   "اضغط «عرض أجهزة الصوت» وانسخ اسم جهاز الكبتشر."))
            split = None
            if getattr(cfg, "split_audio", False) and not cfg.s.noaudio:
                if cfg.mode == self.MODE_CAPTURE and cfg.adev:
                    split = self._start_split_audio(cfg)
                elif cfg.mode == self.MODE_FILE:
                    self.q.put(("log", "الصوت المنفصل خاص بالالتقاط المباشر؛ في وضع الملف يقرأ ffmpeg الصوت من الملف مباشرة"))
                else:
                    self.q.put(("log", "الصوت المنفصل متاح فقط مع جهاز التقاط وجهاز صوت محدد"))
            cmd = self._ffmpeg_cmd(cfg, ow, oh, pipe_fps, has_audio, split,
                                   ov_now, None, ov_dur)
            self.q.put(("log", "$ " + fmt_cmd(cmd)))
            try:
                p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.PIPE, creationflags=PROC_FLAGS)
            except OSError as e:
                self.q.put(("log", f"تعذر تشغيل ffmpeg: {e}"))
                return -1
            self.proc = p
            threading.Thread(target=self._ff_log, args=(p,), daemon=True).start()
            if self.stop_event.is_set():
                self._term(p)

            # خيط كتابة مستقل إلى ffmpeg: طابور قصير (~نصف ثانية) أو بطول التأخير + ثانية عند تفعيله
            delay_s = self._delay_of(cfg)
            if cfg.mode == self.MODE_FILE and not cfg.file_realtime:
                delay_s = 0.0  # أقصى سرعة: لا معنى لمخزن تأخير زمني
            wq = queue.Queue(maxsize=max(4, int(pipe_fps * (delay_s + 0.5)) + 2))
            if delay_s > 0:
                mb = ow * oh * 1.5 * pipe_fps * delay_s / 1048576.0
                self.q.put(("log", f"تأخير البث {delay_s:g}ث: الصورة والصوت يتأخران معاً "
                                   f"(ذاكرة المخزن ≈ {mb:.0f}MB، ضبط الصوت {getattr(cfg, 'av_trim_ms', 0):g}ms)"))
            werr = threading.Event()
            wth = threading.Thread(target=self._pipe_writer, args=(p, wq, werr, self.stop_event), daemon=True)
            wth.start()

            # خيط التقاط الجهاز (أحدث إطار فقط)
            if use_grab:
                grabber = _FrameGrabber(cap, grab_stop, self.stop_event)
                grabber.seed(frame)
                grabber.start()

            # حالة مشتركة بين الحلقة الرئيسية وخيط OCR الخلفي
            st = {"matched": texts0, "pending": None, "busy": False, "incoming": None,
                  "jobs": 0, "ocr_ms": first_ms, "period": 0.0, "ocr_w": 0, "load_failed": False}
            lock = threading.Lock()
            ocr_evt = threading.Event()
            ocr_stop = threading.Event()
            ocr_thread = threading.Thread(target=self._ocr_worker,
                                          args=(cv2, reader, cfg, st, lock, ocr_evt, ocr_stop),
                                          daemon=True)
            ocr_thread.start()

            tracks = list(tracks0)  # مناطق التمويه الحية (تُتتبَّع إطاراً بإطار وتنتهي بعد مدة الاحتفاظ)
            cur = frame
            prev_ocr_on = ocr_on
            last_seq = 1
            frame_idx = 0
            last_submit = 0
            cached_boxes = []
            verify_saved = 0
            last_det_log = 0.0
            last_slow_warn = 0.0
            last_jobs = 0
            last_matched = list(texts0)
            dropped = 0
            uniq = 0
            acc = [0.0, 0.0, 0.0, 0.0]
            pc = time.perf_counter
            period = 1.0 / pipe_fps if pipe_fps > 0 else 0.04
            paced = use_grab or (cfg.mode == self.MODE_FILE and cfg.file_realtime)
            skip_acc = 0.0
            natural_eof = False
            next_t = time.monotonic()
            loop_t0 = time.monotonic()
            aux_chk = 0.0
            aux_dead = False
            source_name = os.path.basename(cfg.file) if cfg.mode == self.MODE_FILE else f"جهاز #{cfg.device}"
            # مناطق التمويه الثابتة (المختارة من نافذة مناطق التجاهل/التمويه): مربعات بإحداثيات
            # نسبية تُحوَّل لإحداثيات المصدر وتُموَّه في كل إطار بدون انتظار OCR أو اكتشاف نص
            manual_boxes = []
            for r in (getattr(cfg, "blur_regions", None) or []):
                try:
                    mx1 = int(round(min(float(r[0]), float(r[2])) * w))
                    my1 = int(round(min(float(r[1]), float(r[3])) * h))
                    mx2 = int(round(max(float(r[0]), float(r[2])) * w))
                    my2 = int(round(max(float(r[1]), float(r[3])) * h))
                except Exception:  # noqa
                    continue
                mx1, mx2 = max(0, min(w, mx1)), max(0, min(w, mx2))
                my1, my2 = max(0, min(h, my1)), max(0, min(h, my2))
                if mx2 - mx1 >= 2 and my2 - my1 >= 2:
                    manual_boxes.append((mx1, my1, mx2, my2))
            if manual_boxes:
                self.q.put(("log", f"مناطق تمويه ثابتة: {len(manual_boxes)} مربع (تُموَّه في كل الإطارات بدون OCR)"))

            while not self.stop_event.is_set():
                if werr.is_set():
                    if not self.stop_event.is_set():
                        self.q.put(("log", "توقفت عملية ffmpeg (انقطع الأنبوب)"))
                    break
                if split and time.monotonic() - aux_chk > 1.0:
                    aux_chk = time.monotonic()
                    if any(xp.poll() is not None for xp in self.extra_procs):
                        self.q.put(("log", "توقفت عملية الصوت/الدمج؛ سيُعاد تشغيل المصدر"))
                        aux_dead = True
                        break
                _t0 = pc()
                new_frame = True
                if frame_idx == 0:
                    f = frame
                elif use_grab:
                    g, seq = grabber.latest()
                    if grabber.dead:
                        self.q.put(("log", "انقطع التقاط الإطارات من الجهاز"))
                        break
                    new_frame = seq != last_seq
                    last_seq = seq
                    f = g if g is not None else cur
                else:
                    ok = True
                    if src_step > 1.0001:
                        # تخطّي فريمات المصدر الواقعة بين إطاري البث (متوسط دقيق حتى للنِسب غير الصحيحة)
                        skip_acc += src_step - 1.0
                        ns = int(skip_acc)
                        skip_acc -= ns
                        for _ in range(ns):
                            if not cap.grab():
                                ok = False
                                break
                    if ok:
                        ok, f = cap.read()
                    if not ok or f is None:
                        natural_eof = True
                        break  # نهاية الملف
                if f.shape[1] != w or f.shape[0] != h:
                    self.q.put(("log", f"تغيرت أبعاد الإطار ({f.shape[1]}x{f.shape[0]})؛ إعادة التشغيل"))
                    break
                cur = f
                if new_frame:
                    uniq += 1
                _t1 = pc()

                # جدولة OCR في الخلفية: كلما انتهى العامل وكان مرّ ما لا يقل عن N إطارات
                with lock:
                    ocr_on = cfg.ocr_flag.is_set() if getattr(cfg, "ocr_flag", None) is not None else True
                    if ocr_on and not prev_ocr_on:
                        st["load_failed"] = False  # إعادة المحاولة عند إعادة التشغيل من الزر
                    if (ocr_on and not st.get("load_failed") and frame_idx > 0
                            and st["pending"] is None and not st["busy"]
                            and frame_idx - last_submit >= cfg.ocr_every):
                        st["pending"] = f.copy()
                        st["trig_frame"] = frame_idx
                        last_submit = frame_idx
                        ocr_evt.set()
                    incoming = st["incoming"]
                    st["incoming"] = None
                    jobs_now = st["jobs"]
                    ocr_ms = st["ocr_ms"]
                    ocr_period = st.get("period", 0.0)
                    ocr_w = st.get("ocr_w", 0)

                prev_ocr_on = ocr_on
                if not ocr_on:
                    # OCR متوقف: لا نتائج جديدة ولا تمويه تلقائي متبقٍّ ولا إطارات معلّقة (توفير للموارد)؛ فقط المناطق الثابتة
                    incoming = None
                    with lock:
                        st["pending"] = None
                    if tracks:
                        tracks = []
                if incoming is not None:
                    # كل اكتشاف جديد (في نفس المنطقة أو منطقة جديدة) يُعيد عدّ مدة الاحتفاظ من الصفر
                    tracks = self._merge_tracks(tracks, incoming, frame_idx, cfg)
                # مدة الاحتفاظ الفعلية: على المعالج/OCR البطيء يجب أن تتسع لفترة كافية بين
                # قراءتين متتاليتين حتى لا ينقضي التمويه قبل وصول النتيجة التالية
                hold_eff = cfg.hold_sec
                if cfg.hold_sec > 0 and ocr_period > 0 and 2.5 * ocr_period > cfg.hold_sec:
                    hold_eff = min(cfg.hold_sec + 3.0, 2.5 * ocr_period)
                    now = time.monotonic()
                    if now - last_slow_warn > 10.0:
                        last_slow_warn = now
                        self.q.put(("log", f"OCR بطيء (نتيجة كل {ocr_period:.1f}ث): مُدّت مدة بقاء التمويه "
                                           f"تلقائياً إلى {hold_eff:.1f}ث حتى لا ينقطع. لزيادة السرعة قلّل "
                                           f"«أقصى عرض للـ OCR» أو فعّل GPU" +
                                           ("" if cfg.gpu else " (يعمل الآن على المعالج)")))
                hf_now = int(round(hold_eff * pipe_fps))
                if tracks:
                    tracks = [t for t in tracks if frame_idx - t["hit"] <= hf_now]

                if jobs_now != last_jobs:
                    last_jobs = jobs_now
                    now = time.monotonic()
                    # السجل يعرض ما يُموَّه فعلاً (المؤكد ثباته) لا مجرد نصوص رآها OCR
                    cur_texts = [t["text"] for t in tracks if t.get("ok", True)]
                    if cur_texts != last_matched or (cur_texts and now - last_det_log > 3.0):
                        if cur_texts:
                            self.q.put(("log", f"OCR ({ocr_ms:.0f}ms): تشويش {len(cur_texts)} نص ← {', '.join(cur_texts[:6])}"))
                        else:
                            self.q.put(("log", f"OCR ({ocr_ms:.0f}ms): لا نصوص مطابقة حالياً"
                                               f"{' (المناطق السابقة محتفَظ بها حتى تنتهي مدتها)' if tracks else ''}"))
                        last_det_log = now
                    last_matched = list(cur_texts)

                active = [t for t in tracks if t.get("ok", True)]  # غير المؤكد (نص متحرك) لا يُموَّه
                if active:
                    if new_frame or incoming is not None:
                        cached_boxes = self._track_boxes(cv2, f, active, cfg)
                    boxes = cached_boxes
                else:
                    cached_boxes = []
                    boxes = []
                if manual_boxes:
                    # مربعات التمويه الثابتة تُضاف دائماً (حتى لو لم يكتشف OCR شيئاً)
                    boxes = list(boxes) + manual_boxes

                _t2 = pc()
                out = f
                if boxes:
                    before = f.copy() if (cfg.save_verify and verify_saved < 3) else None
                    out = self._apply_blur(cv2, cfg, f.copy(), boxes)
                    if before is not None:
                        verify_saved += 1
                        base = app_dir()
                        bpath = os.path.join(base, f"censor_verify_{verify_saved}_before.jpg")
                        apath = os.path.join(base, f"censor_verify_{verify_saved}_after.jpg")
                        try:
                            cv2.imwrite(bpath, before)
                            cv2.imwrite(apath, out)
                            self.q.put(("log", f"حفظ صورة تحقق ({verify_saved}): {apath}"))
                        except Exception as e:  # noqa
                            self.q.put(("log", f"تعذر حفظ صورة التحقق: {e}"))
                if (ow, oh) != (w, h):
                    out = cv2.resize(out, (ow, oh), interpolation=cv2.INTER_LINEAR)
                # إرسال yuv420p بدل bgr24: نصف حجم الأنبوب وبدون تحويل داخل ffmpeg
                out = cv2.cvtColor(out, cv2.COLOR_BGR2YUV_I420)
                if not out.flags["C_CONTIGUOUS"]:
                    out = out.copy()
                payload = out.tobytes()
                _t3 = pc()

                # موعد إطلاق الإطار نحو ffmpeg: لحظة الجدولة المنتظمة + التأخير (0 = فوراً)
                item = ((next_t if paced else time.monotonic()) + delay_s, payload) if delay_s > 0 else (0.0, payload)
                if use_grab:
                    # بث مباشر: لا ننتظر ffmpeg أبداً؛ عند الازدحام نُسقط أقدم إطار بدل تجميد الالتقاط
                    try:
                        wq.put_nowait(item)
                    except queue.Full:
                        try:
                            wq.get_nowait()
                        except queue.Empty:
                            pass
                        dropped += 1
                        try:
                            wq.put_nowait(item)
                        except queue.Full:
                            pass
                else:
                    # ملف: نحافظ على كل الإطارات (ننتظر ffmpeg عند الازدحام)
                    while not self.stop_event.is_set() and not werr.is_set():
                        try:
                            wq.put(item, timeout=0.2)
                            break
                        except queue.Full:
                            continue

                _t4 = pc()
                acc[0] += _t1 - _t0
                acc[1] += _t2 - _t1
                acc[2] += _t3 - _t2
                acc[3] += _t4 - _t3
                frame_idx += 1
                if frame_idx % 25 == 0:
                    el = max(1e-6, time.monotonic() - loop_t0)
                    stage = f"قراءة {acc[0] * 40:.0f} | OCR/تتبّع {acc[1] * 40:.0f} | تمويه {acc[2] * 40:.0f} | كتابة {acc[3] * 40:.0f} ms"
                    acc = [0.0, 0.0, 0.0, 0.0]
                    ocr_txt = f"OCR {ocr_ms:.0f}ms"
                    if ocr_w:
                        ocr_txt += f" @{ocr_w}px"
                    if ocr_period > 0:
                        ocr_txt += f" كل {ocr_period:.1f}ث"
                    self.q.put(("now", f"{source_name} | إطار {frame_idx} | صناديق: {len(boxes)} | "
                                       f"{ocr_txt} | {frame_idx / el:.1f} fps (فريد {uniq / el:.1f}) | {stage}"
                                       f"{' | أُسقط ' + str(dropped) if dropped else ''}"))

                if paced:
                    next_t += period
                    delay = next_t - time.monotonic()
                    if delay > 0:
                        if self.stop_event.wait(delay):
                            break
                    elif delay < -max(delay_s, 5 * period):
                        # تأخرنا أكثر من كامل المخزن: نعيد ضبط الإيقاع. أما التأخيرات الأقصر فيمتصّها
                        # مخزن التأخير (next_t يبقى على الجدول الأصلي فنلحق بسرعة دون انزياح دائم)
                        next_t = time.monotonic()

            if dropped:
                self.q.put(("log", f"تنبيه: أُسقط {dropped} إطار لأن ffmpeg/الشبكة كانت أبطأ من البث"))
            ocr_stop.set()
            ocr_evt.set()
            ocr_thread.join(timeout=0.3)
            if delay_s > 0 and not natural_eof:
                # لا ننتظر مواعيد الإطارات المحجوزة عند الإيقاف/الانقطاع
                try:
                    while True:
                        wq.get_nowait()
                except queue.Empty:
                    pass
            # عند نهاية الملف الطبيعية ننتظر إرسال الإطارات المؤجلة في المخزن قبل إغلاق الأنبوب
            deadline = time.monotonic() + delay_s + 5.0
            while True:
                try:
                    wq.put(None, timeout=0.1)
                    break
                except queue.Full:
                    if self.stop_event.is_set() or werr.is_set() or time.monotonic() > deadline:
                        try:
                            while True:
                                wq.get_nowait()
                        except queue.Empty:
                            pass
                        try:
                            wq.put_nowait(None)
                        except queue.Full:
                            pass
                        break
            wth.join(timeout=max(3.0, delay_s + 2.0) if natural_eof else 3.0)
            if wth.is_alive():
                self._term(p)  # الكاتب عالق على أنبوب ممتلئ: إنهاء ffmpeg يحرّره
                wth.join(timeout=2)
            try:
                p.stdin.close()
            except (OSError, ValueError):
                pass
            if self.stop_event.is_set() and p.poll() is None:
                self._term(p)
            try:
                rc = p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._term(p)
                try:
                    rc = p.wait(timeout=3)
                except Exception:  # noqa
                    rc = -1
            self.proc = None
            self._stop_extras()
            return -1 if aux_dead else rc
        finally:
            self._stop_extras()
            self._cleanup_overlay_tmp()
            grab_stop.set()
            if grabber is not None:
                grabber.join(timeout=1.5)
            try:
                cap.release()
            except Exception:  # noqa
                pass
            _win_timer(False)

    def run_job(self, cfg):
        try:
            import cv2
        except ImportError as e:
            self.q.put(("log", f"مكتبة ناقصة: {e}\nثبّت المتطلبات بالأمر: pip install opencv-python easyocr"))
            return
        ocr_on = cfg.ocr_flag.is_set() if getattr(cfg, "ocr_flag", None) is not None else True
        reader = None
        cfg.ocr_lock = threading.Lock()
        if ocr_on:
            try:
                import easyocr
            except ImportError as e:
                self.q.put(("log", f"مكتبة ناقصة: {e}\nثبّت المتطلبات بالأمر: pip install opencv-python easyocr"))
                return
            try:
                reader, ocr_lock = self._make_reader(easyocr, cfg)
            except Exception as e:  # noqa
                self.q.put(("log", f"تعذر تحميل EasyOCR: {e}"))
                return
            cfg.ocr_lock = ocr_lock
        else:
            self.q.put(("log", "التشويش/OCR متوقف: بدء البث بدون تحميل EasyOCR (استهلاك موارد أقل). "
                               "يمكن تشغيل التشويش أثناء البث من زر «تشغيل التشويش (OCR)»."))
        if cfg.target_mode == self.TARGET_RANDOM:
            goal = f"كود عشوائي (a-z / A-Z) بطول {cfg.code_min}-{cfg.code_max}"
        elif cfg.target_mode == self.TARGET_RANDOM_MIX:
            goal = f"كود عشوائي (حروف وأرقام ورموز @!#$%) بطول {cfg.code_min}-{cfg.code_max}"
        elif cfg.patterns:
            goal = "أنماط: " + ", ".join(rx.pattern for rx in cfg.patterns)
        else:
            goal = "كل النصوص المكتشفة"
        n_ign = len(getattr(cfg, "ignore_regions", None) or [])
        n_blur = len(getattr(cfg, "blur_regions", None) or [])
        if ocr_on:
            self.q.put(("log", f"EasyOCR جاهز (لغات: {', '.join(cfg.langs)}) | الهدف: {goal} "
                               f"| التمويه: {cfg.blur_type} kernel={cfg.kernel} x{cfg.passes} | هامش={cfg.margin}px "
                               f"| نعومة الحواف={getattr(cfg, 'edge_soft', '-')}px | تخفيف التوهج={getattr(cfg, 'glow_cut', '-')}% "
                               f"| OCR كل {cfg.ocr_every} إطار حتى عرض {cfg.ocr_max_w}px"
                               + (f" | مناطق تجاهل: {n_ign}" if n_ign else "")
                               + (f" | مناطق تمويه ثابتة: {n_blur}" if n_blur else "")))
        else:
            self.q.put(("log", "وضع التشغيل: بدون OCR/تشويش تلقائي"
                               + (f" | مناطق تمويه ثابتة: {n_blur}" if n_blur else "")
                               + " | يمكن تشغيله أثناء البث من الزر"))

        fails = 0
        while not self.stop_event.is_set():
            if cfg.mode == self.MODE_FILE:
                self.q.put(("now", os.path.basename(cfg.file)))
                rc = self._run_source(cfg, reader, cv2)
                if self.stop_event.is_set():
                    break
                if rc != 0:
                    self.q.put(("log", f"انتهى/فشل المصدر (الكود {rc})"))
                    fails += 1
                    if fails >= 3:
                        self.q.put(("log", "توقف تشغيل ملف التجربة بعد 3 محاولات فاشلة"))
                        break
                    if self.stop_event.wait(1.0):
                        break
                    continue
                fails = 0
                if not cfg.file_loop:
                    break
                self.q.put(("log", "إعادة تشغيل ملف التجربة..."))
                if self.stop_event.wait(0.5):
                    break
            else:
                self.q.put(("now", f"جهاز التقاط #{cfg.device}"))
                rc = self._run_source(cfg, reader, cv2)
                if self.stop_event.is_set():
                    break
                self.q.put(("log", f"توقف التقاط الجهاز (الكود {rc})؛ إعادة المحاولة بعد ثانيتين..."))
                if self.stop_event.wait(2.0):
                    break


# ----------------------------------------------------------------------------
# مدير القنوات: صف علوي (قائمة منسدلة + إضافة/حذف) ثم لوحة القناة المختارة
# ----------------------------------------------------------------------------
class ChannelManager(PFrame):
    def __init__(self, master, app, cls):
        super().__init__(master, fg_color=BG, corner_radius=0)
        self.app = app
        self.cls = cls
        self.items = []
        self.names = []
        self.current = None
        self.counter = 0
        self.combo_var = tk.StringVar()

        bar = PFrame(self, fg_color=CARD, border_color=BORDER, border_width=1, corner_radius=12)
        bar.pack(fill="x", pady=(0, 8))
        inner = PFrame(bar, fg_color="transparent")
        inner.pack(fill="x", padx=8, pady=8)
        lbl(inner, cls.ROW_TEXT, MUTED, 13, True).pack(side="left", padx=(6, 6))
        self.combo = cmb(inner, self.combo_var, [], width=32, readonly=True, command=self.on_pick)
        self.combo.pack(side="left", padx=4)
        btn(inner, cls.ADD_TEXT, self.add, "primary", width=120).pack(side="left", padx=(10, 3))
        btn(inner, cls.DEL_TEXT, self.delete, "danger", width=110).pack(side="left", padx=3)
        btn(inner, "إعادة تسمية", self.rename, "neutral", width=100).pack(side="left", padx=3)

        self.body = PFrame(self, fg_color=BG, corner_radius=0)
        self.body.pack(fill="both", expand=True)

    def on_pick(self, value):
        if value in self.names:
            self.select(self.names.index(value))

    def add(self, quiet=False):
        self.counter += 1
        tab = self.cls(self.body, self.app, port=self.app.next_port(),
                       name=f"{self.cls.LABEL} {self.counter}")
        tab.manager = self
        self.items.append(tab)
        self.app.tabs.append(tab)
        if not quiet:
            self.select(len(self.items) - 1)
        return tab

    def delete(self):
        tab = self.current
        if tab is None:
            return
        if tab.running and not ask_yes_no(self, "حذف", f"'{tab.ch_name}' يعمل الآن. إيقافه وحذفه؟"):
            return
        idx = self.items.index(tab)
        tab.stop()
        tab.pack_forget()
        self.items.remove(tab)
        if tab in self.app.tabs:
            self.app.tabs.remove(tab)
        tab.destroy()
        self.current = None
        self.select(min(idx, len(self.items) - 1))
        self.app.update_count()

    def rename(self):
        tab = self.current
        if tab is None:
            return
        new = ask_text(self, "إعادة تسمية", "الاسم الجديد:", tab.ch_name)
        if new and new.strip():
            tab.ch_name = new.strip()
            self.refresh()
            fn = getattr(tab, "_notify_channel_changed", None)
            if callable(fn):
                try:
                    fn(tab)
                except Exception:  # noqa
                    pass

    def _sync_combo(self):
        """تحديث أسماء القنوات في القائمة العلوية فقط (بدون لمس الصفحة/القنوات)."""
        self.names = [f"{i + 1}. {'● ' if t.running else ''}{t.ch_name}" for i, t in enumerate(self.items)]
        self.combo.configure(values=self.names)
        if self.current in self.items:
            self.combo.set(self.names[self.items.index(self.current)])
        else:
            self.combo.set("")

    def select(self, idx):
        valid = 0 <= idx < len(self.items)
        new = self.items[idx] if valid else None
        old = self.current
        if new is old and new is not None:
            # نفس القناة المختارة: لا نعيد pack/refresh للصفحة إطلاقاً
            self._sync_combo()
            return
        # حفظ موضع تمرير الصفحة كاملة قبل التبديل لاستعادته بعد إعادة ترتيب القناة
        page_scroll = self.master if isinstance(self.master, PScrollFrame) else None
        y_page = None
        if page_scroll is not None:
            try:
                y_page = float(page_scroll._canvas.yview()[0])
            except Exception:  # noqa
                y_page = None
        # حفظ موضع تمرير قائمة قنوات قائمة التشغيل كقيمة مشتركة بين القنوات
        if isinstance(old, PlaylistTab):
            y_side = old._sidebar_yview()
            if y_side is not None:
                try:
                    self.app.playlist_sidebar_yview = y_side
                except Exception:  # noqa
                    pass
        if old is not None:
            old.pack_forget()
        self.current = new
        if new is not None:
            new.pack(fill="both", expand=True)
        self.refresh()
        # استعادة مواضع التمرير (الصفحة + قائمة قنوات قائمة التشغيل) بعد إعادة الترتيب
        def restore_scroll():
            try:
                if y_page is not None and page_scroll is not None and page_scroll.winfo_exists():
                    page_scroll._canvas.yview_moveto(y_page)
            except Exception:  # noqa
                pass
            if isinstance(new, PlaylistTab):
                try:
                    new._scroll_sidebar_to(getattr(self.app, "playlist_sidebar_yview", 0.0))
                except Exception:  # noqa
                    pass
        try:
            self.update_idletasks()
        except Exception:  # noqa
            pass
        restore_scroll()
        try:
            self.after_idle(restore_scroll)
        except Exception:  # noqa
            pass

    def refresh(self):
        self._sync_combo()
        # صفحة قائمة التشغيل: مزامنة هيكلية فقط عند تبديل القناة/التسمية (بدون تحديث كل الصفوف)
        fn = getattr(self.current, "sync_channels_panel", None) if self.current is not None else None
        if callable(fn):
            try:
                fn()
            except Exception:  # noqa
                pass


# ----------------------------------------------------------------------------
# نافذة تحديث/تثبيت المتطلبات (ffmpeg + yt-dlp + مكتبات بايثون + نماذج EasyOCR)
# ----------------------------------------------------------------------------
FFMPEG_ZIP_URLS = (
    "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
    "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
)
YTDLP_WIN_URL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe"
# (اسم الاستيراد، اسم حزمة pip)
PIP_LIBS = (("numpy", "numpy"), ("cv2", "opencv-python"), ("PIL", "Pillow"), ("easyocr", "easyocr"))


def writable_tools_dir():
    """مجلد لحفظ الأدوات المنزَّلة: بجانب البرنامج إن أمكن الكتابة فيه، وإلا مجلد المستخدم."""
    d = app_dir()
    try:
        probe = os.path.join(d, ".w_test")
        with open(probe, "w") as f:
            f.write("1")
        os.remove(probe)
        return d
    except OSError:
        d = os.path.join(os.path.expanduser("~"), "UDPStreamerTools")
        os.makedirs(d, exist_ok=True)
        return d


class SetupDialog(PToplevel):
    """ينزّل ويثبّت كل ما يحتاجه البرنامج من الإنترنت، مع سجل مباشر لكل خطوة."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("تحديث الأدوات والمكتبات")
        self.configure(fg_color=BG)
        try:
            self.transient(app)
        except Exception:  # noqa
            pass
        self.geometry("760x560")
        self.minsize(620, 420)
        self.q = queue.Queue()
        self.running = False
        self.frozen = bool(getattr(sys, "frozen", False))

        self.v_ffmpeg = tk.BooleanVar(value=True)
        self.v_ytdlp = tk.BooleanVar(value=True)
        self.v_pip = tk.BooleanVar(value=not self.frozen)
        self.v_models = tk.BooleanVar(value=True)
        self.v_force = tk.BooleanVar(value=False)
        self.langs = tk.StringVar(value="en")

        top = Card(self, "ما الذي تريد تثبيته/تحديثه؟")
        top.pack(fill="x", padx=12, pady=(10, 4))
        b = top.body
        chk(b, "ffmpeg (تنزيل تلقائي على ويندوز)", self.v_ffmpeg).pack(anchor="w", padx=8, pady=2)
        chk(b, "yt-dlp (تنزيل / تحديث لأحدث إصدار)", self.v_ytdlp).pack(anchor="w", padx=8, pady=2)
        chk(b, "مكتبات بايثون: numpy / opencv / Pillow / easyocr (pip)", self.v_pip).pack(anchor="w", padx=8, pady=2)
        r = PFrame(b, fg_color="transparent")
        r.pack(fill="x", padx=8, pady=2)
        chk(r, "تحميل نماذج EasyOCR للّغات:", self.v_models).pack(side="left")
        ent(r, self.langs, 12).pack(side="left", padx=6)
        lbl(r, "مثال: en  أو  en,ar", MUTED, 11).pack(side="left")
        chk(b, "إعادة التنزيل/التحديث حتى لو كان موجوداً", self.v_force).pack(anchor="w", padx=8, pady=2)
        if self.frozen:
            lbl(b, "ملاحظة: هذه نسخة exe، مكتباتها مدمجة داخلها ولا تُثبَّت بـ pip. إن كانت ناقصة فأعد بناء exe "
                   "من جهاز فيه المكتبات (build.bat).", "#f2c14e", 11).pack(anchor="w", padx=8, pady=(2, 4))

        bar = PFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=12, pady=4)
        self.btn_go = btn(bar, "ابدأ التنزيل والتثبيت", self.go, "green", width=190, height=34)
        self.btn_go.pack(side="left")
        btn(bar, "إغلاق", self.destroy, "neutral", width=90, height=34).pack(side="left", padx=8)

        lf = PFrame(self, fg_color=CARD, border_color=BORDER, border_width=1, corner_radius=12)
        lf.pack(fill="both", expand=True, padx=12, pady=(4, 10))
        self.log = tk.Text(lf, wrap="word", state="disabled", bg="#050507", fg="#c9d1d9", bd=0,
                           highlightthickness=0, relief="flat", padx=10, pady=8, selectbackground=ACCENT,
                           font=("Consolas", 10) if IS_WIN else "TkFixedFont")
        self.log.tag_config("ok", foreground="#7ee787")
        self.log.tag_config("err", foreground="#ff7b72")
        sb = PScrollbar(lf, command=self.log.yview, width=12)
        self.log.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y", padx=(0, 3), pady=8)
        self.log.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        self._say("جاهز. اختر ما تريد ثم اضغط «ابدأ». يلزم اتصال بالإنترنت.")
        self.after(120, self._pump)

    # ---- سجل آمن بين الخيوط
    def _say(self, text, tag=None):
        try:
            self.log.configure(state="normal")
            self.log.insert("end", text + "\n", tag or ())
            self.log.see("end")
            self.log.configure(state="disabled")
        except tk.TclError:
            pass

    def _pump(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self._say(val)
                elif kind == "ok":
                    self._say(val, "ok")
                elif kind == "err":
                    self._say(val, "err")
                elif kind == "done":
                    self.running = False
                    self.btn_go.configure(state="normal")
                    self._apply_paths()
        except queue.Empty:
            pass
        try:
            if self.winfo_exists():
                self.after(120, self._pump)
        except tk.TclError:
            pass

    def L(self, t):
        self.q.put(("log", t))

    def OK(self, t):
        self.q.put(("ok", t))

    def ER(self, t):
        self.q.put(("err", t))

    def _apply_paths(self):
        """بعد انتهاء التنزيل: يضبط مسارات ffmpeg/yt-dlp في النافذة الرئيسية إن لم تكن صالحة."""
        for var, name in ((self.app.ffmpeg, "ffmpeg"), (self.app.ytdlp, "yt-dlp")):
            cur = var.get().strip()
            if not cur or not tool_exists(cur):
                new = find_tool(name)
                if tool_exists(new):
                    var.set(new)
                    continue
                cand = os.path.join(writable_tools_dir(), name + (".exe" if IS_WIN else ""))
                if os.path.isfile(cand):
                    var.set(cand)

    def go(self):
        if self.running:
            return
        self.running = True
        self.btn_go.configure(state="disabled")
        threading.Thread(target=self._run_all, daemon=True).start()

    # ---- أدوات مساعدة
    def _download(self, url, dest):
        import urllib.request
        req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_UA})
        tmp = dest + ".part"
        with urllib.request.urlopen(req, timeout=40) as r, open(tmp, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            got = 0
            last = -10
            while True:
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                if total:
                    pct = int(got * 100 / total)
                    if pct >= last + 10:
                        last = pct
                        self.L(f"   {pct}%  ({got // (1024 * 1024)} / {total // (1024 * 1024)} MB)")
        os.replace(tmp, dest)

    def _stream(self, cmd):
        """يشغّل أمراً ويمرّر مخرجاته إلى السجل؛ يرجع كود الخروج."""
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        for line in p.stdout:
            line = line.rstrip()
            if line:
                self.L("   " + line[:300])
        return p.wait()

    # ---- الخطوات
    def _step_ffmpeg(self):
        self.L("— ffmpeg —")
        have = tool_exists(self.app.ffmpeg.get().strip() or "ffmpeg") or tool_exists(find_tool("ffmpeg"))
        if have and not self.v_force.get():
            self.OK("   موجود بالفعل ✓ (فعّل «إعادة التنزيل» لتحديثه)")
            return
        if not IS_WIN:
            self.ER("   على لينكس/ماك ثبّته بمدير الحزم: sudo apt install ffmpeg   أو   brew install ffmpeg")
            return
        import zipfile
        d = writable_tools_dir()
        zpath = os.path.join(tempfile.gettempdir(), "ffmpeg_dl.zip")
        last_err = None
        for url in FFMPEG_ZIP_URLS:
            try:
                self.L(f"   تنزيل من {url.split('/')[2]} ... (حجمه كبير، انتظر)")
                self._download(url, zpath)
                with zipfile.ZipFile(zpath) as z:
                    names = {os.path.basename(n).lower(): n for n in z.namelist()
                             if n.lower().endswith(("/bin/ffmpeg.exe", "/bin/ffprobe.exe"))}
                    if "ffmpeg.exe" not in names:
                        raise RuntimeError("لم أجد ffmpeg.exe داخل الأرشيف")
                    for base, member in names.items():
                        out = os.path.join(d, base)
                        with z.open(member) as src, open(out + ".new", "wb") as dst:
                            shutil.copyfileobj(src, dst)
                        os.replace(out + ".new", out)
                try:
                    os.remove(zpath)
                except OSError:
                    pass
                self.OK(f"   تم تثبيت ffmpeg و ffprobe في: {d} ✓")
                return
            except Exception as e:  # noqa
                last_err = e
                self.ER(f"   فشل ({e})؛ أجرّب مصدراً آخر...")
        self.ER(f"   تعذّر تنزيل ffmpeg: {last_err}. تحقق من الإنترنت/البروكسي أو نزّله يدوياً من gyan.dev")

    def _step_ytdlp(self):
        self.L("— yt-dlp —")
        if not IS_WIN:
            if self.frozen:
                self.ER("   في نسخة exe على لينكس/ماك ثبّته بمدير الحزم أو pip.")
                return
            rc = self._stream([sys.executable, "-m", "pip", "install", "-U", "--progress-bar", "off", "yt-dlp"])
            (self.OK if rc == 0 else self.ER)("   yt-dlp " + ("جاهز ✓" if rc == 0 else "فشل التثبيت"))
            return
        cur = self.app.ytdlp.get().strip() or "yt-dlp"
        if (tool_exists(cur) or tool_exists(find_tool("yt-dlp"))) and not self.v_force.get():
            # موجود: نحاول تحديثه بنفسه (-U) بدل إعادة تنزيله
            exe = cur if tool_exists(cur) else find_tool("yt-dlp")
            try:
                self.L("   موجود؛ أتحقق من وجود إصدار أحدث ...")
                rc = self._stream([exe, "-U"])
                (self.OK if rc == 0 else self.ER)("   انتهى التحديث ✓" if rc == 0 else "   تعذّر التحديث الذاتي؛ فعّل «إعادة التنزيل»")
                return
            except Exception as e:  # noqa
                self.ER(f"   تعذّر التحديث الذاتي ({e})؛ سأنزّله من جديد")
        try:
            dest = os.path.join(writable_tools_dir(), "yt-dlp.exe")
            self.L("   تنزيل أحدث yt-dlp.exe ...")
            self._download(YTDLP_WIN_URL, dest)
            self.OK(f"   تم تثبيت yt-dlp في: {dest} ✓")
        except Exception as e:  # noqa
            self.ER(f"   تعذّر تنزيل yt-dlp: {e}")

    def _step_pip(self):
        self.L("— مكتبات بايثون —")
        if self.frozen:
            self.ER("   نسخة exe: لا يمكن التثبيت بـ pip. المكتبات مدمجة داخل exe.")
            return
        force = self.v_force.get()
        todo = [pkg for mod, pkg in PIP_LIBS if force or not has_module(mod)]
        if not todo:
            self.OK("   كل المكتبات موجودة ✓ (numpy, opencv, Pillow, easyocr)")
            return
        self.L("   سيتم تثبيت: " + ", ".join(todo) + "  (easyocr يجلب torch وهو كبير؛ قد يطول)")
        base = [sys.executable, "-m", "pip", "install", "--progress-bar", "off"]
        if force:
            base.append("-U")
        rc = self._stream(base + todo)
        if rc != 0:
            # قد لا يكون pip مثبتاً
            self.L("   فشل؛ أحاول تفعيل pip ثم أعيد المحاولة ...")
            self._stream([sys.executable, "-m", "ensurepip", "--upgrade"])
            rc = self._stream(base + todo)
        if rc == 0:
            self.OK("   تم تثبيت المكتبات ✓ — أعد تشغيل البرنامج ليتعرّف عليها")
        else:
            self.ER("   فشل التثبيت. جرّب من CMD:  python -m pip install " + " ".join(todo))
        self.L("   ملاحظة GPU: لتسريع OCR على كرت NVIDIA ثبّت نسخة CUDA من PyTorch من pytorch.org.")

    def _step_models(self):
        self.L("— نماذج EasyOCR —")
        langs = [x.strip() for x in re.split(r"[,\s]+", self.langs.get()) if x.strip()] or ["en"]
        code = ("import easyocr,sys; easyocr.Reader(%r, gpu=False, verbose=True); print('MODELS_OK')" % (langs,))
        try:
            if self.frozen:
                import easyocr
                easyocr.Reader(langs, gpu=False)
                self.OK(f"   نماذج {', '.join(langs)} جاهزة ✓")
                return
            if not has_module("easyocr"):
                self.ER("   easyocr غير مثبتة بعد؛ ثبّت المكتبات أولاً ثم أعد هذه الخطوة")
                return
            rc = self._stream([sys.executable, "-c", code])
            (self.OK if rc == 0 else self.ER)(f"   نماذج {', '.join(langs)} " + ("جاهزة ✓" if rc == 0 else "فشل تحميلها"))
        except Exception as e:  # noqa
            self.ER(f"   تعذّر تحميل النماذج: {e}")

    def _run_all(self):
        try:
            self.L(f"مجلد الأدوات: {writable_tools_dir()}")
            for flag, fn in ((self.v_ffmpeg, self._step_ffmpeg), (self.v_ytdlp, self._step_ytdlp),
                             (self.v_pip, self._step_pip), (self.v_models, self._step_models)):
                if flag.get():
                    try:
                        fn()
                    except Exception as e:  # noqa
                        self.ER(f"   خطأ غير متوقع: {e}")
            self.OK("انتهى. اضغط «فحص الأدوات» في النافذة الرئيسية للتأكد.")
        finally:
            self.q.put(("done", None))


# ----------------------------------------------------------------------------
# النافذة الرئيسية
# ----------------------------------------------------------------------------
class App(PTk):
    def __init__(self, autostart=False):
        super().__init__()
        self._launched_autostart = bool(autostart)
        self.title("CensorStream")
        try:
            ico = os.path.join(resource_dir(), "app.ico")
            if os.path.isfile(ico):
                self.iconbitmap(ico)
                self.iconbitmap(default=ico)
        except Exception:  # noqa
            pass
        self.configure(fg_color=BG)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self._default_geometry = f"{min(1150, sw - 40)}x{min(900, sh - 90)}"
        self.geometry(self._default_geometry)
        self.minsize(min(1060, sw - 40), 520)
        self._note_job = None
        self.managers = {}  # مفاتيح الصفحات -> ChannelManager (لحفظ/استرجاع الإعدادات)

        self.tabs = []  # كل القنوات من كل الصفحات
        # عرض الشريط الجانبي بين مربع القوائم ومربع المحتوى: قيمة عامة واحدة لكل قنوات قائمة التشغيل
        self.playlist_sidebar_width = PlaylistTab.SIDEBAR_W
        # موضع تمرير قائمة قنوات قائمة التشغيل: مشترك/محفوظ عند تبديل القنوات لتفادي القفز للأعلى
        self.playlist_sidebar_yview = 0.0
        self.ffmpeg = tk.StringVar(value=find_tool("ffmpeg"))
        self.ytdlp = tk.StringVar(value=find_tool("yt-dlp"))
        self.count_var = tk.StringVar(value="القنوات العاملة: 0")
        # خيارات التشغيل التلقائي: استئناف القنوات التي كانت تعمل عند فتح البرنامج، والتشغيل مع ويندوز
        self.resume_streams = tk.BooleanVar(value=True)
        self.startup_var = tk.BooleanVar(value=startup_enabled())
        # تزامن OCR: False (الافتراضي) = نموذج OCR منفصل لكل قناة، True = نموذج واحد مشترك للكل
        self.ocr_sync = tk.BooleanVar(value=False)
        self._closing = False
        self._autosave_job = None
        self._autosave_timer = None
        self._resume_job = None
        self._build_menubar()

        self.tv = PTabview(
            self, fg_color=BG, corner_radius=12, border_width=0,
            segmented_button_fg_color=CARD, segmented_button_selected_color=ACCENT,
            segmented_button_selected_hover_color=ACCENT_H, segmented_button_unselected_color=CARD,
            segmented_button_unselected_hover_color="#1c1c22", text_color="#ffffff")
        self.tv.pack(fill="both", expand=True, padx=8, pady=(4, 2))
        try:
            self.tv.set_font(font(14, True))
        except Exception:  # noqa
            pass
        for cls, title, key in ((ScreenTab, "بث الشاشة", "screen"), (UrlTab, "بث رابط ", "url"),
                                (PlaylistTab, "قائمة تشغيل", "playlist"), (CensorTab, "تشويش قناة", "censor")):
            page = self.tv.add(title)
            # كل صفحة داخل إطار قابل للتمرير حتى تظهر كل العناصر مهما كان حجم النافذة
            scroll = PScrollFrame(page, fg_color=BG, corner_radius=0,
                                            scrollbar_button_color=GRAY,
                                            scrollbar_button_hover_color=ACCENT)
            scroll.pack(fill="both", expand=True)
            mgr = ChannelManager(scroll, self, cls)
            mgr.pack(fill="both", expand=True)
            self.managers[key] = mgr

        bar = PFrame(self, fg_color=BG, corner_radius=0)
        bar.pack(fill="x", padx=12, pady=(2, 10))
        btn(bar, "إيقاف كل البثوث", self.stop_all, "danger", width=150).pack(side="left")
        lbl(bar, textvariable=self.count_var, color=OK_COLOR, size=13, bold=True).pack(side="left", padx=14)
        lbl(bar, "للمشاهدة في VLC: udp://@IP:PORT   مثال: udp://@224.2.2.2:1025", MUTED, 12).pack(side="left", padx=6)
        self.note_var = tk.StringVar(value="")
        lbl(bar, textvariable=self.note_var, color=OK_COLOR, size=12, bold=True).pack(side="right", padx=6)

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        # استرجاع الإعدادات المحفوظة تلقائياً عند بدء التشغيل (إن وُجد settings.json)
        try:
            self.load_settings(show_note=True)
        except Exception:  # noqa
            pass
        # الصفحات التي لا تحتوي قنوات محفوظة (أول تشغيل / بلا إعدادات): قناة افتراضية واحدة فقط
        added = False
        for mgr in self.managers.values():
            if not mgr.items:
                try:
                    mgr.add()
                    added = True
                except Exception:  # noqa
                    pass
        if added:
            self.update_count()
        self._start_periodic_autosave()

    def _build_menubar(self):
        # شريط قوائم مخصص أعلى النافذة: مساحة ضغط أكبر (ارتفاع أعلى) مع إبقاء حجم المحتوى صغيراً كما كان
        bar = PFrame(self, fg_color=CARD, height=32)
        bar.pack(side="top", fill="x")
        bar.pack_propagate(False)
        btn_font = tkfont.nametofont("TkMenuFont")

        def make_btn(text):
            b = tk.Menubutton(
                bar, text=text, indicatoron=0,
                bg=CARD, fg=TEXT, activebackground=ACCENT, activeforeground="#ffffff",
                bd=0, relief="flat", highlightthickness=0, cursor="hand2",
                font=btn_font, padx=sc(14), pady=sc(6), anchor="center"
            )
            b.pack(side="left", fill="y", padx=(sc(4), 0))
            return b

        self.menu_file_btn = make_btn("ملف")
        self.menu_run_btn = make_btn("التشغيل")
        # القائمة يجب أن تكون ابنة لزر القائمة نفسه (شرط tk::MbPost على ويندوز)
        m_file = tk.Menu(self.menu_file_btn, tearoff=0)
        m_run = tk.Menu(self.menu_run_btn, tearoff=0)
        self.menu_file_btn.configure(menu=m_file)
        self.menu_run_btn.configure(menu=m_run)

        m_file.add_command(label="خروج", command=self.on_close)

        # مسارات الأدوات (تُحدَّث عناوينها عند فتح القائمة لعرض المسار الحالي)
        self._mi_ffmpeg = 0
        m_run.add_command(label="مسار ffmpeg...", command=lambda: self.browse(self.ffmpeg))
        self._mi_ytdlp = 1
        m_run.add_command(label="مسار yt-dlp...", command=lambda: self.browse(self.ytdlp))
        m_run.add_separator()
        m_run.add_command(label="فحص الأدوات", command=self.check_tools)
        m_run.add_command(label="تحديث / تثبيت المتطلبات", command=self.open_setup)
        m_run.add_separator()
        m_run.add_checkbutton(label="استئناف القنوات التي كانت تعمل عند بدء البرنامج",
                              variable=self.resume_streams, command=self._on_resume_toggle)
        m_run.add_checkbutton(label="تشغيل البرنامج تلقائياً مع بدء تشغيل ويندوز",
                              variable=self.startup_var, command=self._on_startup_toggle)
        m_run.add_checkbutton(label="تزامن OCR: نموذج واحد مشترك لكل القنوات (بدلاً من نموذج لكل قناة)",
                              variable=self.ocr_sync, command=self._on_ocr_sync_toggle)
        m_run.add_separator()
        m_run.add_command(label="حفظ الإعدادات الآن", command=lambda: self.save_settings(show_note=True))
        m_run.add_command(label="استيراد الإعدادات من ملف...", command=self.import_settings)
        m_run.add_command(label="استرجاع الإعدادات الافتراضية", command=self.reset_defaults)
        m_run.add_separator()
        m_run.add_command(label="إيقاف كل البثوث", command=self.stop_all)
        m_run.configure(postcommand=self._refresh_run_menu)

        self.menubar_bar = bar
        self._menubar_line = PFrame(self, fg_color=BORDER, height=1)
        self._menubar_line.pack(side="top", fill="x")
        self.menubar = bar
        self.menu_file = m_file
        self.menu_run = m_run
        self._refresh_run_menu()

    def _refresh_run_menu(self):
        """يعرض المسارات الحالية لـ ffmpeg و yt-dlp في عنصري قائمة التشغيل."""
        for idx, var, name in ((self._mi_ffmpeg, self.ffmpeg, "ffmpeg"),
                               (self._mi_ytdlp, self.ytdlp, "yt-dlp")):
            p = (var.get() or "").strip()
            if len(p) > 55:
                p = "…" + p[-54:]
            try:
                self.menu_run.entryconfigure(
                    idx, label=f"مسار {name}: {p or 'غير محدد'}  (تغيير…)")
            except Exception:  # noqa
                pass

    def _on_resume_toggle(self):
        if self.resume_streams.get():
            self._note("✓ سيتم استئناف القنوات التي كانت تعمل عند فتح البرنامج")
        else:
            self._note("تم تعطيل استئناف القنوات تلقائياً عند فتح البرنامج")
        self.schedule_autosave(100)

    def _on_ocr_sync_toggle(self):
        if self.ocr_sync.get():
            self._note("✓ تزامن OCR مفعّل: نموذج واحد مشترك لكل القنوات (قراءة متتابعة) — يُطبَّق على القنوات التي تبدأ بعد التغيير")
        else:
            self._note("تزامن OCR متوقف: نموذج OCR منفصل لكل قناة (لا تؤثر قناة على الأخرى) — يُطبَّق على القنوات التي تبدأ بعد التغيير")
        self.schedule_autosave(100)

    def _on_startup_toggle(self):
        want = bool(self.startup_var.get())
        ok, err = set_startup_enabled(want)
        if not ok:
            try:
                self.startup_var.set(not want)
            except Exception:  # noqa
                pass
            show_msg(self, "التشغيل التلقائي", f"تعذر تعديل إعداد التشغيل التلقائي:\n{err}")
            return
        if want:
            self._note("✓ سيبدأ البرنامج تلقائياً مع تشغيل ويندوز بنفس الإعدادات والقنوات العاملة")
        else:
            self._note("تم إلغاء تشغيل البرنامج تلقائياً مع ويندوز")

    def next_port(self):
        used = set()
        for t in self.tabs:
            try:
                used.add(int(t.settings.v.port.get()))
            except ValueError:
                pass
        p = 1025
        while p in used:
            p += 1
        return p

    def update_count(self):
        self.count_var.set(f"القنوات العاملة: {sum(1 for t in self.tabs if t.running)}")

    def refresh_title(self, tab):
        if tab.manager is not None:
            tab.manager.refresh()
        self.update_count()

    def browse(self, var):
        p = filedialog.askopenfilename(title="اختر الملف التنفيذي")
        if p:
            var.set(p)

    def open_setup(self):
        try:
            if getattr(self, "_setup_win", None) is not None and self._setup_win.winfo_exists():
                self._setup_win.lift()
                return
        except Exception:  # noqa
            pass
        self._setup_win = SetupDialog(self)

    def check_tools(self):
        lines = []
        for name, var, arg in (("ffmpeg", self.ffmpeg, "-version"), ("yt-dlp", self.ytdlp, "--version")):
            path = var.get().strip() or name
            if not tool_exists(path):
                lines.append(f"{name}: غير موجود ✗")
                continue
            try:
                r = subprocess.run([path, arg], capture_output=True, text=True, timeout=15,
                                   encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
                first = (r.stdout or r.stderr).strip().splitlines()[0]
                lines.append(f"{name}: {first[:70]} ✓")
            except Exception as e:  # noqa
                lines.append(f"{name}: خطأ ({e})")
        lines.append(f"OpenCV: {'موجود ✓' if has_module('cv2') else 'غير مثبت ✗ (pip install opencv-python)'}")
        lines.append(f"EasyOCR: {'موجود ✓' if has_module('easyocr') else 'غير مثبت ✗ (pip install easyocr)'}")
        try:
            import torch
            if torch.cuda.is_available():
                lines.append(f"GPU (CUDA): {torch.cuda.get_device_name(0)} ✓ (torch {torch.__version__})")
            else:
                lines.append(f"GPU (CUDA): غير متاح ✗ (torch {torch.__version__} — ثبّت نسخة CUDA من PyTorch)")
        except Exception as e:  # noqa
            lines.append(f"GPU (CUDA): تعذر الفحص ({e})")
        show_msg(self, "فحص الأدوات", "\n".join(lines))

    def stop_all(self):
        for t in self.tabs:
            t.stop()

    # ---- حفظ الإعدادات / استرجاعها / الافتراضيات
    def _note(self, text, ms=6000):
        """رسالة قصيرة تظهر في الشريط السفلي وتختفي تلقائياً."""
        try:
            self.note_var.set(text)
            if self._note_job is not None:
                try:
                    self.after_cancel(self._note_job)
                except Exception:  # noqa
                    pass
            self._note_job = self.after(ms, lambda: self.note_var.set(""))
        except Exception:  # noqa
            pass

    def _cancel_autosave(self):
        job = getattr(self, "_autosave_job", None)
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:  # noqa
                pass
            self._autosave_job = None

    def schedule_autosave(self, delay=400):
        """حفظ تلقائي مؤجّل بعد تغيّر حالة القنوات/الإعدادات (حماية من الإغلاق المفاجئ أو انقطاع الكهرباء)."""
        if getattr(self, "_closing", False):
            return
        self._cancel_autosave()
        try:
            self._autosave_job = self.after(delay, self._autosave_now)
        except Exception:  # noqa
            self._autosave_job = None

    def _autosave_now(self):
        self._autosave_job = None
        if getattr(self, "_closing", False):
            return
        try:
            self.save_settings(show_note=False)
        except Exception:  # noqa
            pass

    def _start_periodic_autosave(self):
        if getattr(self, "_closing", False) or getattr(self, "_autosave_timer", None) is not None:
            return
        try:
            self._autosave_timer = self.after(20000, self._periodic_autosave)
        except Exception:  # noqa
            self._autosave_timer = None

    def _periodic_autosave(self):
        self._autosave_timer = None
        if getattr(self, "_closing", False):
            return
        if getattr(self, "_autosave_job", None) is None:
            try:
                self.save_settings(show_note=False)
            except Exception:  # noqa
                pass
        self._start_periodic_autosave()

    def _cancel_resume(self):
        job = getattr(self, "_resume_job", None)
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:  # noqa
                pass
            self._resume_job = None

    def _schedule_resume(self, initial=False):
        self._cancel_resume()
        if not self.resume_streams.get():
            for t in self.tabs:
                t._restore_running = False
            return
        if not any(getattr(t, "_restore_running", False) for t in self.tabs):
            return
        delay = 3000 if (initial and self._launched_autostart) else 800
        try:
            self._resume_job = self.after(delay, self._resume_running_channels)
        except Exception:  # noqa
            self._resume_job = None

    def _resume_running_channels(self):
        """يعيد تشغيل القنوات التي كانت تعمل قبل إغلاق البرنامج (بعد استرجاع الإعدادات)."""
        self._resume_job = None
        if getattr(self, "_closing", False):
            return
        if not self.resume_streams.get():
            for t in self.tabs:
                t._restore_running = False
            return
        started = 0
        for t in list(self.tabs):
            if not getattr(t, "_restore_running", False):
                continue
            t._restore_running = False
            if t.running:
                continue
            try:
                t.start(quiet=True)
            except Exception as e:  # noqa
                try:
                    t.q.put(("log", f"تعذر استئناف القناة تلقائياً: {e}"))
                except Exception:  # noqa
                    pass
                continue
            if t.running:
                started += 1
        if started:
            self._note(f"✓ تم استئناف {started} قناة كانت تعمل قبل إغلاق البرنامج")

    @staticmethod
    def _var_values(obj, exclude=()):
        """يقرأ كل متغيرات tk.Variable المخزّنة على الكائن (نصوص/بوليان) كقاموس JSON."""
        out = {}
        try:
            items = list(vars(obj).items())
        except TypeError:
            return out
        for name, val in items:
            if name in exclude or name.startswith("_") or not isinstance(val, tk.Variable):
                continue
            try:
                if isinstance(val, tk.BooleanVar):
                    out[name] = bool(val.get())
                else:
                    out[name] = str(val.get())
            except Exception:  # noqa
                continue
        return out

    @staticmethod
    def _apply_vars(obj, data):
        """يعيد قيم المتغيرات المحفوظة (يتجاهل ما لم يعد موجوداً أو غير متوافق)."""
        if not isinstance(data, dict):
            return
        for name, val in data.items():
            var = getattr(obj, name, None)
            if not isinstance(var, tk.Variable):
                continue
            try:
                if isinstance(var, tk.BooleanVar):
                    var.set(bool(val))
                else:
                    var.set("" if val is None else str(val))
            except Exception:  # noqa
                continue

    @staticmethod
    def _migrate_legacy_vars(tab, data):
        """توافق مع الإعدادات المحفوظة قبل فصل حجم مربع البلور: blur_box_scale الواحد → العرض والارتفاع."""
        if not isinstance(data, dict):
            return
        if hasattr(tab, "blur_box_scale_w") and hasattr(tab, "blur_box_scale_h"):
            old = data.get("blur_box_scale")
            if old is not None:
                for key, var in (("blur_box_scale_w", tab.blur_box_scale_w),
                                 ("blur_box_scale_h", tab.blur_box_scale_h)):
                    if key not in data:
                        try:
                            var.set("" if old is None else str(old))
                        except Exception:  # noqa
                            pass

    def _channel_state(self, tab):
        extra = {}
        try:
            extra = tab.extra_settings() or {}
        except Exception:  # noqa
            extra = {}
        return {
            "name": tab.ch_name,
            "running": bool(getattr(tab, "running", False)),
            "vars": self._var_values(tab, exclude=("status_var", "stat_var", "now_var", "combo_var")),
            "settings": {
                "vars": self._var_values(tab.settings.v),
                "extra": str(tab.settings.extra.get()),
            },
            "extra": extra,
        }

    def _apply_channel_state(self, tab, ch):
        try:
            name = str(ch.get("name") or "").strip()
            if name:
                tab.ch_name = name
            self._apply_vars(tab, ch.get("vars") or {})
            self._migrate_legacy_vars(tab, ch.get("vars") or {})
            st = ch.get("settings") or {}
            self._apply_vars(tab.settings.v, st.get("vars") or {})
            if "extra" in st:
                tab.settings.extra.set(str(st.get("extra") or ""))
            tab.apply_extra_settings(ch.get("extra") or {})
            tab._restore_running = bool(ch.get("running", False))
        except Exception:  # noqa
            pass

    def _collect_settings(self):
        pages = {}
        for key, mgr in self.managers.items():
            try:
                cur = mgr.items.index(mgr.current) if mgr.current in mgr.items else 0
            except Exception:  # noqa
                cur = 0
            pages[key] = {"current": cur, "channels": [self._channel_state(t) for t in mgr.items]}
        return {
            "version": SETTINGS_VERSION,
            "tab": self.tv.get(),
            "tools": {"ffmpeg": self.ffmpeg.get().strip(), "ytdlp": self.ytdlp.get().strip()},
            "geometry": self.geometry(),
            "resume_running": bool(self.resume_streams.get()),
            "ocr_sync": bool(self.ocr_sync.get()),
            "playlist_sidebar_width": int(getattr(self, "playlist_sidebar_width", PlaylistTab.SIDEBAR_W)),
            "pages": pages,
        }

    def _write_settings_file(self, data):
        """كتابة آمنة لبيانات الإعدادات إلى settings.json (ملف مؤقت ثم استبدال)."""
        path = settings_path()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)

    def save_settings(self, show_note=True):
        """يحفظ كل إعدادات الواجهة والقنوات (والقنوات نفسها) في settings.json."""
        path = settings_path()
        try:
            data = self._collect_settings()
            self._write_settings_file(data)
        except Exception as e:  # noqa
            if show_note:
                show_msg(self, "حفظ الإعدادات", f"تعذر حفظ الإعدادات:\n{e}")
            return False
        if show_note:
            self._note(f"✓ حُفظت الإعدادات ← {os.path.basename(path)}")
        return True

    def _remove_channel_tab(self, mgr, tab):
        tab.stop()
        try:
            tab.pack_forget()
        except Exception:  # noqa
            pass
        if tab in mgr.items:
            mgr.items.remove(tab)
        if tab in self.tabs:
            self.tabs.remove(tab)
        try:
            tab.destroy()
        except Exception:  # noqa
            pass

    def _clear_manager(self, mgr):
        for t in list(mgr.items):
            self._remove_channel_tab(mgr, t)
        mgr.current = None
        mgr.counter = 0
        mgr.refresh()
        try:
            mgr.combo.set("")
        except Exception:  # noqa
            pass

    def _rebuild_channels(self, mgr, chans):
        """يعيد إنشاء قنوات صفحة من بيانات محفوظة (بنفس الأعداد/الأسماء/الإعدادات) دفعة واحدة وبلا إعادة بناء متكررة للقوائم."""
        self._clear_manager(mgr)
        for ch in chans:
            if not isinstance(ch, dict):
                continue
            mgr.add(quiet=True)
            self._apply_channel_state(mgr.items[-1], ch)
        if not mgr.items:
            mgr.add(quiet=True)
        mgr.refresh()

    def load_settings(self, show_note=True):
        """يسترجع الإعدادات من settings.json إن وُجد؛ يرجع True عند النجاح."""
        path = settings_path()
        if not os.path.isfile(path):
            return False
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return False
        except Exception:  # noqa
            if show_note:
                self._note("⚠ تعذر قراءة ملف الإعدادات؛ تم استخدام الإعدادات الافتراضية")
            return False
        return self._apply_settings_data(data, show_note=show_note,
                                         source_name=os.path.basename(path), initial=True)

    @staticmethod
    def _extract_playlist_sidebar_width(data):
        """استخراج عرض الشريط الجانبي الموحّد؛ مع ترقية القيمة القديمة المحفوظة منفصلة داخل قنوات قائمة التشغيل."""
        if not isinstance(data, dict):
            return None
        w = data.get("playlist_sidebar_width")
        if isinstance(w, (int, float)) and not isinstance(w, bool):
            return w
        # توافق مع الإعدادات القديمة: كان العرض يُحفظ منفصلاً لكل قناة تحت extra.sidebar_width
        pages = data.get("pages")
        pl = pages.get("playlist") if isinstance(pages, dict) else None
        chans = pl.get("channels") if isinstance(pl, dict) else None
        if isinstance(chans, list):
            for ch in chans:
                ex = ch.get("extra") if isinstance(ch, dict) else None
                old = ex.get("sidebar_width") if isinstance(ex, dict) else None
                if isinstance(old, (int, float)) and not isinstance(old, bool):
                    return old
        return None

    def _apply_playlist_sidebar_width(self, w, refresh=True):
        """تطبيق عرض الشريط الجانبي الموحّد على جميع قنوات قائمة التشغيل."""
        try:
            w = int(w)
        except (TypeError, ValueError):
            w = PlaylistTab.SIDEBAR_W
        w = max(PlaylistTab.SIDEBAR_MIN, min(PlaylistTab.SIDEBAR_MAX, w))
        self.playlist_sidebar_width = w
        for t in list(getattr(self, "tabs", []) or []):
            if isinstance(t, PlaylistTab):
                try:
                    t._set_sidebar_width(w, propagate=False, clamp_avail=False)
                except Exception:  # noqa
                    pass
        if refresh:
            self._refresh_playlist_panels()
        return w

    def _refresh_playlist_panels(self):
        """تحديث قصّ الأسماء في مربعات قوائم كل قنوات قائمة التشغيل بعد تغيير العرض."""
        for t in list(getattr(self, "tabs", []) or []):
            if isinstance(t, PlaylistTab):
                try:
                    t.refresh_channels_panel()
                except Exception:  # noqa
                    pass

    def _apply_settings_data(self, data, show_note=True, source_name="", initial=True, reset_missing=False):
        """يطبّق قاموس إعدادات على الواجهة الحالية (يُستخدم عند التحميل والاستيراد)."""
        # خيار استئناف القنوات التي كانت تعمل عند فتح البرنامج
        if "resume_running" in data:
            try:
                self.resume_streams.set(bool(data.get("resume_running")))
            except Exception:  # noqa
                pass
        # خيار تزامن OCR: نموذج واحد مشترك لكل القنوات أو نموذج منفصل لكل قناة
        if "ocr_sync" in data:
            try:
                self.ocr_sync.set(bool(data.get("ocr_sync")))
            except Exception:  # noqa
                pass
        elif reset_missing:
            try:
                self.ocr_sync.set(False)
            except Exception:  # noqa
                pass

        # الأدوات
        tools = data.get("tools") or {}
        if isinstance(tools, dict):
            for var, key in ((self.ffmpeg, "ffmpeg"), (self.ytdlp, "yt-dlp")):
                saved = str(tools.get(key) or "").strip()
                if saved and (tool_exists(saved) or saved == find_tool(key)):
                    var.set(saved)

        # التبويب المحدد
        tab = data.get("tab")
        if isinstance(tab, str) and tab.strip():
            for t in ("بث الشاشة", "بث رابط ", "قائمة تشغيل", "تشويش قناة"):
                if tab.strip() == t.strip():
                    try:
                        self.tv.set(t)
                    except Exception:  # noqa
                        pass
                    break

        # حجم/موضع النافذة (نتجاهل القيم الشاذة كحجم نافذة مصغّرة/غير معروضة)
        geo = str(data.get("geometry") or "")
        m = re.match(r"^(\d+)x(\d+)([+-]-?\d+[+-]-?\d+)?$", geo)
        if m and 600 <= int(m.group(1)) <= 12000 and 400 <= int(m.group(2)) <= 12000:
            try:
                self.geometry(geo)
            except Exception:  # noqa
                pass

        # الصفحات والقنوات
        # عرض الشريط الجانبي المشترك (قبل إعادة بناء القنوات كي ترثه القنوات الجديدة)
        try:
            self.playlist_sidebar_yview = 0.0
        except Exception:  # noqa
            pass
        w_side = self._extract_playlist_sidebar_width(data)
        if w_side is not None:
            self._apply_playlist_sidebar_width(w_side, refresh=False)
        elif reset_missing:
            self._apply_playlist_sidebar_width(PlaylistTab.SIDEBAR_W, refresh=False)
        pages = data.get("pages") or {}
        if isinstance(pages, dict):
            for key, mgr in self.managers.items():
                pg = pages.get(key)
                chans = pg.get("channels") if isinstance(pg, dict) else None
                if not isinstance(chans, list) or not chans:
                    if reset_missing:
                        self._clear_manager(mgr)
                        mgr.add()
                        mgr.refresh()
                    continue
                self._rebuild_channels(mgr, chans)
                try:
                    cur = int(pg.get("current", 0))
                except (TypeError, ValueError):
                    cur = 0
                mgr.select(cur if 0 <= cur < len(mgr.items) else 0)
        self._refresh_playlist_panels()
        self.update_count()
        self._schedule_resume(initial=initial)
        if show_note:
            self._note(f"✓ تم استرجاع الإعدادات المحفوظة ({source_name})")
        return True

    def import_settings(self):
        """استيراد إعدادات محفوظة مسبقاً (نسخة احتياطية) من ملف JSON وتطبيقها."""
        path = filedialog.askopenfilename(
            title="استيراد الإعدادات",
            filetypes=[("ملفات الإعدادات (*.json)", "*.json"), ("كل الملفات", "*.*")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
        except Exception as e:  # noqa
            show_msg(self, "استيراد الإعدادات", f"تعذر قراءة الملف:\n{e}")
            return
        if not isinstance(data, dict) or not isinstance(data.get("pages"), dict):
            show_msg(self, "استيراد الإعدادات",
                     "الملف المختار لا يحتوي إعدادات صالحة للبرنامج (لا يوجد قسم pages).")
            return
        msg = ("سيتم استبدال الإعدادات والقنوات الحالية بمحتوى الملف المختار:\n"
               f"{os.path.basename(path)}\n\n"
               "سيتم إيقاف البثوث الحالية وتحميل القنوات والإعدادات من الملف. هل تريد المتابعة؟")
        if not ask_yes_no(self, "استيراد الإعدادات", msg):
            return
        self._cancel_resume()
        self._cancel_autosave()
        self.stop_all()
        self._cancel_autosave()
        # نسخة احتياطية من الإعدادات الحالية قبل الاستبدال
        cur = settings_path()
        if os.path.isfile(cur):
            try:
                shutil.copyfile(cur, cur + ".bak")
            except Exception:  # noqa
                pass
        self._apply_settings_data(data, show_note=False, initial=False, reset_missing=True)
        try:
            self._write_settings_file(data)
        except Exception as e:  # noqa
            show_msg(self, "استيراد الإعدادات", f"تم تطبيق الإعدادات لكن تعذر حفظها:\n{e}")
            return
        self._note(f"✓ تم استيراد الإعدادات من {os.path.basename(path)}")

    def reset_defaults(self):
        """يرجع كل إعدادات البرنامج والقنوات إلى القيم الافتراضية ويحذف settings.json."""
        running = any(t.running for t in self.tabs)
        msg = "سيتم إرجاع جميع الإعدادات والقنوات (بما فيها الملفات/الروابط والمناطق) إلى القيم الافتراضية"
        if running:
            msg += "\nوسيتم إيقاف كل البثوث العاملة"
        msg += "\nوحذف ملف الإعدادات المحفوظة. هل تريد المتابعة؟"
        if not ask_yes_no(self, "استرجاع الإعدادات الافتراضية", msg):
            return
        self._cancel_resume()
        self._cancel_autosave()
        self.stop_all()
        self._cancel_autosave()
        try:
            os.remove(settings_path())
        except OSError:
            pass
        self.ffmpeg.set(find_tool("ffmpeg"))
        self.ytdlp.set(find_tool("yt-dlp"))
        try:
            self.resume_streams.set(True)
        except Exception:  # noqa
            pass
        try:
            self.ocr_sync.set(False)
        except Exception:  # noqa
            pass
        self._apply_playlist_sidebar_width(PlaylistTab.SIDEBAR_W, refresh=False)
        try:
            self.playlist_sidebar_yview = 0.0
        except Exception:  # noqa
            pass
        try:
            self.tv.set("بث الشاشة")
        except Exception:  # noqa
            pass
        for mgr in self.managers.values():
            self._clear_manager(mgr)
        for mgr in self.managers.values():
            mgr.add()
        self._refresh_playlist_panels()
        try:
            self.geometry(self._default_geometry)
        except Exception:  # noqa
            pass
        self.update_count()
        self._note("✓ تم استرجاع الإعدادات الافتراضية")

    def on_close(self):
        # نمنع الحفظ التلقائي بعد هذه النقطة حتى لا تُكتب حالة «متوقف» بعد حفظ القنوات العاملة
        self._closing = True
        self._cancel_autosave()
        self._cancel_resume()
        tmr = getattr(self, "_autosave_timer", None)
        if tmr is not None:
            try:
                self.after_cancel(tmr)
            except Exception:  # noqa
                pass
            self._autosave_timer = None
        # حفظ الإعدادات تلقائياً عند إغلاق البرنامج (قبل إيقاف القنوات لحفظ أيّها كان يعمل)
        try:
            self.save_settings(show_note=False)
        except Exception:  # noqa
            pass
        self.stop_all()
        for t in self.tabs:
            for p in [t.proc, t.proc2] + list(getattr(t, "extra_procs", [])):
                if p:
                    try:
                        p.wait(2)
                    except Exception:  # noqa
                        try:
                            p.kill()
                        except Exception:  # noqa
                            pass
        if self._note_job is not None:
            try:
                self.after_cancel(self._note_job)
            except Exception:  # noqa
                pass
            self._note_job = None
        self.destroy()


def run_selftest(out_path=None):
    """فحص ذاتي للبيئة (للتحقق من نسخة exe): يكتب النتائج في ملف نصي."""
    import traceback
    info = [f"frozen={getattr(sys, 'frozen', False)} exe={sys.executable}",
            f"app_dir={app_dir()} resource_dir={resource_dir()}",
            f"python={sys.version.split()[0]}"]
    for name in ("ffmpeg", "yt-dlp"):
        p = find_tool(name)
        ok = tool_exists(p)
        ver = ""
        if ok:
            try:
                r = subprocess.run([p, "-version" if name == "ffmpeg" else "--version"],
                                   capture_output=True, text=True, timeout=20, encoding="utf-8",
                                   errors="replace", creationflags=NO_WINDOW)
                ver = ((r.stdout or r.stderr).strip().splitlines() or [""])[0][:90]
            except Exception as e:  # noqa
                ver = f"error={e}"
        info.append(f"{name}: exists={ok} path={p} | {ver}")
    for mod in ("cv2", "numpy", "PIL", "PIL.ImageTk", "easyocr", "torch", "torchvision"):
        info.append(f"has_module({mod})={has_module(mod)}")
    torch_ok = False
    try:
        import cv2
        import numpy as np
        info.append(f"cv2={cv2.__version__} numpy={np.__version__}")
    except Exception:  # noqa
        info.append("cv2/numpy failed: " + traceback.format_exc())
    try:
        prepare_frozen_cuda()
        import torch
        avail = bool(torch.cuda.is_available())
        info.append(f"torch={torch.__version__} cuda={torch.version.cuda} available={avail} "
                    f"count={torch.cuda.device_count()}")
        if avail:
            info.append(f"gpu={torch.cuda.get_device_name(0)}")
            x = torch.randn(512, 512, device="cuda")
            y = (x @ x).sum().item()
            torch.cuda.synchronize()
            info.append(f"cuda matmul ok sum={y:.1f}")
            torch_ok = True
    except Exception:  # noqa
        info.append("torch failed: " + traceback.format_exc())
    try:
        import time
        import cv2
        import numpy as np
        import easyocr
        t0 = time.perf_counter()
        reader = easyocr.Reader(["en"], gpu=torch_ok, verbose=False)
        t1 = time.perf_counter()
        img = np.full((160, 640, 3), 30, np.uint8)
        cv2.putText(img, "AZSFEWTF", (40, 110), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (240, 240, 240), 5, cv2.LINE_AA)
        res = reader.readtext(img, detail=1, paragraph=False)
        t2 = time.perf_counter()
        res2 = reader.readtext(img, detail=1, paragraph=False)
        t3 = time.perf_counter()
        info.append(f"easyocr gpu={torch_ok} load={t1 - t0:.2f}s read1={t2 - t1:.2f}s read2={t3 - t2:.2f}s")
        info.append(f"easyocr res1={[(t, round(float(c), 2)) for (_, t, c) in res]}")
        info.append(f"easyocr res2={[(t, round(float(c), 2)) for (_, t, c) in res2]}")
    except Exception:  # noqa
        info.append("easyocr failed: " + traceback.format_exc())
    text = "\n".join(info) + "\n"
    out_path = out_path or os.path.join(app_dir(), "selftest.txt")
    try:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(text)
    except Exception:  # noqa
        pass


def cli_install_tools(argv=None):
    """وضع بلا واجهة: python udp_streamer.py --install-tools  (ينزّل ffmpeg + yt-dlp + نماذج EasyOCR).
    يُستخدم من setup_windows.bat على جهاز جديد قبل فتح البرنامج."""
    argv = argv or []
    h = SimpleNamespace()
    h.frozen = bool(getattr(sys, "frozen", False))
    yes = SimpleNamespace(get=lambda: True)
    h.app = SimpleNamespace(ffmpeg=SimpleNamespace(get=lambda: ""), ytdlp=SimpleNamespace(get=lambda: ""))
    h.v_force = SimpleNamespace(get=lambda: "--force" in argv)
    langs = "en"
    if "--langs" in argv and argv.index("--langs") + 1 < len(argv):
        langs = argv[argv.index("--langs") + 1]
    h.langs = SimpleNamespace(get=lambda: langs)

    def say(prefix):
        def f(t):
            try:
                print(prefix + t, flush=True)
            except Exception:  # noqa
                pass
        return f
    h.L, h.OK, h.ER = say(""), say("[OK] "), say("[!] ")
    h._download = lambda url, dest: SetupDialog._download(h, url, dest)
    h._stream = lambda cmd: SetupDialog._stream(h, cmd)
    print("tools dir:", writable_tools_dir(), flush=True)
    for fn in (SetupDialog._step_ffmpeg, SetupDialog._step_ytdlp, SetupDialog._step_models):
        try:
            fn(h)
        except Exception as e:  # noqa
            print("[!] error:", e, flush=True)
    print("done.", flush=True)


def main():
    # في نسخة exe بدون كونسول: نكتب الأخطاء والانهيارات في crash.log بجانب البرنامج
    if sys.stdout is None or sys.stderr is None:
        try:
            log = open(os.path.join(app_dir(), "crash.log"), "a", encoding="utf-8", buffering=1)
        except OSError:
            log = open(os.devnull, "w", encoding="utf-8")
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log
    try:
        import faulthandler
        faulthandler.enable(sys.stderr)
    except Exception:  # noqa
        pass
    # تحميل torch مبكراً في الخيط الرئيسي (قبل OpenCV) لتجنب تعارض مكتبات DLL في نسخة exe
    if getattr(sys, "frozen", False):
        try:
            prepare_frozen_cuda()
            import torch  # noqa
        except Exception:  # noqa
            import traceback
            traceback.print_exc()
    if "--install-tools" in sys.argv:
        cli_install_tools(sys.argv)
        return
    if "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        out = sys.argv[i + 1] if len(sys.argv) > i + 1 else None
        run_selftest(out)
        return
    # تقليل زمن انتظار GIL (الافتراضي 5ms) كي لا تتأخر حلقة الفيديو بسبب خيط OCR
    sys.setswitchinterval(0.001)
    enable_dpi_awareness()
    App(autostart=("--autostart" in sys.argv)).mainloop()


if __name__ == "__main__":
    main()