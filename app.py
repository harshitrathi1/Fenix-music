# -*- coding: utf-8 -*-
"""
Music + Video Downloader Telegram bot
  * Song search (3-5 results) and playback inside Telegram (no external app)
  * YouTube (long videos + Shorts) and Instagram (posts, reels, stories*) video / MP3 download
  * Pluggable music APIs: Custom API (your own, via JSON config), Audius, Deezer previews, optional YouTube audio
  * Files are cached by Telegram file_id so repeats are instant
  (* Stories, private and age-restricted content need logged-in cookies: send cookies.txt to the bot with /setcookies)
"""
import os
import re
import sys
import json
import time
import html
import random
import shutil
import sqlite3
import logging
import tempfile
import threading
import urllib.parse
from collections import OrderedDict

import requests
import telebot
from telebot import types, apihelper
from telebot.apihelper import ApiTelegramException
from flask import Flask

try:
    import yt_dlp
except Exception:
    yt_dlp = None
FFMPEG = shutil.which("ffmpeg")
if not FFMPEG:
    try:
        import imageio_ffmpeg
        _exe = imageio_ffmpeg.get_ffmpeg_exe()
        _bin = os.path.join(os.environ.get("DATA_DIR", "."), "bin")
        os.makedirs(_bin, exist_ok=True)
        _link = os.path.join(_bin, "ffmpeg")
        if not os.path.exists(_link):
            try:
                os.symlink(_exe, _link)
            except OSError:
                shutil.copy2(_exe, _link)
        FFMPEG = _bin
    except Exception:
        FFMPEG = None

# =====================================================================
# CONFIG  (environment variables override the defaults)
# =====================================================================
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN environment variable is required; set it in your hosting provider.")
OWNER_IDS = [int(x) for x in os.environ.get("OWNER_IDS", "6234374746").replace(" ", "").split(",") if x.isdigit()]
DATA_DIR = os.environ.get("DATA_DIR", ".")
DB_PATH = os.path.join(DATA_DIR, "music_video_bot.db")
COOKIES_PATH = os.path.join(DATA_DIR, "cookies.txt")
PROXY = os.environ.get("PROXY_URL", "")                         # optional: residential proxy for YouTube/Instagram
MAX_UPLOAD = 49 * 1024 * 1024                                     # Telegram bot upload limit is 50 MB
MAX_VIDEO_MIN = int(os.environ.get("MAX_VIDEO_MIN", "60"))
MAX_AUDIO_MIN = int(os.environ.get("MAX_AUDIO_MIN", "45"))
MAX_PARALLEL = int(os.environ.get("MAX_PARALLEL", "2"))           # simultaneous downloads (protects the free server)
RESULTS = 5
APP_NAME = "FusionMusicBot"
ENABLE_YT_MUSIC = os.environ.get("ENABLE_YT_MUSIC", "0") == "1"  # YouTube audio as a music source (off by default)
EXTRA_DOMAINS = {d.strip().lower() for d in os.environ.get("EXTRA_DOMAINS", "").split(",") if d.strip()}
CUSTOM_API_PATH = os.path.join(DATA_DIR, "custom_music_api.json")

os.makedirs(DATA_DIR, exist_ok=True)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("mvbot")

if os.environ.get("COOKIES_TXT"):                                 # cookies can also be provided as an env var
    with open(COOKIES_PATH, "w", encoding="utf-8") as _f:
        _f.write(os.environ["COOKIES_TXT"])

apihelper.READ_TIMEOUT = 300
apihelper.CONNECT_TIMEOUT = 20
bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML", threaded=True, num_threads=8)
SEM = threading.Semaphore(MAX_PARALLEL)
ACTIVE = set()
TMP_BASE = os.path.join(tempfile.gettempdir(), "mvbot")

# =====================================================================
# DATABASE (users, download log, Telegram file_id cache)
# =====================================================================
LOCK = threading.RLock()
conn = sqlite3.connect(DB_PATH, check_same_thread=False, isolation_level=None, timeout=30)
conn.row_factory = sqlite3.Row
conn.executescript("""
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS users(tg_id INTEGER PRIMARY KEY, name TEXT, username TEXT, joined INTEGER);
CREATE TABLE IF NOT EXISTS downloads(id INTEGER PRIMARY KEY AUTOINCREMENT, tg_id INTEGER, kind TEXT, ref TEXT, ts INTEGER);
CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY, file_id TEXT, ftype TEXT, ts INTEGER);
""")


def db(sql, args=()):
    with LOCK:
        return conn.execute(sql, args).fetchall()


