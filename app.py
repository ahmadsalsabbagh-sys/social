import json
import os
import re
import shutil
import subprocess
import time
import uuid
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from flask import Flask, render_template, request, jsonify, send_file
import yt_dlp

app = Flask(__name__)

CACHE_DIR = "/tmp/dl_cache"
os.makedirs(CACHE_DIR, exist_ok=True)
MAX_CACHE_BYTES = 220 * 1024 * 1024
CACHE_TTL_SECONDS = 600

ALLOWED_DOMAINS = (
    "instagram.com",
    "instagr.am",
    "facebook.com",
    "fb.watch",
    "fb.com",
)


def is_allowed_url(url: str) -> bool:
    try:
        parsed = urlparse(url.strip())
        if parsed.scheme not in ("http", "https"):
            return False
        host = (parsed.hostname or "").lower()
        return any(host == d or host.endswith("." + d) for d in ALLOWED_DOMAINS)
    except Exception:
        return False


def detect_platform(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if "insta" in host:
        return "Instagram"
    return "Facebook"


def get_cookies_file(tmpdir: str) -> str | None:
    cookies_content = os.environ.get("COOKIES_TXT", "").strip()
    if cookies_content:
        path = os.path.join(tmpdir, "cookies.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(cookies_content)
        return path
    if os.path.exists("cookies.txt"):
        path = os.path.join(tmpdir, "cookies.txt")
        shutil.copyfile("cookies.txt", path)
        return path
    return None


def cleanup_cache() -> None:
    now = time.time()
    entries = []
    total_size = 0
    for name in os.listdir(CACHE_DIR):
        full = os.path.join(CACHE_DIR, name)
        try:
            mtime = os.path.getmtime(full)
            if now - mtime > CACHE_TTL_SECONDS:
                if os.path.isdir(full):
                    shutil.rmtree(full, ignore_errors=True)
                else:
                    os.remove(full)
                continue
            size = 0
            if os.path.isdir(full):
                for r, _, fs in os.walk(full):
                    for fn in fs:
                        size += os.path.getsize(os.path.join(r, fn))
            else:
                size = os.path.getsize(full)
            total_size += size
            entries.append((mtime, size, full))
        except Exception:
            pass

    if total_size > MAX_CACHE_BYTES:
        entries.sort(key=lambda x: x[0])
        for _, size, full in entries:
            if total_size <= MAX_CACHE_BYTES:
                break
            try:
                if os.path.isdir(full):
                    shutil.rmtree(full, ignore_errors=True)
                else:
                    os.remove(full)
                total_size -= size
            except Exception:
                pass


def fetch_thumbnail_to_cache(thumb_url: str, token: str) -> str | None:
    if not thumb_url or not thumb_url.startswith(("http://", "https://")):
        return None
    try:
        req = Request(
            thumb_url,
            headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)"},
        )
        with urlopen(req, timeout=8) as resp:
            data = resp.read(2 * 1024 * 1024 + 1)
        if len(data) > 2 * 1024 * 1024 or not data:
            return None
        out_path = os.path.join(CACHE_DIR, f"thumb_{token}.jpg")
        with open(out_path, "wb") as f:
            f.write(data)
        return f"/api/thumb/{token}"
    except Exception:
        return None


def format_duration(seconds) -> str:
    if not seconds:
        return ""
    try:
        sec = int(float(seconds))
        mins, rem = divmod(sec, 60)
        hrs, mins = divmod(mins, 60)
        if hrs:
            return f"{hrs}:{mins:02d}:{rem:02d}"
        return f"{mins}:{rem:02d}"
    except Exception:
        return ""


def ffprobe_streams(filepath: str) -> tuple[str | None, str | None, str | None]:
    try:
        res = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", filepath],
            capture_output=True,
            text=True,
            timeout=20,
        )
        info = json.loads(res.stdout or "{}")
        vcodec, pix_fmt, acodec = None, None, None
        for s in info.get("streams", []):
            if s.get("codec_type") == "video" and not vcodec:
                vcodec = (s.get("codec_name") or "").lower()
                pix_fmt = (s.get("pix_fmt") or "").lower()
            elif s.get("codec_type") == "audio" and not acodec:
                acodec = (s.get("codec_name") or "").lower()
        return vcodec, pix_fmt, acodec
    except Exception:
        return None, None, None


