import os, sys, re, time, stat, platform, zipfile, shutil, ssl, subprocess, random, threading, traceback
import urllib.request, urllib.error
from selenium import webdriver
from selenium.common.exceptions import StaleElementReferenceException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service

try:
    from wordfreq import zipf_frequency
except Exception:
    zipf_frequency = None

try:
    import certifi
    ssl_ctx = ssl.create_default_context(cafile=certifi.where())
except Exception:
    ssl_ctx = ssl.create_default_context()

FROZEN = getattr(sys, "frozen", False)
if FROZEN:
    RES = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    if sys.platform.startswith("win"):
        PARENT = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "ZeeguuBot")
    elif sys.platform == "darwin":
        PARENT = os.path.expanduser("~/Library/Application Support/ZeeguuBot")
    else:
        PARENT = os.path.join(os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")), "zeeguubot")
    BASE = os.path.join(PARENT, "app")
else:
    RES = os.path.dirname(os.path.abspath(__file__))
    BASE = RES
    PARENT = os.path.dirname(BASE)
PROFILE = os.path.join(PARENT, "chrome-profile")
LOG_PATH = os.path.join(PARENT, "zeeguubot.log")
os.makedirs(BASE, exist_ok=True)

APP_VERSION = "1.0.1"
INSTALLER_API = 99

# ---------------------------------------------------------------- site config
LIST_URL = "https://www.zeeguu.org/articles/bookmarked"

# saved articles are clickable divs (no href). styled-components hash suffix changes,
# so match on the class prefix only.
ROW_SELECTOR = "div[class*='SavedArticleRowsc__Row']"
ROW_CLICK_SELECTOR = "[class*='SavedArticleRowsc__Content']"   # text part, not the remove button
SCROLLER_SELECTOR = "#scrollHolder"                            # main scroll container
ARTICLE_URL_PART = "/read/article"

# words in the article text. guess: zeeguu wraps every word in a <z-tag> element.
# if the log says "geen klikbare woorden", inspect one word in devtools and fix this.
WORD_SELECTOR = "z-tag, [class*='TranslatableWord'], [class*='translatable-word']"
# CEFR level -> zipf frequency cutoff (wordfreq scale, log10 of occurrences per billion words).
# a word counts as hard for a level when 0 < zipf < cutoff, so a lower level means more words qualify.
# rough vocabulary-size estimates: A1 ~ beyond the 600 most common words, A2 ~ 1.3k, B1 ~ 2.5k,
# B2 ~ 4.5k, C1 ~ 9k, C2 ~ 18k. tweak to taste.
LEVELS = {"A1": 5.2, "A2": 4.8, "B1": 4.5, "B2": 4.1, "C1": 3.7, "C2": 3.3}
LANGS = ("da", "de", "en", "es", "fi", "fr", "it", "nl", "pl", "pt", "ru", "sv")
STRIP_CHARS = ".,;:!?\"'()[]{}\u00ab\u00bb\u201c\u201d\u201e\u2018\u2019"

# ---------------------------------------------------------------- reading behaviour (app settings change these)
WPM = 200             # reading speed, words per minute. time per article = words / WPM
WORD_RATE = 2.0       # difficult words to click per 100 words (0 = never)
WORD_MIN_LEN = 4      # ignore words shorter than this
WORD_LEVEL = "B2"     # a word is "hard" when its estimated level is this or higher: A1 A2 B1 B2 C1 C2
WORD_LANG = "auto"    # article language code for the frequency list, or "auto" to detect
WORD_PAUSE = (1.5, 3.5)   # seconds "reading" the translation after a click
END_MIN = 3.0         # seconds to linger at the end of an article
END_MAX = 8.0
MIN_ARTICLE_SECS = 20
MAX_ARTICLE_SECS = 900
SCROLL_PX = (120, 420)
BACK_SCROLL_CHANCE = 0.08
LIST_WAIT = 25

VERSION = "153.0.8010.52"
DL_URL = "https://storage.googleapis.com/chrome-for-testing-public/{v}/{p}/{name}-{p}.zip"

log = print
stop = threading.Event()
driver = None

SYSTEM_BROWSER = False
system = platform.system()
machine = platform.machine().lower()
arm = machine in ("arm64", "aarch64")
if system == "Linux":
    if arm or machine.startswith("arm"):
        SYSTEM_BROWSER = True
        PLAT = "linux-arm"
    else:
        PLAT = "linux64"
elif system == "Darwin":
    PLAT = "mac-arm64" if arm else "mac-x64"
elif system == "Windows":
    PLAT = "win64" if sys.maxsize > 2**32 else "win32"
else:
    raise RuntimeError("niet ondersteund os: " + system)

IS_WIN = PLAT.startswith("win")
NOWIN = subprocess.CREATE_NO_WINDOW if IS_WIN else 0

if PLAT.startswith("mac"):
    CHROME_REL = os.path.join("Google Chrome for Testing.app", "Contents", "MacOS", "Google Chrome for Testing")
elif IS_WIN:
    CHROME_REL = "chrome.exe"
else:
    CHROME_REL = "chrome"

CHROME_DIR = os.path.join(PARENT, "chrome-" + PLAT)
DRIVER_DIR = os.path.join(PARENT, "chromedriver-" + PLAT)
CHROME_BIN = os.path.join(CHROME_DIR, CHROME_REL)
DRIVER_BIN = os.path.join(DRIVER_DIR, "chromedriver.exe" if IS_WIN else "chromedriver")


class Stopped(Exception):
    pass


# ---------------------------------------------------------------- logging / debug

def file_log(text):
    try:
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 1000000:
            old = LOG_PATH + ".old"
            if os.path.exists(old):
                os.remove(old)
            os.replace(LOG_PATH, old)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(text) + "\n")
    except Exception:
        pass