def touch_user(u):
    with LOCK:
        conn.execute("INSERT OR IGNORE INTO users(tg_id,name,username,joined) VALUES(?,?,?,?)",
                     (u.id, ((u.first_name or "") + " " + (getattr(u, "last_name", None) or "")).strip(), u.username or "", int(time.time())))


def cache_get(key):
    r = db("SELECT file_id, ftype FROM cache WHERE key=?", (key,))
    return (r[0]["file_id"], r[0]["ftype"]) if r else None


def cache_put(key, file_id, ftype):
    with LOCK:
        conn.execute("INSERT OR REPLACE INTO cache(key,file_id,ftype,ts) VALUES(?,?,?,?)", (key, file_id, ftype, int(time.time())))


def cache_drop(key):
    with LOCK:
        conn.execute("DELETE FROM cache WHERE key=?", (key,))


def log_dl(uid, kind, ref):
    with LOCK:
        conn.execute("INSERT INTO downloads(tg_id,kind,ref,ts) VALUES(?,?,?,?)", (uid, kind, str(ref)[:200], int(time.time())))


# =====================================================================
# SMALL HELPERS
# =====================================================================
def esc(s):
    return html.escape(str(s if s is not None else ""))


def fmt_dur(sec):
    sec = int(sec or 0)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)


def clip(s, n):
    s = str(s or "")
    return s if len(s) <= n else s[:n - 1] + "…"


TOKENS = OrderedDict()   # short callback tokens -> data (memory only)


def put_token(value):
    tok = "%06x" % random.randrange(16 ** 6)
    TOKENS[tok] = value
    while len(TOKENS) > 1500:
        TOKENS.popitem(last=False)
    return tok


URL_RE = re.compile(r"https?://[^\s<>\"']+")


def find_url(text):
    m = URL_RE.search(text or "")
    return m.group(0).rstrip(").,]") if m else None


def classify_url(url):
    host = urllib.parse.urlparse(url).netloc.lower().split(":")[0]
    host = re.sub(r"^(www\.|m\.|music\.)", "", host)
    if host in ("youtube.com", "youtu.be", "youtube-nocookie.com"):
        return "yt"
    if host in ("instagram.com", "instagr.am"):
        return "ig"
    if host in EXTRA_DOMAINS:
        return "other"
    return None


def dig(obj, path):
    """Read a value from nested JSON with a dotted path, list indexes allowed (e.g. data.results.0.url, urls.-1.link)."""
    cur = obj
    for part in str(path).split("."):
        if cur is None:
            return None
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


def new_tmp():
    os.makedirs(TMP_BASE, exist_ok=True)
    return tempfile.mkdtemp(prefix="job_", dir=TMP_BASE)