def ensure_ios_compatible_mp4(src_path: str, dst_path: str) -> None:
    vcodec, pix_fmt, acodec = ffprobe_streams(src_path)
    video_ok = (vcodec == "h264") and (pix_fmt in ("yuv420p", "yuvj420p", "", None))
    audio_ok = acodec in ("aac", None)

    if video_ok and audio_ok:
        cmd = ["ffmpeg", "-y", "-i", src_path, "-c", "copy", "-movflags", "+faststart", dst_path]
    elif video_ok and not audio_ok:
        cmd = ["ffmpeg", "-y", "-i", src_path, "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", dst_path]
    else:
        cmd = [
            "ffmpeg", "-y", "-i", src_path,
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-threads", "2", dst_path
        ]
    subprocess.run(cmd, check=True, capture_output=True, timeout=150)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/health")
def health():
    return jsonify({"status": "ok"}), 200


@app.route("/api/thumb/<token>")
def serve_thumb(token):
    if not re.fullmatch(r"[a-f0-9]{16,32}", token):
        return "", 404
    path = os.path.join(CACHE_DIR, f"thumb_{token}.jpg")
    if not os.path.isfile(path):
        return "", 404
    return send_file(path, mimetype="image/jpeg")


@app.route("/api/preview", methods=["POST"])
def preview_video():
    cleanup_cache()
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()

    if not url or not is_allowed_url(url):
        return jsonify({"error": "الرجاء إدخال رابط صحيح من إنستغرام أو فيسبوك."}), 400

    token = uuid.uuid4().hex
    tmp_cookie_dir = os.path.join(CACHE_DIR, f"tmp_{token}")
    os.makedirs(tmp_cookie_dir, exist_ok=True)
    try:
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "playlist_items": "1",
            "skip_download": True,
            "socket_timeout": 15,
        }
        cookie_file = get_cookies_file(tmp_cookie_dir)
        if cookie_file:
            ydl_opts["cookiefile"] = cookie_file

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

        if isinstance(info, dict) and "entries" in info and info["entries"]:
            info = info["entries"][0]

        thumb_url = fetch_thumbnail_to_cache(info.get("thumbnail"), token)
        platform = detect_platform(url)
        uploader = info.get("uploader") or info.get("channel") or info.get("uploader_id") or platform
        title = (info.get("title") or info.get("description") or "فيديو جاهز للتحميل").strip()
        if len(title) > 130:
            title = title[:127] + "..."

        return jsonify({
            "title": title,
            "uploader": str(uploader),
            "duration": format_duration(info.get("duration")),
            "platform": platform,
            "thumbnail_url": thumb_url,
        })
    except yt_dlp.utils.DownloadError as e:
        err_msg = str(e).lower()
        if any(k in err_msg for k in ("login", "cookies", "sign in", "429", "rate-limit")):
            return jsonify({"error": "المنصة تطلب تسجيل دخول أو قيّدت السيرفر مؤقتاً (تحتاج COOKIES_TXT في Render)."}), 403
        return jsonify({"error": "تعذّر قراءة الرابط. تأكد أنه فيديو عام وصحيح."}), 400
    except Exception:
        return jsonify({"error": "حدث خطأ أثناء جلب معاينة الفيديو."}), 500
    finally:
        shutil.rmtree(tmp_cookie_dir, ignore_errors=True)


