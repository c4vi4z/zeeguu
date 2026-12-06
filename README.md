# zeeguubot

reads your saved zeeguu articles for a set amount of time: opens each bookmarked article, scrolls a bit every few seconds, moves to the next.

## use

1. open the app, click **1. Open Chrome**, log in to zeeguu
2. set minutes (and shuffle if wanted)
3. click **3. Start**

settings (scroll pauses, end-of-article pause, dark mode) live under **Instellingen**.

## install from source

- windows: double-click `install.bat`
- mac / linux: `./install.sh` (add `--uninstall` to remove)
- or just run `python app.py`, it makes its own venv and installs selenium

## build packaged app

`python build.py` (windows: needs Inno Setup 6 for the installer; mac: makes a dmg). linux uses `install.sh`.

## release layout (for the updater)

github releases on `REPO` in `updater.py`. tag like `v1.0.1`. assets:

- `code.zip` containing `app.py`, `bot.py`, `updater.py`, optional `meta.json` (`{"installer_version": 1}`)
- `ZeeguuBot-Setup.exe` (windows), `ZeeguuBot-arm64.dmg` / `ZeeguuBot-x86_64.dmg` (mac)

bump `APP_VERSION` in `bot.py` for every release.

## site selectors

all in `bot.py`, top: `ROW_SELECTOR`, `ROW_CLICK_SELECTOR`, `SCROLLER_SELECTOR`, `ARTICLE_URL_PART`. if zeeguu changes its markup, fix there.