def friendly_error(e):
    t = str(e).lower()
    if "not a bot" in t or "sign in to confirm" in t:
        return "YouTube ne server ko bot samjha. Owner ko cookies set karni hongi (/setcookies)."
    if "login" in t or "log in" in t or "empty media response" in t or "rate-limit" in t or "cookies" in t:
        return "Ye link private hai ya Instagram login maang raha hai (stories ke liye zaroori). Owner cookies set karega to chalega."
    if "private" in t:
        return "Ye video private hai."
    if "unavailable" in t or "removed" in t or "not available" in t:
        return "Ye video available nahi hai (hata diya gaya ya aapke area me block hai)."
    if "age" in t and "restrict" in t:
        return "Ye video age-restricted hai, cookies ke bina nahi chalega."
    if "unsupported url" in t:
        return "Is link se video nahi mil raha. Post/reel/video ka sahi link bhejo."
    return "Download nahi ho paya: " + clip(re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR:", "").strip(), 160)


class TooLarge(Exception):
    pass


# =====================================================================
# MUSIC PROVIDERS
# =====================================================================
_AUDIUS = {"host": None, "t": 0}


def audius_host():
    if _AUDIUS["host"] and time.time() - _AUDIUS["t"] < 600:
        return _AUDIUS["host"]
    hosts = requests.get("https://api.audius.co", timeout=6).json().get("data") or []
    _AUDIUS["host"], _AUDIUS["t"] = random.choice(hosts), time.time()
    return _AUDIUS["host"]


def search_audius(query):
    host = audius_host()
    r = requests.get(host + "/v1/tracks/search", params={"query": query, "app_name": APP_NAME, "limit": RESULTS}, timeout=8)
    out = []
    for t in (r.json().get("data") or []):
        art = t.get("artwork") or {}
        out.append({"provider": "audius", "src": "Audius", "id": str(t["id"]), "title": t.get("title") or "Unknown",
                    "artist": (t.get("user") or {}).get("name", ""), "duration": t.get("duration") or 0,
                    "image": art.get("480x480") or art.get("150x150"),
                    "url": "%s/v1/tracks/%s/stream?app_name=%s" % (host, t["id"], APP_NAME), "preview": False})
    return out


def search_deezer(query):
    r = requests.get("https://api.deezer.com/search", params={"q": query, "limit": RESULTS}, timeout=8)
    out = []
    for t in (r.json().get("data") or []):
        if not t.get("preview"):
            continue
        out.append({"provider": "deezer", "src": "Deezer", "id": str(t["id"]), "title": t.get("title") or "Unknown",
                    "artist": (t.get("artist") or {}).get("name", ""), "duration": t.get("duration") or 0,
                    "image": (t.get("album") or {}).get("cover_medium"), "url": t["preview"], "preview": True})
    return out


def load_custom_cfg():
    raw = os.environ.get("CUSTOM_MUSIC_API", "")
    if not raw and os.path.exists(CUSTOM_API_PATH):
        raw = open(CUSTOM_API_PATH, encoding="utf-8").read()
    try:
        cfg = json.loads(raw) if raw else None
    except ValueError:
        log.warning("CUSTOM_MUSIC_API is not valid JSON")
        return None
    return cfg if isinstance(cfg, dict) and cfg.get("url") else None


def search_custom(query):
    """Your own music API, described by a JSON config (see README/guide). Nothing is hard-coded."""
    cfg = load_custom_cfg()
    if not cfg:
        return []
    url = cfg["url"].replace("{query}", urllib.parse.quote(query))
    r = requests.get(url, headers=cfg.get("headers") or {}, timeout=10)
    data = r.json()
    items = dig(data, cfg["results"]) if cfg.get("results") else data
    out = []
    for it in (items or [])[:RESULTS]:
        audio = dig(it, cfg["audio"]) if cfg.get("audio") else None
        tid = dig(it, cfg.get("id", "id"))
        if not audio and not cfg.get("detail_url"):
            continue
        out.append({"provider": "custom", "src": cfg.get("name", "API"), "id": str(tid), "title": str(dig(it, cfg.get("title", "title")) or "Unknown"),
                    "artist": str(dig(it, cfg.get("artist", "artist")) or ""), "duration": int(float(dig(it, cfg["duration"]) or 0)) if cfg.get("duration") else 0,
                    "image": dig(it, cfg["image"]) if cfg.get("image") else None, "url": audio, "preview": bool(cfg.get("preview", False))})
    return out


def custom_resolve_url(track):
    """Some APIs need a second call to get the audio link."""
    cfg = load_custom_cfg() or {}
    if track.get("url") or not cfg.get("detail_url"):
        return track.get("url")
    r = requests.get(cfg["detail_url"].replace("{id}", urllib.parse.quote(track["id"])), headers=cfg.get("headers") or {}, timeout=10)
    return dig(r.json(), cfg.get("detail_audio", "url"))


def ydl_common():
    o = {"quiet": True, "no_warnings": True, "noprogress": True, "socket_timeout": 20, "retries": 3, "fragment_retries": 3}
    if FFMPEG:
        o["ffmpeg_location"] = FFMPEG
    if os.path.exists(COOKIES_PATH):
        o["cookiefile"] = COOKIES_PATH
    if PROXY:
        o["proxy"] = PROXY
    return o


def search_yt(query):
    if not yt_dlp:
        return []
    o = ydl_common()
    o.update({"extract_flat": True, "skip_download": True})
    with yt_dlp.YoutubeDL(o) as y:
        info = y.extract_info("ytsearch%d:%s" % (RESULTS, query), download=False)
    out = []
    for e in (info.get("entries") or []):
        if not e or not e.get("id"):
            continue
        out.append({"provider": "yt", "src": "YouTube", "id": e["id"], "title": e.get("title") or "Unknown",
                    "artist": e.get("uploader") or e.get("channel") or "", "duration": e.get("duration") or 0,
                    "image": None, "url": None, "preview": False})
    return out


def search_all(query):
    provs = []
    if load_custom_cfg():
        provs.append(search_custom)
    provs += [search_audius, search_deezer]
    if ENABLE_YT_MUSIC and yt_dlp:
        provs.append(search_yt)
    results = [[] for _ in provs]

    def run(i, fn):
        try:
            results[i] = fn(query)
        except Exception as e:
            log.warning("provider %s failed: %s", fn.__name__, e)

    ths = [threading.Thread(target=run, args=(i, fn), daemon=True) for i, fn in enumerate(provs)]
    for t in ths:
        t.start()
    deadline = time.time() + 11
    for t in ths:
        t.join(max(0.1, deadline - time.time()))
    merged, seen = [], set()
    for lst in results:                      # earlier providers have priority, later ones fill the gaps
        for t in lst:
            k = (t["title"].lower().strip(), t["artist"].lower().strip())
            if k in seen:
                continue
            seen.add(k)
            merged.append(t)
            if len(merged) >= RESULTS:
                return merged
    return merged


# =====================================================================
# SENDING + DOWNLOADING
# =====================================================================
VIDEO_EXT = {".mp4", ".mkv", ".webm", ".mov", ".m4v"}
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp"}
AUDIO_EXT = {".mp3", ".m4a"}


def send_cached(chat_id, ftype, file_id, caption):
    if ftype == "video":
        bot.send_video(chat_id, file_id, caption=caption, supports_streaming=True)
    elif ftype == "audio":
        bot.send_audio(chat_id, file_id, caption=caption)
    elif ftype == "photo":
        bot.send_photo(chat_id, file_id, caption=caption)
    else:
        bot.send_document(chat_id, file_id, caption=caption)


def send_file(chat_id, path, caption, info=None, title=None, performer=None, duration=None):
    """Sends a local file the right way and returns (ftype, telegram_file_id)."""
    ext = os.path.splitext(path)[1].lower()
    caption = clip(caption, 1000)
    with open(path, "rb") as f:
        if ext in VIDEO_EXT:
            kw = {}
            for k in ("duration", "width", "height"):
                if info and info.get(k):
                    kw[k] = int(info[k])
            sent = bot.send_video(chat_id, f, caption=caption, supports_streaming=True, **kw)
            return "video", sent.video.file_id
        if ext in IMG_EXT:
            sent = bot.send_photo(chat_id, f, caption=caption)
            return "photo", sent.photo[-1].file_id
        if ext in AUDIO_EXT:
            sent = bot.send_audio(chat_id, f, caption=caption, title=title, performer=performer, duration=duration)
            return "audio", sent.audio.file_id
        sent = bot.send_document(chat_id, f, caption=caption)
        return "doc", sent.document.file_id


def ydl_opts_for(tmp, hook, ig=False):
    o = ydl_common()
    o.update({"outtmpl": os.path.join(tmp, "%(id)s.%(ext)s"), "restrictfilenames": True, "progress_hooks": [hook],
              "noplaylist": not ig})
    if ig:
        o["playlist_items"] = "1-10"
    return o


def collect_files(tmp):
    out = []
    for fn in sorted(os.listdir(tmp)):
        p = os.path.join(tmp, fn)
        if os.path.isfile(p) and not fn.endswith((".part", ".ytdl", ".json", ".temp")) and ".f" not in os.path.splitext(fn)[0][-5:]:
            out.append(p)
    return out


def clear_dir(tmp):
    for fn in os.listdir(tmp):
        try:
            os.remove(os.path.join(tmp, fn))
        except OSError:
            pass


def download_video(url, tmp, hook, ig=False):
    """Tries 720p -> 144p until every file fits into Telegram's 50 MB limit."""
    for h in (720, 480, 360, 240, 144):
        o = ydl_opts_for(tmp, hook, ig)
        o.update({
            "format": "bv*[height<=%d][ext=mp4]+ba[ext=m4a]/b[height<=%d][ext=mp4]/bv*[height<=%d]+ba/b[height<=%d]/b" % (h, h, h, h),
            "merge_output_format": "mp4", "max_filesize": MAX_UPLOAD})
        with yt_dlp.YoutubeDL(o) as y:
            info = y.extract_info(url, download=True)
        files = collect_files(tmp)
        if files and all(os.path.getsize(f) <= MAX_UPLOAD for f in files):
            return info, files
        clear_dir(tmp)
    raise TooLarge()


def download_audio(url, tmp, hook):
    o = ydl_opts_for(tmp, hook)
    if FFMPEG:
        o.update({"format": "bestaudio/best", "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "128"}]})
    else:
        o.update({"format": "bestaudio[ext=m4a]/bestaudio"})
    with yt_dlp.YoutubeDL(o) as y:
        info = y.extract_info(url, download=True)
    files = collect_files(tmp)
    if not files:
        raise RuntimeError("audio file nahi bani")
    if any(os.path.getsize(f) > MAX_UPLOAD for f in files):
        raise TooLarge()
    return info, files


def make_hook(chat_id, msg_id):
    last = [0.0]

    def hook(d):
        if d.get("status") != "downloading" or time.time() - last[0] < 3:
            return
        last[0] = time.time()
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        pct = ("%d%%" % (100 * (d.get("downloaded_bytes") or 0) / total)) if total else "..."
        try:
            bot.edit_message_text("⏬ Download ho raha hai... %s" % pct, chat_id, msg_id)
        except Exception:
            pass
    return hook


def edit_status(chat_id, msg_id, text):
    try:
        bot.edit_message_text(text, chat_id, msg_id)
    except Exception:
        pass


def drop_status(chat_id, msg_id):
    try:
        bot.delete_message(chat_id, msg_id)
    except Exception:
        pass


def start_job(chat_id, uid, fn, *args):
    if uid in ACTIVE:
        bot.send_message(chat_id, "⏳ Aapka pichla kaam abhi chal raha hai, thoda ruko.")
        return
    ACTIVE.add(uid)

    def runner():
        try:
            if not SEM.acquire(blocking=False):
                bot.send_message(chat_id, "🕒 Abhi kaafi log download kar rahe hain, aapka number aane wala hai...")
                SEM.acquire()
            try:
                fn(*args)
            finally:
                SEM.release()
        except Exception:
            log.exception("job failed")
        finally:
            ACTIVE.discard(uid)
    threading.Thread(target=runner, daemon=True).start()


_TAG = {"v": None}


def bot_tag():
    if _TAG["v"] is None:
        try:
            _TAG["v"] = "@" + bot.get_me().username
        except Exception:
            return ""
    return _TAG["v"]


def job_video(chat_id, uid, url, kind, vid, title):
    key = "%s:%s:v" % (kind, vid) if vid else None
    cap = "🎬 <b>%s</b>\n\n🤖 %s" % (esc(clip(title, 150)), bot_tag())
    if key and cache_get(key):
        fid, ft = cache_get(key)
        try:
            send_cached(chat_id, ft, fid, cap)
            log_dl(uid, "video", url)
            return
        except Exception:
            cache_drop(key)
    st = bot.send_message(chat_id, "⏳ Download shuru ho raha hai...")
    tmp = new_tmp()
    try:
        info, files = download_video(url, tmp, make_hook(chat_id, st.message_id), ig=(kind == "ig"))
        edit_status(chat_id, st.message_id, "📤 Telegram par bhej raha hoon...")
        ents = [e for e in list(info.get("entries") or []) if e]
        for i, p in enumerate(files):
            sub = ents[i] if i < len(ents) else info
            ft, fid = send_file(chat_id, p, cap, info=sub)
            if key and len(files) == 1 and ft == "video":
                cache_put(key, fid, ft)
        log_dl(uid, "video", url)
    except TooLarge:
        edit_status(chat_id, st.message_id, "❌ Ye video sabse chhoti quality me bhi 50MB se bada hai. 🎵 MP3 try karo.")
        return
    except Exception as e:
        log.warning("video job error: %s", e)
        edit_status(chat_id, st.message_id, "❌ " + esc(friendly_error(e)))
        return
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    drop_status(chat_id, st.message_id)


def job_audio(chat_id, uid, url, kind, vid, title, performer=None):
    key = "%s:%s:a" % (kind, vid) if vid else None
    cap = "🎵 <b>%s</b>\n\n🤖 %s" % (esc(clip(title, 150)), bot_tag())
    if key and cache_get(key):
        fid, ft = cache_get(key)
        try:
            send_cached(chat_id, ft, fid, cap)
            log_dl(uid, "audio", url)
            return
        except Exception:
            cache_drop(key)
    st = bot.send_message(chat_id, "⏳ MP3 ban rahi hai...")
    tmp = new_tmp()
    try:
        info, files = download_audio(url, tmp, make_hook(chat_id, st.message_id))
        edit_status(chat_id, st.message_id, "📤 Telegram par bhej raha hoon...")
        ft, fid = send_file(chat_id, files[0], cap, title=info.get("track") or info.get("title") or title,
                            performer=info.get("artist") or info.get("uploader") or performer, duration=info.get("duration"))
        if key:
            cache_put(key, fid, ft)
        log_dl(uid, "audio", url)
    except TooLarge:
        edit_status(chat_id, st.message_id, "❌ Ye audio 50MB se bada hai (bahut lamba).")
        return
    except Exception as e:
        log.warning("audio job error: %s", e)
        edit_status(chat_id, st.message_id, "❌ " + esc(friendly_error(e)))
        return
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    drop_status(chat_id, st.message_id)


def fetch_file(url, tmp, headers=None):
    with requests.get(url, stream=True, timeout=(10, 60), headers=headers or {}, allow_redirects=True) as r:
        r.raise_for_status()
        if int(r.headers.get("Content-Length") or 0) > MAX_UPLOAD:
            raise TooLarge()
        ctype = (r.headers.get("Content-Type") or "").lower()
        base = url.split("?")[0].lower()
        ext = ".m4a" if ("mp4" in ctype or "aac" in ctype or base.endswith((".m4a", ".aac", ".mp4"))) else ".mp3"
        path = os.path.join(tmp, "track" + ext)
        size = 0
        with open(path, "wb") as f:
            for chunk in r.iter_content(65536):
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise TooLarge()
                f.write(chunk)
    return path


def job_track(chat_id, uid, tr):
    key = "%s:%s" % (tr["provider"], tr["id"])
    cap = "🎵 <b>%s</b>\n👤 %s%s\n\n🤖 %s" % (esc(tr["title"]), esc(tr["artist"] or "-"),
                                          "\nℹ️ 30 second ka preview (poora gaana is source se nahi milta)" if tr.get("preview") else "", bot_tag())
    cached = cache_get(key)
    if cached:
        try:
            send_cached(chat_id, cached[1], cached[0], cap)
            log_dl(uid, "music", key)
            return
        except Exception:
            cache_drop(key)
    st = bot.send_message(chat_id, "⏳ <b>%s</b> la raha hoon..." % esc(clip(tr["title"], 60)))
    tmp = new_tmp()
    try:
        if tr["provider"] == "yt":
            info, files = download_audio("https://www.youtube.com/watch?v=" + tr["id"], tmp, make_hook(chat_id, st.message_id))
            path = files[0]
        else:
            url = custom_resolve_url(tr) if tr["provider"] == "custom" else tr["url"]
            if not url:
                raise RuntimeError("is gaane ka audio link nahi mila")
            headers = (load_custom_cfg() or {}).get("headers") if tr["provider"] == "custom" else None
            path = fetch_file(url, tmp, headers)
        ft, fid = send_file(chat_id, path, cap, title=tr["title"], performer=tr["artist"], duration=tr["duration"] or None)
        cache_put(key, fid, ft)
        log_dl(uid, "music", key)
    except TooLarge:
        edit_status(chat_id, st.message_id, "❌ Ye file 50MB se badi hai.")
        return
    except Exception as e:
        log.warning("track job error: %s", e)
        edit_status(chat_id, st.message_id, "❌ Gaana nahi la paya: " + esc(clip(str(e), 120)))
        return
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    drop_status(chat_id, st.message_id)


# =====================================================================
# PROBING A LINK + SHOWING THE CHOICE
# =====================================================================
def probe(url, kind):
    o = ydl_common()
    o.update({"skip_download": True, "noplaylist": kind != "ig"})
    with yt_dlp.YoutubeDL(o) as y:
        return y.extract_info(url, download=False)


def handle_link(m, url, mode=None):
    chat_id, uid = m.chat.id, m.from_user.id
    kind = classify_url(url)
    if not kind:
        bot.send_message(chat_id, "❌ Ye link supported nahi hai.\n\nSupported: YouTube (video + Shorts) aur Instagram (post, reel, story).")
        return
    if not yt_dlp:
        bot.send_message(chat_id, "⚠️ Server par yt-dlp install nahi hai.")
        return
    wait = bot.send_message(chat_id, "🔎 Link check kar raha hoon...")
    try:
        info = probe(url, kind)
    except Exception as e:
        edit_status(chat_id, wait.message_id, "❌ " + esc(friendly_error(e)))
        return
    drop_status(chat_id, wait.message_id)
    entries = [e for e in list(info.get("entries") or []) if e]
    title = info.get("title") or (entries[0].get("title") if entries else None) or "Video"
    dur = info.get("duration") or 0
    if info.get("is_live"):
        bot.send_message(chat_id, "❌ Live stream download nahi hoti.")
        return
    vid = None if entries else info.get("id")
    if mode == "v" and dur and dur > MAX_VIDEO_MIN * 60:
        bot.send_message(chat_id, "❌ Video %d minute se lamba hai." % MAX_VIDEO_MIN)
        return
    if mode == "a" and dur and dur > MAX_AUDIO_MIN * 60:
        bot.send_message(chat_id, "❌ Audio %d minute se lamba nahi ho sakta." % MAX_AUDIO_MIN)
        return
    if mode == "v":
        start_job(chat_id, uid, job_video, chat_id, uid, url, kind, vid, title)
        return
    if mode == "a":
        start_job(chat_id, uid, job_audio, chat_id, uid, url, kind, vid, title)
        return
    who = info.get("uploader") or info.get("channel") or ""
    cap = "🎬 <b>%s</b>\n👤 %s\n%s" % (esc(clip(title, 120)), esc(who), ("⏱ %s" % fmt_dur(dur)) if dur else
                                       ("🖼 %d items" % len(entries) if entries else ""))
    tok = put_token({"url": url, "kind": kind, "vid": vid, "title": title, "performer": who})
    if entries:
        rows = [[types.InlineKeyboardButton("⬇️ Sab download karo (%d)" % len(entries), callback_data="dl:v:" + tok)]]
    else:
        too_long = dur and dur > MAX_VIDEO_MIN * 60
        rows = [[types.InlineKeyboardButton("🎬 Video" if not too_long else "🎬 Video (bahut lamba)", callback_data="dl:v:" + tok),
                 types.InlineKeyboardButton("🎵 MP3", callback_data="dl:a:" + tok)]]
    kb = types.InlineKeyboardMarkup()
    for r in rows:
        kb.row(*r)
    thumb = info.get("thumbnail")
    if thumb:
        try:
            bot.send_photo(chat_id, thumb, caption=cap, reply_markup=kb)
            return
        except Exception:
            pass
    bot.send_message(chat_id, cap, reply_markup=kb)


# =====================================================================
# TELEGRAM HANDLERS
# =====================================================================
HELP = (
    "🎧 <b>Music + Video Bot</b>\n\n"
    "🔎 <b>Gaana sunna:</b> bas gaane ka naam likho (ya <code>/song naam</code>). 3-5 results aayenge, ek tap me yahin play.\n\n"
    "🎬 <b>Video download:</b> YouTube (lamba video ya Shorts) ya Instagram (post, reel, story) ka link bhejo, phir 🎬 Video ya 🎵 MP3 dabao.\n"
    "⚡ Seedha: <code>/video link</code> ya <code>/audio link</code>\n\n"
    "ℹ️ Telegram bot se max 50MB file jaati hai, isliye bade video ki quality apne aap kam ho jaati hai. "
    "Private ya story links ke liye owner ko cookies set karni padti hain.\n\n"
    "⚖️ Sirf apne personal use ke liye download karo, kisi ka content bina permission dobara mat bechna/upload karna."
)


def is_owner(uid):
    return uid in OWNER_IDS


@bot.message_handler(commands=["start", "help"])
def h_start(m):
    touch_user(m.from_user)
    bot.send_message(m.chat.id, HELP)


@bot.message_handler(commands=["song", "music"])
def h_song(m):
    touch_user(m.from_user)
    parts = (m.text or "").split(None, 1)
    if len(parts) < 2:
        bot.send_message(m.chat.id, "🎵 Aise likho: <code>/song Tum Hi Ho</code>")
        return
    do_search(m, parts[1].strip())


@bot.message_handler(commands=["video", "audio"])
def h_video(m):
    touch_user(m.from_user)
    cmd = (m.text or "").split()[0].lower()
    url = find_url(m.text)
    if not url:
        bot.send_message(m.chat.id, "Link bhi bhejo. Example: <code>%s https://youtube.com/shorts/xxxx</code>" % esc(cmd.split("@")[0]))
        return
    handle_link(m, url, "a" if cmd.startswith("/audio") else "v")


@bot.message_handler(commands=["stats"])
def h_stats(m):
    if not is_owner(m.from_user.id):
        return
    users = db("SELECT COUNT(*) c FROM users")[0]["c"]
    rows = db("SELECT kind, COUNT(*) c FROM downloads GROUP BY kind")
    cached = db("SELECT COUNT(*) c FROM cache")[0]["c"]
    bot.send_message(m.chat.id, "📊 <b>Stats</b>\n👥 Users: %d\n%s\n💾 Cached files: %d\n🍪 Cookies: %s\n🎞 ffmpeg: %s\n🎼 Custom API: %s | YT music: %s"
                     % (users, "\n".join("⬇️ %s: %d" % (r["kind"], r["c"]) for r in rows) or "⬇️ koi download nahi",
                        cached, "set" if os.path.exists(COOKIES_PATH) else "nahi", "ok" if FFMPEG else "nahi",
                        "on" if load_custom_cfg() else "off", "on" if ENABLE_YT_MUSIC else "off"))


@bot.message_handler(content_types=["document"])
def h_document(m):
    """Owner sends cookies.txt (caption /setcookies) or custom_music_api.json (caption /setapi)."""
    if not is_owner(m.from_user.id):
        return
    cap = (m.caption or "").strip().lower()
    if cap not in ("/setcookies", "/setapi"):
        return
    data = bot.download_file(bot.get_file(m.document.file_id).file_path)
    if cap == "/setcookies":
        with open(COOKIES_PATH, "wb") as f:
            f.write(data)
        bot.send_message(m.chat.id, "🍪 Cookies save ho gayi. Ab private/story/age-restricted links try kar sakte ho.")
    else:
        try:
            cfg = json.loads(data.decode("utf-8"))
            if not (isinstance(cfg, dict) and cfg.get("url")):
                raise ValueError
        except ValueError:
            bot.send_message(m.chat.id, "❌ Ye valid JSON config nahi hai (usme <code>url</code> hona chahiye).")
            return
        with open(CUSTOM_API_PATH, "wb") as f:
            f.write(data)
        bot.send_message(m.chat.id, "✅ Custom music API save ho gayi. Ab koi gaana search karke dekho.")


def do_search(m, query):
    chat_id = m.chat.id
    wait = bot.send_message(chat_id, "🔎 <b>%s</b> dhundh raha hoon..." % esc(clip(query, 60)))
    results = search_all(query)
    drop_status(chat_id, wait.message_id)
    if not results:
        bot.send_message(chat_id, "😕 Kuch nahi mila. Gaane ka naam artist ke saath likh ke dekho.")
        return
    tok = put_token(results)
    kb = types.InlineKeyboardMarkup()
    lines = ["🎶 <b>%s</b> ke results:\n" % esc(clip(query, 50))]
    for i, t in enumerate(results):
        tag = "30s" if t.get("preview") else t["src"]
        lines.append("%d. %s — %s (%s) [%s]" % (i + 1, esc(clip(t["title"], 40)), esc(clip(t["artist"], 25)), fmt_dur(t["duration"]), esc(tag)))
        kb.row(types.InlineKeyboardButton("▶️ %d. %s" % (i + 1, clip("%s - %s" % (t["title"], t["artist"]), 48)), callback_data="m:%s:%d" % (tok, i)))
    lines.append("\nNumber dabao, gaana yahin play ho jayega 🎧")
    bot.send_message(chat_id, "\n".join(lines), reply_markup=kb)


@bot.message_handler(func=lambda m: True, content_types=["text"])
def h_text(m):
    touch_user(m.from_user)
    txt = (m.text or "").strip()
    if not txt or txt.startswith("/"):
        return
    url = find_url(txt)
    if url:
        handle_link(m, url)
    else:
        do_search(m, txt)


@bot.callback_query_handler(func=lambda c: True)
def h_callback(c):
    uid = c.from_user.id
    chat_id = c.message.chat.id
    p = (c.data or "").split(":")
    if p[0] == "dl" and len(p) == 3:
        data = TOKENS.get(p[2])
        if not data:
            bot.answer_callback_query(c.id, "Ye button purana ho gaya. Link dobara bhejo.", show_alert=True)
            return
        bot.answer_callback_query(c.id, "Shuru ho gaya ✅")
        if p[1] == "a":
            start_job(chat_id, uid, job_audio, chat_id, uid, data["url"], data["kind"], data["vid"], data["title"], data["performer"])
        else:
            start_job(chat_id, uid, job_video, chat_id, uid, data["url"], data["kind"], data["vid"], data["title"])
    elif p[0] == "m" and len(p) == 3:
        results = TOKENS.get(p[1])
        try:
            tr = results[int(p[2])]
        except (TypeError, IndexError, ValueError):
            bot.answer_callback_query(c.id, "Ye list purani ho gayi. Dobara search karo.", show_alert=True)
            return
        bot.answer_callback_query(c.id, "Gaana la raha hoon 🎧")
        start_job(chat_id, uid, job_track, chat_id, uid, tr)
    else:
        bot.answer_callback_query(c.id)


# =====================================================================
# HEALTH SERVER + STARTUP
# =====================================================================
web = Flask(__name__)


@web.route("/")
def home():
    return "Music + Video bot is running ✅", 200


@web.route("/health")
def health():
    return {"ok": True, "time": int(time.time())}, 200


def cleanup_loop():
    while True:
        time.sleep(600)
        try:
            for d in os.listdir(TMP_BASE):
                p = os.path.join(TMP_BASE, d)
                if time.time() - os.path.getmtime(p) > 3600:
                    shutil.rmtree(p, ignore_errors=True)
        except Exception:
            pass


def run_polling():
    while True:
        try:
            bot.remove_webhook()
            log.info("polling started")
            bot.infinity_polling(timeout=30, long_polling_timeout=30)
        except Exception:
            log.exception("polling crashed, restarting in 5s")
            time.sleep(5)


def main():
    shutil.rmtree(TMP_BASE, ignore_errors=True)
    os.makedirs(TMP_BASE, exist_ok=True)
    for target in (run_polling, cleanup_loop):
        threading.Thread(target=target, daemon=True).start()
    web.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)), threaded=True)


if __name__ == "__main__":
    main()