@app.route("/api/prepare", methods=["POST"])
def prepare_download():
    cleanup_cache()
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    media_type = (data.get("type") or "mp4").lower()

    if media_type not in ("mp4", "mp3"):
        media_type = "mp4"

    if not url or not is_allowed_url(url):
        return jsonify({"error": "الرجاء إدخال رابط صحيح من إنستغرام أو فيسبوك."}), 400

    token = uuid.uuid4().hex
    job_dir = os.path.join(CACHE_DIR, token)
    os.makedirs(job_dir, exist_ok=True)

    try:
        ydl_opts = {
            "outtmpl": os.path.join(job_dir, "%(id)s.%(ext)s"),
            "noplaylist": True,
            "playlist_items": "1",
            "quiet": True,
            "no_warnings": True,
            "max_filesize": 150 * 1024 * 1024,
            "socket_timeout": 20,
            "retries": 2,
        }

        if media_type == "mp3":
            ydl_opts["format"] = "ba/b"
            ydl_opts["postprocessors"] = [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }]
        else:
            ydl_opts["format"] = (
                "bv*[vcodec!^=vp9][vcodec!^=vp09][vcodec!^=av01][ext=mp4]+ba[ext=m4a]/"
                "bv*[vcodec!^=vp9][vcodec!^=vp09][vcodec!^=av01]+ba/"
                "b[ext=mp4]/"
                "bv*+ba/b"
            )
            ydl_opts["format_sort"] = ["vcodec:h264", "lang", "quality", "res", "fps", "hdr:12", "acodec:aac"]
            ydl_opts["merge_output_format"] = "mp4"

        cookie_file = get_cookies_file(job_dir)
        if cookie_file:
            ydl_opts["cookiefile"] = cookie_file

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)

        if isinstance(info, dict) and "entries" in info and info["entries"]:
            info = info["entries"][0]

        downloaded_files = [
            f for f in os.listdir(job_dir)
            if f not in ("cookies.txt", "meta.json") and not f.endswith((".part", ".ytdl", ".tmp"))
        ]

        if not downloaded_files:
            shutil.rmtree(job_dir, ignore_errors=True)
            return jsonify({"error": "لم يتم العثور على فيديو في هذا الرابط."}), 404

        raw_path = os.path.join(job_dir, downloaded_files[0])
        raw_id = str(info.get("id") or "media")
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", raw_id) or "media"
        raw_title = info.get("title") or f"media_{safe_id}"
        clean_title = re.sub(r'[\\/*?:"<>|\r\n]+', "_", raw_title).strip()[:50] or f"media_{safe_id}"

        if media_type == "mp4":
            final_path = os.path.join(job_dir, f"ios_{safe_id}.mp4")
            ensure_ios_compatible_mp4(raw_path, final_path)
            if os.path.exists(raw_path) and raw_path != final_path:
                os.remove(raw_path)
            ext = "mp4"
            mimetype = "video/mp4"
        else:
            final_path = raw_path
            ext = os.path.splitext(raw_path)[1].lstrip(".") or "mp3"
            mimetype = "audio/mpeg"

        download_name = f"{clean_title}.{ext}"
        size_mb = round(os.path.getsize(final_path) / (1024 * 1024), 2)

        with open(os.path.join(job_dir, "meta.json"), "w", encoding="utf-8") as mf:
            json.dump({
                "filepath": final_path,
                "download_name": download_name,
                "mimetype": mimetype,
            }, mf)

        return jsonify({
            "download_url": f"/api/file/{token}",
            "filename": download_name,
            "size_mb": size_mb,
        })
    except yt_dlp.utils.DownloadError as e:
        shutil.rmtree(job_dir, ignore_errors=True)
        err_msg = str(e).lower()
        if any(k in err_msg for k in ("login", "cookies", "sign in", "429", "rate-limit")):
            return jsonify({"error": "المنصة تطلب تسجيل دخول أو قيّدت السيرفر مؤقتاً (أضف COOKIES_TXT)."}), 403
        return jsonify({"error": "تعذّر التحميل. تأكد أن الفيديو عام وصحيح."}), 400
    except Exception:
        shutil.rmtree(job_dir, ignore_errors=True)
        return jsonify({"error": "حدث خطأ أثناء معالجة الملف في السيرفر."}), 500


@app.route("/api/file/<token>")
def serve_media(token):
    if not re.fullmatch(r"[a-f0-9]{16,32}", token):
        return "Not found", 404
    meta_path = os.path.join(CACHE_DIR, token, "meta.json")
    if not os.path.isfile(meta_path):
        return "Expired or not found", 404
    with open(meta_path, "r", encoding="utf-8") as mf:
        meta = json.load(mf)
    if not os.path.isfile(meta["filepath"]):
        return "File missing", 404
    return send_file(
        meta["filepath"],
        mimetype=meta["mimetype"],
        as_attachment=True,
        download_name=meta["download_name"],
        conditional=True,
    )