dbg = file_log


def tail_file(path, n):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.readlines()[-n:]
    except OSError:
        return []


def hook_threads():
    def hook(args):
        file_log("thread fout: " + "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))
    threading.excepthook = hook


def debug_info():
    try:
        file_log("==== sessie start ====")
        file_log("versie " + APP_VERSION + ", installer api " + str(INSTALLER_API))
        file_log("os " + platform.platform() + ", machine " + platform.machine())
        if system == "Darwin":
            file_log("macos " + platform.mac_ver()[0])
        file_log("python " + sys.version.split()[0] + ", frozen " + str(FROZEN))
        file_log("plat " + PLAT + ", systeem browser " + str(SYSTEM_BROWSER))
        file_log("BASE " + BASE)
        file_log("PARENT " + PARENT)
        file_log("chrome " + CHROME_BIN + " bestaat " + str(os.path.exists(CHROME_BIN)))
        file_log("driver " + DRIVER_BIN + " bestaat " + str(os.path.exists(DRIVER_BIN)))
        file_log("profiel " + PROFILE + " bestaat " + str(os.path.isdir(PROFILE)))
        file_log("wpm " + str(WPM) + ", moeilijke woorden per 100: " + str(WORD_RATE) + ", niveau " + WORD_LEVEL + ", taal " + WORD_LANG + ", min lengte " + str(WORD_MIN_LEN) + ", wordfreq " + str(zipf_frequency is not None) + ", einde artikel " + str(END_MIN) + "-" + str(END_MAX) + "s")
    except Exception as e:
        file_log("debug info mislukt: " + type(e).__name__)


def log_versions():
    for path in (CHROME_BIN, DRIVER_BIN):
        if IS_WIN and path == CHROME_BIN:
            continue
        name = os.path.basename(path)
        try:
            out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL, creationflags=NOWIN)
            file_log("versie " + name + ": " + (out.stdout.strip() or out.stderr.strip()))
        except subprocess.TimeoutExpired:
            file_log("versie " + name + ": timeout na 15s")
        except Exception as e:
            file_log("versie " + name + " fout: " + type(e).__name__ + " " + str(e))
    if not IS_WIN:
        try:
            out = subprocess.run(["file", CHROME_BIN], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
            file_log("file: " + out.stdout.strip())
        except Exception:
            pass


def check():
    if stop.is_set():
        raise Stopped()


def pause(secs):
    end = time.time() + secs
    while time.time() < end:
        check()
        time.sleep(0.1)


def rand_between(a, b):
    return random.uniform(min(a, b), max(a, b))


# ---------------------------------------------------------------- chrome for testing

def extract_zip(zip_path, dest):
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            target = os.path.join(dest, info.filename)
            if info.is_dir():
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                if os.path.lexists(target):
                    os.remove(target)
                os.symlink(zf.read(info).decode(), target)
                continue
            with zf.open(info) as src, open(target, "wb") as out:
                out.write(src.read())
            if mode:
                os.chmod(target, stat.S_IMODE(mode) | stat.S_IRUSR | stat.S_IWUSR)


def download(name, check_path):
    if os.path.exists(check_path):
        return
    url = DL_URL.format(v=VERSION, p=PLAT, name=name)
    zip_path = os.path.join(PARENT, name + "-" + PLAT + ".zip")
    log(name + " downloaden (eenmalig)...")

    try:
        resp = urllib.request.urlopen(url, context=ssl_ctx, timeout=60)
    except urllib.error.HTTPError as e:
        raise RuntimeError(
            "download mislukt (" + str(e.code) + "). versie " + VERSION + " bestaat misschien niet meer. "
            "zoek een nieuwe op https://googlechromelabs.github.io/chrome-for-testing/"
            "known-good-versions-with-downloads.json en pas VERSION aan in bot.py"
        )
    except urllib.error.URLError as e:
        raise RuntimeError("geen verbinding of certificaat probleem: " + str(e.reason))

    total = int(resp.headers.get("Content-Length") or 0)
    done = 0
    mark = 0
    with open(zip_path, "wb") as f:
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if total > 0:
                pct = done * 100 // total
                if pct >= mark + 20:
                    mark = pct - pct % 20
                    log("  " + str(pct) + "%")
    resp.close()

    log(name + " uitpakken...")
    extract_zip(zip_path, PARENT)
    os.remove(zip_path)


def find_system_browser():
    browser = None
    for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable"):
        p = shutil.which(name)
        if p:
            browser = p
            break
    drv = None
    for name in ("chromedriver", "chromium-chromedriver"):
        p = shutil.which(name)
        if p:
            drv = p
            break
    if drv is None:
        for p in ("/usr/lib/chromium/chromedriver", "/usr/lib/chromium-browser/chromedriver", "/usr/lib64/chromium/chromedriver"):
            if os.path.exists(p):
                drv = p
                break
    return browser, drv


def ensure_browser():
    global CHROME_BIN, DRIVER_BIN
    if SYSTEM_BROWSER:
        browser, drv = find_system_browser()
        if not browser or not drv:
            raise RuntimeError(
                "chromium of chromedriver ontbreekt. installeer met: sudo apt install chromium chromium-driver "
                "(of: sudo apt install chromium-browser chromium-chromedriver)"
            )
        CHROME_BIN = browser
        DRIVER_BIN = drv
        return
    download("chrome", CHROME_BIN)
    download("chromedriver", DRIVER_BIN)
    if not IS_WIN:
        os.chmod(CHROME_BIN, 0o755)
        os.chmod(DRIVER_BIN, 0o755)
        helper = os.path.join(CHROME_DIR, "chrome_crashpad_handler")
        if os.path.exists(helper):
            os.chmod(helper, 0o755)


def alive():
    if driver is None:
        return False
    try:
        driver.title
        return True
    except Exception:
        return False


def clean_locks():
    for name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        p = os.path.join(PROFILE, name)
        try:
            if os.path.lexists(p):
                os.remove(p)
        except OSError:
            pass


def kill_old_chrome():
    try:
        if IS_WIN:
            ps = (
                "Get-CimInstance Win32_Process -Filter \"name='chrome.exe'\" | "
                "Where-Object { $_.ExecutablePath -like '" + CHROME_DIR + "*' } | "
                "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
            )
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=NOWIN, timeout=20,
            )
        else:
            subprocess.run(["pkill", "-f", PROFILE], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    except Exception as e:
        file_log("oude chrome opruimen mislukt: " + type(e).__name__)


def open_browser(url):
    global driver
    if not alive():
        ensure_browser()
        file_log("browser start, chrome " + CHROME_BIN)
        log_versions()
        opts = Options()
        opts.binary_location = CHROME_BIN
        opts.add_argument("--user-data-dir=" + PROFILE)
        opts.add_argument("--force-device-scale-factor=1")
        opts.add_argument("--start-maximized")
        if SYSTEM_BROWSER:
            opts.add_argument("--no-sandbox")
            opts.add_argument("--disable-dev-shm-usage")
        last_err = None
        for attempt in range(2):
            file_log("poging " + str(attempt + 1))
            kill_old_chrome()
            clean_locks()
            time.sleep(1)
            service = Service(DRIVER_BIN, log_output=os.path.join(BASE, "chromedriver.log"))
            try:
                driver = webdriver.Chrome(service=service, options=opts)
                last_err = None
                break
            except Exception as e:
                driver = None
                last_err = e
                file_log("chrome start fout: " + type(e).__name__ + " " + str(e)[:600])
                for line in tail_file(os.path.join(BASE, "chromedriver.log"), 25):
                    file_log("  chromedriver.log: " + line.rstrip())
                log("chrome start mislukt, opnieuw proberen...")
        if last_err is not None:
            raise RuntimeError(
                "chrome starten mislukt. details in zeeguubot.log (" + type(last_err).__name__ + ")"
            )
        try:
            driver.maximize_window()
        except Exception:
            pass
        file_log("browser open")
    driver.get(url)


def close():
    global driver
    if driver is not None:
        try:
            driver.quit()
        except Exception:
            pass
        driver = None


# ---------------------------------------------------------------- page helpers

# finds the main scroll container: sel, else window, else biggest inner scroller
SCROLLER_FN = """
function scroller(sel) {
  const h = document.querySelector(sel);
  if (h && h.scrollHeight > h.clientHeight + 50) return h;
  const de = document.scrollingElement || document.documentElement;
  if (de.scrollHeight > de.clientHeight + 50) return de;
  let best = null, bs = 0;
  for (const el of document.querySelectorAll('div,main,section,article')) {
    const o = getComputedStyle(el).overflowY;
    if ((o === 'auto' || o === 'scroll') && el.clientHeight > 200 &&
        el.scrollHeight > el.clientHeight + 50 && el.scrollHeight > bs) {
      best = el; bs = el.scrollHeight;
    }
  }
  return best || de;
}
"""

# args: delta, scroller selector. returns [atBottom, scrollTop, scrollHeight, clientHeight]
SCROLL_JS = SCROLLER_FN + """
const s = scroller(arguments[1]);
s.scrollBy({top: arguments[0], left: 0, behavior: 'smooth'});
return [(s.scrollTop + s.clientHeight) >= (s.scrollHeight - 8), s.scrollTop, s.scrollHeight, s.clientHeight];
"""

# args: scroller selector, word selector. counts words and tags every word element with data-zb.
# returns [wordCount, [[idx, text], ...]]
ANALYZE_JS = """
const h = document.querySelector(arguments[0]) || document.body;
let words = 0;
for (const p of h.querySelectorAll('p')) {
  const n = (p.innerText || '').trim().split(/\\s+/).filter(Boolean).length;
  if (n >= 8) words += n;
}
if (words === 0) words = (h.innerText || '').trim().split(/\\s+/).filter(Boolean).length;
const out = [];
let i = 0;
h.querySelectorAll(arguments[1]).forEach(el => {
  const t = (el.textContent || '').trim();
  if (t && t.length < 40) { el.setAttribute('data-zb', i); out.push([i, t]); i++; }
});
if (out.length > 0 && words < out.length * 0.5) words = out.length;
return [words, out];
"""

# args: scroller selector, [idx...]. returns idx values currently in the middle 60% of the viewport
VISIBLE_JS = SCROLLER_FN + """
const s = scroller(arguments[0]);
const root = (s === document.documentElement || s === document.scrollingElement);
const top = root ? 0 : s.getBoundingClientRect().top;
const bottom = root ? window.innerHeight : s.getBoundingClientRect().bottom;
const lo = top + (bottom - top) * 0.2, hi = top + (bottom - top) * 0.8;
return arguments[1].filter(i => {
  const el = document.querySelector('[data-zb="' + i + '"]');
  if (!el) return false;
  const b = el.getBoundingClientRect();
  return b.top >= lo && b.bottom <= hi;
});
"""


def click(el):
    try:
        el.click()
    except StaleElementReferenceException:
        raise
    except Exception:
        driver.execute_script("arguments[0].click();", el)


def get_rows(wait=LIST_WAIT):
    end = time.time() + wait
    while time.time() < end:
        check()
        rows = []
        try:
            for r in driver.find_elements(By.CSS_SELECTOR, ROW_SELECTOR):
                try:
                    if r.is_displayed():
                        rows.append(r)
                except StaleElementReferenceException:
                    continue
        except Exception:
            pass
        if rows:
            return rows
        pause(1)
    return []


def go_to_list():
    driver.get(LIST_URL)
    pause(1.5)
    return get_rows()


def open_row(i):
    rows = get_rows()
    if i >= len(rows):
        return False
    row = rows[i]
    try:
        label = (row.text or "").strip().split("\n")[0][:70]
    except Exception:
        label = "?"
    inner = row.find_elements(By.CSS_SELECTOR, ROW_CLICK_SELECTOR)
    target = inner[0] if inner else row
    driver.execute_script("arguments[0].scrollIntoView({block:'center'});", target)
    pause(random.uniform(0.6, 1.5))
    log("open " + str(i + 1) + ": " + label)
    click(target)
    end = time.time() + 15
    while time.time() < end:
        check()
        if ARTICLE_URL_PART in driver.current_url:
            return True
        pause(0.4)
    log("  artikel ging niet open")
    return False


def analyze_article():
    words, cands = driver.execute_script(ANALYZE_JS, SCROLLER_SELECTOR, WORD_SELECTOR)
    return int(words), cands


def detect_lang(texts):
    """guess the article language: the one where the words have the highest mean frequency."""
    sample = []
    for t in texts:
        w = t.strip().strip(STRIP_CHARS).lower()
        if w.isalpha():
            sample.append(w)
        if len(sample) >= 120:
            break
    if len(sample) < 10:
        return None
    best, best_score = None, 0.0
    for lang in LANGS:
        try:
            score = sum(zipf_frequency(w, lang) for w in sample) / len(sample)
        except Exception:
            continue
        if score > best_score:
            best, best_score = lang, score
    if best_score < 2.0:
        return None
    return best


def pick_words(cands, words):
    """choose which words to click. returns ({idx: word}, info text).

    with wordfreq: words whose frequency says they are WORD_LEVEL or harder (rarer = likelier).
    without it, or if the language is unknown: long words only."""
    if WORD_RATE <= 0:
        return {}, ""
    clean = []
    seen = set()
    for idx, text in cands:
        w = text.strip().strip(STRIP_CHARS)
        if len(w) < WORD_MIN_LEN:
            continue
        if not re.fullmatch(r"[^\W\d_]+(?:[-'\u2019][^\W\d_]+)?", w):
            continue
        key = w.lower()
        if key in seen:
            continue
        seen.add(key)
        clean.append((idx, w))
    if not clean:
        return {}, "geen geschikte woorden"

    eligible = []
    info = ""
    lang = None
    if zipf_frequency is not None:
        lang = WORD_LANG if WORD_LANG in LANGS else detect_lang([t for _, t in cands])
    if lang is not None:
        cutoff = LEVELS.get(WORD_LEVEL, LEVELS["B2"])
        for idx, w in clean:
            try:
                z = zipf_frequency(w.lower(), lang)
            except Exception:
                continue
            # z == 0: not in the list at all, probably a name or a typo, so skip
            if 0 < z < cutoff:
                eligible.append((idx, w, cutoff - z + 0.5))
        info = "taal " + lang + ", niveau " + WORD_LEVEL + ": " + str(len(eligible)) + " woorden komen in aanmerking"
    else:
        for idx, w in clean:
            if len(w) >= max(WORD_MIN_LEN, 8):
                eligible.append((idx, w, float(len(w) ** 2)))
        if zipf_frequency is None:
            info = "wordfreq ontbreekt, ik kies lange woorden (pip install wordfreq)"
        else:
            info = "taal niet herkend, ik kies lange woorden"
    if not eligible:
        return {}, info

    n = int(round(words / 100.0 * WORD_RATE * random.uniform(0.7, 1.3)))
    n = max(1, min(n, len(eligible)))
    pool = eligible[:]
    picks = {}
    for _ in range(n):
        k = random.choices(range(len(pool)), weights=[p[2] for p in pool])[0]
        idx, w, _ = pool.pop(k)
        picks[idx] = w
    return picks, info


def click_word(idx, word):
    try:
        el = driver.find_element(By.CSS_SELECTOR, "[data-zb='" + str(idx) + "']")
        log("  woord: " + word)
        click(el)
        pause(rand_between(*WORD_PAUSE))
        ActionChains(driver).send_keys(Keys.ESCAPE).perform()
        pause(0.4)
    except StaleElementReferenceException:
        pass
    except Stopped:
        raise
    except Exception as e:
        file_log("woord klik mislukt: " + type(e).__name__ + " " + str(e)[:200])


def read_article(global_deadline):
    """read one article for words/WPM seconds. returns seconds spent."""
    t0 = time.time()
    pause(random.uniform(2.5, 5))
    log("  " + driver.current_url)

    words, cands = 0, []
    for attempt in range(3):
        try:
            words, cands = analyze_article()
        except Exception as e:
            file_log("analyse mislukt: " + type(e).__name__)
        if words >= 30:
            break
        pause(3)

    if words > 0:
        target = words / max(1.0, float(WPM)) * 60.0 * random.uniform(0.9, 1.15)
    else:
        target = 60.0
    target = max(MIN_ARTICLE_SECS, min(MAX_ARTICLE_SECS, target))
    picks, pick_info = pick_words(cands, words)
    log("  " + str(words) + " woorden, lezen ~" + str(int(target)) + "s, " + str(len(picks)) + " moeilijke woorden")
    if WORD_RATE > 0 and not cands:
        log("  geen klikbare woorden gevonden (WORD_SELECTOR in bot.py klopt misschien niet)")
    elif pick_info:
        log("  " + pick_info)
    t_end = t0 + target
    if global_deadline is not None:
        t_end = min(t_end, global_deadline)

    planned = dict(picks)
    stuck = 0
    last_top = -1
    px = random.randint(*SCROLL_PX)
    remaining_dist = None
    while time.time() < t_end:
        check()
        px = random.randint(*SCROLL_PX)
        if random.random() < BACK_SCROLL_CHANCE:
            px = -random.randint(40, 160)
        try:
            at_bottom, top, height, client = driver.execute_script(SCROLL_JS, px, SCROLLER_SELECTOR)
            remaining_dist = max(1.0, height - client - top)
        except Exception:
            at_bottom, top, remaining_dist = False, last_top, None

        if px > 0 and at_bottom:
            log("  einde artikel")
            pause(min(rand_between(END_MIN, END_MAX), max(0, t_end - time.time()) + 3))
            return time.time() - t0
        if px > 0 and abs(top - last_top) < 2:
            stuck += 1
            if stuck >= 4:
                log("  scrollen blijft hangen, volgende")
                return time.time() - t0
        else:
            stuck = 0
        last_top = top

        # pace so the bottom is reached around t_end
        left = max(0.0, t_end - time.time())
        if remaining_dist:
            wait = left / remaining_dist * abs(px) * random.uniform(0.6, 1.4)
        else:
            wait = 3.0
        wait = max(0.8, min(20.0, wait))

        settle = min(1.0, wait)
        pause(settle)
        if planned:
            try:
                vis = driver.execute_script(VISIBLE_JS, SCROLLER_SELECTOR, list(planned.keys()))
            except Exception:
                vis = []
            if vis:
                idx = vis[0]
                click_word(idx, planned.pop(idx))
        pause(max(0.0, min(wait - settle, t_end - time.time())))
    return time.time() - t0


def run(shuffle, max_minutes):
    if not alive():
        raise RuntimeError("browser is niet open")
    t_start = time.time()
    deadline = t_start + max_minutes * 60 if max_minutes > 0 else None
    n = 0
    try:
        rows = go_to_list()
        if not rows:
            log("geen opgeslagen artikelen gevonden. ben je ingelogd?")
            return "error"
        count = len(rows)
        if deadline is None:
            log(str(count) + " opgeslagen artikelen, lezen op " + str(int(WPM)) + " woorden per minuut")
        else:
            log(str(count) + " opgeslagen artikelen, " + str(int(WPM)) + " wpm, maximaal " + str(int(max_minutes)) + " min")
        while True:
            order = list(range(count))
            if shuffle:
                random.shuffle(order)
            for i in order:
                if deadline is not None and time.time() >= deadline:
                    break
                rows = go_to_list()
                if not rows:
                    log("lijst is leeg, stop")
                    return "error"
                if i >= len(rows):
                    continue
                if not open_row(i):
                    continue
                n += 1
                spent = read_article(deadline)
                log("  klaar na " + str(int(spent)) + "s")
            if deadline is None or time.time() >= deadline:
                break
            rows = go_to_list()
            if rows:
                count = len(rows)
            log("lijst opnieuw")
    except Stopped:
        log("gestopt")
        return "stopped"
    log("klaar. " + str(n) + " artikelen, " + str(int((time.time() - t_start) / 60)) + " min")
    return "done"
