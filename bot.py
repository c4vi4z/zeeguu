import os, sys, re, time, stat, platform, zipfile, shutil, ssl, subprocess, random, threading, traceback
import urllib.request, urllib.error
from selenium import webdriver
from selenium.common.exceptions import StaleElementReferenceException
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service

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

APP_VERSION = "1.0.0"
INSTALLER_API = 99

# ---------------------------------------------------------------- site config
LIST_URL = "https://www.zeeguu.org/articles/bookmarked"

# saved articles are clickable divs (no href). styled-components hash suffix changes,
# so match on the class prefix only.
ROW_SELECTOR = "div[class*='SavedArticleRowsc__Row']"
ROW_CLICK_SELECTOR = "[class*='SavedArticleRowsc__Content']"   # text part, not the remove button
SCROLLER_SELECTOR = "#scrollHolder"                            # main scroll container
ARTICLE_URL_PART = "/read/article"

# ---------------------------------------------------------------- reading behaviour (app sliders change these)
SCROLL_MIN = 2.0      # seconds between scrolls
SCROLL_MAX = 8.0
END_MIN = 3.0         # seconds to linger at the end of an article
END_MAX = 8.0
SCROLL_PX = (120, 420)
BACK_SCROLL_CHANCE = 0.08
LIST_WAIT = 25
REPORT_EVERY = 300

VERSION = "153.0.8010.52"
DL_URL = "https://storage.googleapis.com/chrome-for-testing-public/{v}/{p}/{name}-{p}.zip"

log = print
stop = threading.Event()
driver = None
last_report = 0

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
        file_log("scrollpauze " + str(SCROLL_MIN) + "-" + str(SCROLL_MAX) + "s, einde artikel " + str(END_MIN) + "-" + str(END_MAX) + "s")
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

# scrolls #scrollHolder (fallback: window / biggest inner scroller).
# returns [atBottom, scrollTop, scrollHeight]
SCROLL_JS = """
const delta = arguments[0];
const sel = arguments[1];
function scroller() {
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
const s = scroller();
s.scrollBy({top: delta, left: 0, behavior: 'smooth'});
const atBottom = (s.scrollTop + s.clientHeight) >= (s.scrollHeight - 8);
return [atBottom, s.scrollTop, s.scrollHeight];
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


def tick(deadline):
    global last_report
    now = time.time()
    if now - last_report >= REPORT_EVERY:
        last_report = now
        left = max(0, int((deadline - now) / 60))
        log("nog ongeveer " + str(left) + " min")


def read_article(deadline):
    pause(random.uniform(2.5, 5))
    log("  " + driver.current_url)

    stuck = 0
    last_top = -1
    while time.time() < deadline:
        check()
        tick(deadline)
        px = random.randint(*SCROLL_PX)
        if random.random() < BACK_SCROLL_CHANCE:
            px = -random.randint(40, 160)
        try:
            at_bottom, top, height = driver.execute_script(SCROLL_JS, px, SCROLLER_SELECTOR)
        except Exception:
            at_bottom, top, height = False, last_top, 0

        if px > 0 and at_bottom:
            log("  einde artikel")
            pause(min(rand_between(END_MIN, END_MAX), max(0, deadline - time.time())))
            return
        if px > 0 and abs(top - last_top) < 2:
            stuck += 1
            if stuck >= 4:
                log("  scrollen blijft hangen, volgende")
                return
        else:
            stuck = 0
        last_top = top
        pause(min(rand_between(SCROLL_MIN, SCROLL_MAX), max(0, deadline - time.time())))


def run(minutes, shuffle):
    global last_report
    if not alive():
        raise RuntimeError("browser is niet open")
    deadline = time.time() + minutes * 60
    last_report = time.time()
    n = 0
    try:
        rows = go_to_list()
        if not rows:
            log("geen opgeslagen artikelen gevonden. ben je ingelogd?")
            return "error"
        count = len(rows)
        log(str(count) + " opgeslagen artikelen, lezen voor " + str(int(minutes)) + " min")
        while time.time() < deadline:
            order = list(range(count))
            if shuffle:
                random.shuffle(order)
            for i in order:
                if time.time() >= deadline:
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
                read_article(deadline)
            if time.time() >= deadline:
                break
            rows = go_to_list()
            if rows:
                count = len(rows)
            log("lijst opnieuw")
    except Stopped:
        log("gestopt")
        return "stopped"
    log("tijd om. " + str(n) + " artikelen geopend")
    return "done"
