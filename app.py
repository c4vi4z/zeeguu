import os, sys, subprocess, venv

here = os.path.dirname(os.path.abspath(__file__))
venv_dir = os.path.join(os.path.dirname(here), ".venv-zeeguu")
if os.name == "nt":
    py_console = os.path.join(venv_dir, "Scripts", "python.exe")
    py_window = os.path.join(venv_dir, "Scripts", "pythonw.exe")
    if "pythonw" in os.path.basename(sys.executable).lower():
        py_run = py_window
    else:
        py_run = py_console
    noflag = subprocess.CREATE_NO_WINDOW
else:
    py_console = py_run = os.path.join(venv_dir, "bin", "python")
    noflag = 0

if not getattr(sys, "frozen", False) and os.path.abspath(sys.prefix) != os.path.abspath(venv_dir):
    try:
        import selenium
    except ImportError:
        if not os.path.exists(py_console):
            venv.create(venv_dir, with_pip=True)
        if subprocess.call([py_console, "-c", "import selenium"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=noflag) != 0:
            subprocess.check_call([py_console, "-m", "pip", "install", "--quiet", "selenium", "wordfreq"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=noflag)
        sys.exit(subprocess.call([py_run, os.path.abspath(__file__)] + sys.argv[1:]))

if not getattr(sys, "frozen", False):
    try:
        import wordfreq
    except ImportError:
        try:
            subprocess.call([sys.executable, "-m", "pip", "install", "--quiet", "wordfreq"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=noflag)
        except Exception:
            pass

import json, queue, threading, traceback
import tkinter as tk
from tkinter import messagebox, ttk

if "--setup" in sys.argv:
    try:
        import bot as b
        b.ensure_browser()
    except Exception as e:
        print("setup mislukt:", e)
        sys.exit(1)
    sys.exit(0)

try:
    import bot as bot_mod
except Exception as e:
    r = tk.Tk()
    r.withdraw()
    messagebox.showerror("Zeeguu Bot", str(e))
    sys.exit(1)

try:
    import updater
except Exception:
    updater = None

SETTINGS = os.path.join(bot_mod.BASE, "settings.json")
ICON = os.path.join(bot_mod.RES, "icon.png")
DEFAULT_URL = bot_mod.LIST_URL

LIGHT = {"bg": "#f0f0f0", "fg": "#111111", "field": "#ffffff", "btn": "#e1e1e1", "hover": "#d0d0d0", "sel": "#2f6fed", "selfg": "#ffffff", "border": "#a9a9a9", "dim": "#8a8a8a"}
DARK = {"bg": "#1e1f22", "fg": "#e6e6e6", "field": "#2b2d31", "btn": "#383a40", "hover": "#4a4d55", "sel": "#4f7cff", "selfg": "#ffffff", "border": "#4a4c52", "dim": "#777b85"}
PAL = dict(LIGHT)

PAIRS = {"end_min": "end_max", "end_max": "end_min"}


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def num(v, default):
    try:
        return float(v)
    except Exception:
        return default


def open_path(path):
    if sys.platform.startswith("win"):
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


class App:
    def __init__(self, root):
        self.root = root
        root.title("Zeeguu Bot v" + bot_mod.APP_VERSION)
        root.geometry("560x640")
        root.minsize(480, 460)

        self.default_bg = root.cget("bg")
        self.native_theme = ttk.Style().theme_use()

        self.icon = None
        if os.path.exists(ICON):
            try:
                self.icon = tk.PhotoImage(file=ICON)
                root.iconphoto(True, self.icon)
            except tk.TclError:
                self.icon = None

        self.q = queue.Queue()
        self.stop = threading.Event()
        self.worker = None
        self.update_rel = None
        self.settings_win = None
        self.building = False
        self.sl = {}
        self.settings = load_settings()

        s = self.settings
        emin = num(s.get("end_min"), bot_mod.END_MIN)
        emax = num(s.get("end_max"), bot_mod.END_MAX)
        if emin > emax:
            emin, emax = emax, emin
        self.end_min = tk.DoubleVar(value=emin)
        self.end_max = tk.DoubleVar(value=emax)
        self.word_rate = tk.DoubleVar(value=num(s.get("word_rate"), bot_mod.WORD_RATE))
        self.word_len = tk.IntVar(value=int(num(s.get("word_len"), bot_mod.WORD_MIN_LEN)))
        lvl = s.get("word_level", bot_mod.WORD_LEVEL)
        self.word_level = tk.StringVar(value=lvl if lvl in bot_mod.LEVELS else bot_mod.WORD_LEVEL)
        lng = s.get("word_lang", bot_mod.WORD_LANG)
        self.word_lang = tk.StringVar(value=lng if (lng == "auto" or lng in bot_mod.LANGS) else "auto")
        self.dark = tk.BooleanVar(value=bool(s.get("dark", False)))
        self.apply_options(False)

        bot_mod.log = self.log
        bot_mod.stop = self.stop
        bot_mod.hook_threads()
        root.report_callback_exception = self.tk_error
        bot_mod.debug_info()

        self.build_ui()
        self.apply_theme()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.poll()

        if updater is not None:
            threading.Thread(target=self.check_updates, args=(True,), daemon=True).start()

    def tk_error(self, exc, val, tb):
        bot_mod.file_log("tk fout: " + "".join(traceback.format_exception(exc, val, tb)))

    def build_ui(self):
        r = self.root
        pad = {"padx": 10, "pady": 5}

        top = ttk.Frame(r)
        top.pack(fill="x", **pad)
        ttk.Label(top, text="Site:").pack(side="left")
        self.url = tk.StringVar(value=self.settings.get("url", DEFAULT_URL))
        ttk.Entry(top, textvariable=self.url).pack(side="left", fill="x", expand=True, padx=6)
        self.btn_open = ttk.Button(top, text="1. Open Chrome", command=self.open_chrome)
        self.btn_open.pack(side="left")

        opt = ttk.LabelFrame(r, text="2. Hoe lezen")
        opt.pack(fill="x", **pad)
        row = ttk.Frame(opt)
        row.pack(fill="x", padx=8, pady=(8, 2))
        ttk.Label(row, text="Leessnelheid (woorden per minuut):").pack(side="left")
        self.wpm = tk.IntVar(value=int(num(self.settings.get("wpm"), bot_mod.WPM)))
        ttk.Spinbox(row, from_=60, to=600, increment=10, width=6, textvariable=self.wpm).pack(side="left", padx=6)
        row2 = ttk.Frame(opt)
        row2.pack(fill="x", padx=8, pady=(2, 8))
        ttk.Label(row2, text="Stop na (minuten, 0 = alle artikelen 1x):").pack(side="left")
        self.minutes = tk.IntVar(value=int(num(self.settings.get("minutes"), 0)))
        ttk.Spinbox(row2, from_=0, to=600, width=6, textvariable=self.minutes).pack(side="left", padx=6)
        self.shuffle = tk.BooleanVar(value=bool(self.settings.get("shuffle", False)))
        ttk.Checkbutton(row2, text="Willekeurige volgorde", variable=self.shuffle).pack(side="left", padx=14)
        row3 = ttk.Frame(opt)
        row3.pack(fill="x", padx=8, pady=(2, 8))
        ttk.Label(row3, text="Moeilijke woorden vanaf niveau:").pack(side="left")
        cb = ttk.Combobox(row3, textvariable=self.word_level, values=list(bot_mod.LEVELS.keys()), width=4, state="readonly")
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self.apply_options())
        ttk.Label(row3, text="Taal:").pack(side="left", padx=(14, 0))
        cb2 = ttk.Combobox(row3, textvariable=self.word_lang, values=["auto"] + list(bot_mod.LANGS), width=6, state="readonly")
        cb2.pack(side="left", padx=6)
        cb2.bind("<<ComboboxSelected>>", lambda e: self.apply_options())

        ctl = ttk.Frame(r)
        ctl.pack(fill="x", **pad)
        self.btn_start = ttk.Button(ctl, text="3. Start", command=self.start)
        self.btn_start.pack(side="left")
        self.btn_stop = ttk.Button(ctl, text="Stop", command=self.stop_run, state="disabled")
        self.btn_stop.pack(side="left", padx=6)
        self.status = tk.StringVar(value="klaar voor gebruik")
        ttk.Label(ctl, textvariable=self.status).pack(side="left", padx=10)

        logf = ttk.Frame(r)
        logf.pack(fill="both", expand=True, **pad)
        self.logbox = tk.Text(logf, height=8, wrap="word", state="disabled")
        sb = ttk.Scrollbar(logf, command=self.logbox.yview)
        self.logbox.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.logbox.pack(side="left", fill="both", expand=True)

        tools = ttk.Frame(r)
        tools.pack(fill="x", **pad)
        ttk.Button(tools, text="Instellingen", command=self.open_settings).pack(side="left")
        ttk.Button(tools, text="Logmap openen", command=lambda: open_path(bot_mod.PARENT)).pack(side="left", padx=6)
        ttk.Checkbutton(tools, text="Donkere modus", variable=self.dark, command=self.apply_theme).pack(side="left", padx=6)

        if updater is not None:
            upd = ttk.Frame(r)
            upd.pack(fill="x", **pad)
            self.upd_text = tk.StringVar(value="versie " + bot_mod.APP_VERSION)
            ttk.Label(upd, textvariable=self.upd_text).pack(side="left")
            self.btn_update = ttk.Button(upd, text="Zoek updates", command=self.update_click)
            self.btn_update.pack(side="right")

    def apply_theme(self):
        dark = bool(self.dark.get())
        st = ttk.Style()
        if dark or sys.platform.startswith("linux"):
            p = DARK if dark else LIGHT
            st.theme_use("clam")
            st.configure(".", background=p["bg"], foreground=p["fg"], fieldbackground=p["field"], bordercolor=p["border"], lightcolor=p["bg"], darkcolor=p["bg"], troughcolor=p["field"], insertcolor=p["fg"], arrowcolor=p["fg"])
            st.configure("TButton", background=p["btn"], foreground=p["fg"], padding=4)
            st.map("TButton", background=[("disabled", p["bg"]), ("active", p["hover"])], foreground=[("disabled", p["dim"])])
            st.configure("TEntry", fieldbackground=p["field"], foreground=p["fg"])
            st.configure("TCombobox", fieldbackground=p["field"], foreground=p["fg"], background=p["btn"], arrowcolor=p["fg"], selectbackground=p["field"], selectforeground=p["fg"])
            st.map("TCombobox", fieldbackground=[("readonly", p["field"])], foreground=[("readonly", p["fg"])], background=[("active", p["hover"])])
            self.root.option_add("*TCombobox*Listbox.background", p["field"])
            self.root.option_add("*TCombobox*Listbox.foreground", p["fg"])
            self.root.option_add("*TCombobox*Listbox.selectBackground", p["sel"])
            self.root.option_add("*TCombobox*Listbox.selectForeground", p["selfg"])
            st.configure("TSpinbox", fieldbackground=p["field"], foreground=p["fg"], background=p["btn"], arrowcolor=p["fg"])
            st.configure("TCheckbutton", background=p["bg"], foreground=p["fg"], indicatorbackground=p["field"], indicatorforeground=p["fg"])
            st.map("TCheckbutton", background=[("active", p["bg"])], indicatorbackground=[("pressed", p["btn"]), ("!pressed", p["field"])])
            st.configure("TScrollbar", background=p["btn"], troughcolor=p["bg"], bordercolor=p["bg"], arrowcolor=p["fg"])
            st.map("TScrollbar", background=[("active", p["hover"])])
            st.configure("TScale", background=p["btn"], troughcolor=p["field"], bordercolor=p["border"])
            st.configure("TLabelframe", background=p["bg"], bordercolor=p["border"])
            st.configure("TLabelframe.Label", background=p["bg"], foreground=p["fg"])
        else:
            st.theme_use(self.native_theme)
            p = dict(LIGHT)
            p["bg"] = self.default_bg
        PAL.clear()
        PAL.update(p)
        self.root.configure(bg=p["bg"])
        self.logbox.configure(bg=p["field"], fg=p["fg"], insertbackground=p["fg"], selectbackground=p["sel"], selectforeground=p["selfg"], highlightbackground=p["border"], highlightcolor=p["sel"], relief="flat")
        if self.settings_win is not None:
            try:
                self.settings_win.configure(bg=p["bg"])
            except tk.TclError:
                self.settings_win = None
        self.save_settings()

    def apply_options(self, save=True):
        bot_mod.END_MIN = float(self.end_min.get())
        bot_mod.END_MAX = float(self.end_max.get())
        bot_mod.WORD_RATE = float(self.word_rate.get())
        bot_mod.WORD_MIN_LEN = int(self.word_len.get())
        bot_mod.WORD_LEVEL = self.word_level.get()
        bot_mod.WORD_LANG = self.word_lang.get()
        if save:
            self.save_settings()

    def fmt(self, val, unit):
        if unit == "n":
            return str(int(val))
        return ("%g" % val) + (" s" if unit == "s" else "")

    def add_slider(self, parent, row, name, text, var, lo, hi, step, unit):
        ttk.Label(parent, text=text, width=6).grid(row=row, column=0, sticky="w", pady=2)
        label = ttk.Label(parent, width=7, anchor="e")
        scale = ttk.Scale(parent, from_=lo, to=hi, orient="horizontal", length=240, command=lambda v: self.slider_moved(name, v))
        scale.grid(row=row, column=1, sticky="ew", padx=6, pady=2)
        label.grid(row=row, column=2, pady=2)
        self.sl[name] = (var, scale, label, step, unit)
        scale.set(var.get())
        label.configure(text=self.fmt(var.get(), unit))

    def slider_moved(self, name, v):
        if name not in self.sl:
            return
        var, scale, label, step, unit = self.sl[name]
        val = round(float(v) / step) * step
        val = round(val, 2)
        if unit == "n":
            val = int(val)
        var.set(val)
        label.configure(text=self.fmt(val, unit))
        if self.building:
            return
        other = PAIRS.get(name)
        if other and other in self.sl:
            ovar, oscale = self.sl[other][0], self.sl[other][1]
            if name.endswith("_min") and val > ovar.get():
                oscale.set(val)
            if name.endswith("_max") and val < ovar.get():
                oscale.set(val)
        self.apply_options()

    def open_settings(self):
        if self.settings_win is not None:
            try:
                self.settings_win.lift()
                self.settings_win.focus_force()
                return
            except tk.TclError:
                self.settings_win = None
        w = tk.Toplevel(self.root)
        w.title("Instellingen")
        w.transient(self.root)
        w.configure(bg=PAL["bg"])
        w.protocol("WM_DELETE_WINDOW", self.close_settings)
        self.settings_win = w
        f = ttk.Frame(w, padding=14)
        f.pack(fill="both", expand=True)
        f.columnconfigure(1, weight=1)
        self.sl = {}
        self.building = True
        ttk.Label(f, text="Aantal moeilijke woorden per 100 woorden (0 = uit)").grid(row=0, column=0, columnspan=3, sticky="w")
        self.add_slider(f, 1, "word_rate", "", self.word_rate, 0, 10, 0.5, "x")
        ttk.Label(f, text="Korte woorden negeren: minimaal zoveel letters").grid(row=2, column=0, columnspan=3, sticky="w", pady=(12, 0))
        self.add_slider(f, 3, "word_len", "", self.word_len, 3, 14, 1, "n")
        ttk.Label(f, text="Pauze aan het einde van een artikel").grid(row=4, column=0, columnspan=3, sticky="w", pady=(12, 0))
        self.add_slider(f, 5, "end_min", "min", self.end_min, 0, 30, 0.5, "s")
        self.add_slider(f, 6, "end_max", "max", self.end_max, 0, 30, 0.5, "s")
        ttk.Button(f, text="Sluiten", command=self.close_settings).grid(row=7, column=0, columnspan=3, pady=(14, 0))
        self.building = False

    def close_settings(self):
        if self.settings_win is not None:
            try:
                self.settings_win.destroy()
            except tk.TclError:
                pass
        self.settings_win = None

    def get_minutes(self):
        try:
            return max(0, int(self.minutes.get()))
        except (ValueError, tk.TclError):
            return 0

    def get_wpm(self):
        try:
            return max(30, min(1000, int(self.wpm.get())))
        except (ValueError, tk.TclError):
            return 200

    def save_settings(self):
        try:
            data = {
                "url": self.url.get().strip(),
                "wpm": self.get_wpm(),
                "minutes": self.get_minutes(),
                "shuffle": bool(self.shuffle.get()),
                "word_rate": float(self.word_rate.get()),
                "word_len": int(self.word_len.get()),
                "word_level": self.word_level.get(),
                "word_lang": self.word_lang.get(),
                "end_min": float(self.end_min.get()),
                "end_max": float(self.end_max.get()),
                "dark": bool(self.dark.get()),
            }
            with open(SETTINGS, "w", encoding="utf-8") as f:
                json.dump(data, f)
        except (OSError, tk.TclError, AttributeError):
            pass

    def log(self, text):
        bot_mod.file_log(text)
        self.q.put(("log", str(text)))

    def poll(self):
        self.root.after(100, self.poll)
        try:
            while True:
                msg = self.q.get_nowait()
                if msg[0] == "log":
                    self.logbox.configure(state="normal")
                    self.logbox.insert("end", msg[1] + "\n")
                    self.logbox.see("end")
                    self.logbox.configure(state="disabled")
                elif msg[0] == "status":
                    self.status.set(msg[1])
                elif msg[0] == "idle":
                    self.set_running(False)
                elif msg[0] == "upd":
                    self.update_rel = msg[1]
                    self.upd_text.set(msg[2])
                    if msg[1] is None:
                        self.btn_update.configure(text="Zoek updates", state="normal")
                    else:
                        self.btn_update.configure(text="Nu updaten", state="normal")
                elif msg[0] == "updated":
                    self.handle_updated(msg[1])
        except queue.Empty:
            pass

    def set_running(self, running):
        if running:
            self.btn_start.configure(state="disabled")
            self.btn_stop.configure(state="normal")
            self.btn_open.configure(state="disabled")
        else:
            self.btn_start.configure(state="normal")
            self.btn_stop.configure(state="disabled")
            self.btn_open.configure(state="normal")

    def check_updates(self, silent):
        try:
            rel = updater.latest_release()
        except Exception as e:
            msg = updater.describe(e)
            self.log("update check: " + msg)
            if not silent:
                self.q.put(("upd", None, msg))
            return
        if rel:
            self.q.put(("upd", rel, "update beschikbaar: " + str(rel.get("tag_name", "?"))))
        elif not silent:
            self.q.put(("upd", None, "je hebt de nieuwste versie (" + bot_mod.APP_VERSION + ")"))

    def update_click(self):
        if self.worker and self.worker.is_alive():
            messagebox.showinfo("Zeeguu Bot", "stop eerst de bot.")
            return
        if self.update_rel is None:
            self.btn_update.configure(state="disabled")
            self.upd_text.set("zoeken...")
            threading.Thread(target=self.check_updates, args=(False,), daemon=True).start()
            return
        if not messagebox.askyesno("Zeeguu Bot", "Update naar " + str(self.update_rel.get("tag_name", "")) + " installeren?"):
            return
        self.btn_update.configure(state="disabled")
        self.upd_text.set("updaten...")
        threading.Thread(target=self.do_update, daemon=True).start()

    def do_update(self):
        rel = self.update_rel
        try:
            res = updater.apply_update(rel, self.log)
        except Exception as e:
            lines = str(e).splitlines()
            self.log("update mislukt: " + (lines[0] if lines else type(e).__name__))
            bot_mod.file_log(traceback.format_exc())
            self.q.put(("upd", rel, "update mislukt, probeer opnieuw"))
            return
        self.q.put(("updated", res))

    def handle_updated(self, res):
        self.update_rel = None
        self.btn_update.configure(text="Zoek updates", state="normal")
        if res == "restart":
            self.upd_text.set("update klaar, herstart nodig")
            if messagebox.askyesno("Zeeguu Bot", "Update klaar. Nu opnieuw starten?"):
                self.restart()
        elif res == "installer":
            self.upd_text.set("installer gestart")
            txt = "De installer is gestart. Zeeguu Bot sluit nu af."
            if sys.platform == "darwin":
                txt += "\n\nSleep Zeeguu Bot in het venster naar Apps en kies Vervang."
            messagebox.showinfo("Zeeguu Bot", txt)
            self.on_close()
        else:
            self.upd_text.set("download staat in je browser")
            messagebox.showinfo("Zeeguu Bot", "De downloadpagina is geopend in je browser.")

    def restart(self):
        self.stop.set()
        self.save_settings()
        bot_mod.close()
        if getattr(sys, "frozen", False):
            cmd = [sys.executable] + sys.argv[1:]
        else:
            cmd = [sys.executable, os.path.abspath(__file__)] + sys.argv[1:]
        subprocess.Popen(cmd)
        self.root.destroy()

    def open_chrome(self):
        url = self.url.get().strip()
        if not url:
            return
        if "://" not in url:
            url = "https://" + url
            self.url.set(url)
        self.save_settings()
        self.btn_open.configure(state="disabled")
        self.status.set("chrome openen...")

        def work():
            try:
                bot_mod.open_browser(url)
                self.log("chrome open. log in bij zeeguu, kies leessnelheid en klik Start.")
                self.q.put(("status", "wacht op jou: log in"))
            except Exception as e:
                lines = str(e).splitlines()
                self.log("fout: " + (lines[0] if lines else type(e).__name__))
                bot_mod.file_log(traceback.format_exc())
                self.q.put(("status", "chrome starten mislukt"))
            self.q.put(("idle",))

        threading.Thread(target=work, daemon=True).start()

    def start(self):
        if self.worker and self.worker.is_alive():
            return
        if not bot_mod.alive():
            messagebox.showinfo("Zeeguu Bot", "klik eerst 'Open Chrome' en log in.")
            return
        self.save_settings()
        bot_mod.WPM = self.get_wpm()
        self.stop.clear()
        self.set_running(True)
        self.status.set("bezig...")
        self.worker = threading.Thread(target=self.run_bot, args=(bool(self.shuffle.get()), self.get_minutes()), daemon=True)
        self.worker.start()

    def run_bot(self, shuffle, max_minutes):
        try:
            res = bot_mod.run(shuffle, max_minutes)
            if res == "done":
                self.q.put(("status", "klaar"))
            elif res == "stopped":
                self.q.put(("status", "gestopt"))
            else:
                self.q.put(("status", "gestopt: " + str(res)))
        except Exception as e:
            lines = str(e).splitlines()
            self.log("fout: " + (lines[0] if lines else type(e).__name__))
            bot_mod.file_log(traceback.format_exc())
            self.q.put(("status", "fout, zie log"))
        self.q.put(("idle",))

    def stop_run(self):
        self.stop.set()
        self.status.set("stoppen...")

    def on_close(self):
        self.stop.set()
        self.save_settings()
        bot_mod.file_log("sessie einde")
        bot_mod.close()
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
