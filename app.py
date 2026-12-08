import os
import re
import shutil
import tempfile
from urllib.parse import urlparse, quote
from flask import Flask, render_template, request, jsonify, Response, stream_with_context
import yt_dlp

app = Flask(__name__)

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


def prepare_cookies(tmpdir: str) -> str | None:
    cookies_content = os.environ.get("COOKIES_TXT", "").strip()
    if cookies_content:
        cookie_path = os.path.join(tmpdir, "cookies.txt")
        with open(cookie_path, "w", encoding="utf-8") as f:
            f.write(cookies_content)
        return cookie_path

    if os.path.exists("cookies.txt"):
        cookie_path = os.path.join(tmpdir, "cookies.txt")
        shutil.copyfile("cookies.txt", cookie_path)
        return cookie_path

    return None


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/health")
def health():
    return jsonify({"status": "ok"}), 200


@app.route("/api/download", methods=["POST"])
def download_video():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()

    if not url or not is_allowed_url(url):
        return jsonify({
            "error": "الرجاء إدخال رابط صحيح من إنستغرام أو فيسبوك."
        }), 400

    tmpdir = tempfile.mkdtemp(prefix="dl_")
    try:
        ydl_opts = {
            "format": "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b",
            "merge_output_format": "mp4",
            "outtmpl": os.path.join(tmpdir, "%(id)s.%(ext)s"),
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "max_filesize": 150 * 1024 * 1024,
            "socket_timeout": 20,
            "retries": 2,
        }

        cookie_file = prepare_cookies(tmpdir)
        if cookie_file:
            ydl_opts["cookiefile"] = cookie_file

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)

        downloaded_files = [
            f for f in os.listdir(tmpdir)
            if f != "cookies.txt" and not f.endswith((".part", ".ytdl", ".tmp"))
        ]

        if not downloaded_files:
            shutil.rmtree(tmpdir, ignore_errors=True)
            return jsonify({
                "error": "لم يتم العثور على فيديو قابل للتحميل (أو قد يتجاوز حجمه 150 ميجابايت)."
            }), 404

        filepath = os.path.join(tmpdir, downloaded_files[0])
        ext = os.path.splitext(downloaded_files[0])[1].lstrip(".") or "mp4"

        raw_id = str(info.get("id") or "video")
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", raw_id) or "video"

        raw_title = info.get("title") or f"video_{safe_id}"
        clean_title = re.sub(r'[\\/*?:"<>|\r\n]+', "_", raw_title).strip()[:60]
        if not clean_title:
            clean_title = f"video_{safe_id}"

        final_name = f"{clean_title}.{ext}"
        encoded_name = quote(final_name)
        ascii_fallback = f"video_{safe_id}.{ext}"
        file_size = os.path.getsize(filepath)

        def generate():
            try:
                with open(filepath, "rb") as f:
                    while True:
                        chunk = f.read(64 * 1024)
                        if not chunk:
                            break
                        yield chunk
            finally:
                shutil.rmtree(tmpdir, ignore_errors=True)

        headers = {
            "Content-Disposition": (
                f'attachment; filename="{ascii_fallback}"; '
                f"filename*=UTF-8''{encoded_name}"
            ),
            "X-File-Name": encoded_name,
            "Content-Length": str(file_size),
        }

        return Response(
            stream_with_context(generate()),
            mimetype="video/mp4" if ext == "mp4" else "application/octet-stream",
            headers=headers,
        )

    except yt_dlp.utils.DownloadError as e:
        shutil.rmtree(tmpdir, ignore_errors=True)
        err_msg = str(e).lower()
        if any(k in err_msg for k in ("login", "cookies", "sign in", "429", "rate-limit")):
            return jsonify({
                "error": "المنصة تطلب تسجيل دخول أو قيّدت السيرفر مؤقتاً. أضف COOKIES_TXT في إعدادات Render."
            }), 403
        return jsonify({
            "error": "تعذّر تحميل الفيديو. تأكد أن الفيديو عام والرابط صحيح."
        }), 400
    except Exception:
        shutil.rmtree(tmpdir, ignore_errors=True)
        return jsonify({
            "error": "حدث خطأ غير متوقع في الخادم أثناء معالجة الفيديو."
        }), 500