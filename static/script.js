const previewForm = document.getElementById("previewForm");
const urlInput = document.getElementById("videoUrl");
const pasteBtn = document.getElementById("pasteBtn");
const previewBtn = document.getElementById("previewBtn");
const previewBtnText = document.getElementById("previewBtnText");
const previewSpinner = document.getElementById("previewSpinner");
const statusAlert = document.getElementById("statusAlert");

const previewCard = document.getElementById("previewCard");
const avatarLetter = document.getElementById("avatarLetter");
const postAuthor = document.getElementById("postAuthor");
const postPlatform = document.getElementById("postPlatform");
const postDuration = document.getElementById("postDuration");
const postThumb = document.getElementById("postThumb");
const mediaFallback = document.getElementById("mediaFallback");
const postTitle = document.getElementById("postTitle");

const dlMp4Btn = document.getElementById("dlMp4Btn");
const dlMp3Btn = document.getElementById("dlMp3Btn");
const mp4ActionText = document.getElementById("mp4ActionText");
const mp3ActionText = document.getElementById("mp3ActionText");
const dlProgressBox = document.getElementById("dlProgressBox");

let activeUrl = "";

pasteBtn.addEventListener("click", async () => {
  try {
    const text = await navigator.clipboard.readText();
    if (text) urlInput.value = text.trim();
  } catch {
    showAlert("اضغط مطولاً داخل خانة الرابط واختر لصق.");
  }
});

function showAlert(msg) {
  statusAlert.textContent = msg;
  statusAlert.className = "alert error";
}

function clearAlert() {
  statusAlert.className = "alert hidden";
}

function setPreviewLoading(loading) {
  previewBtn.disabled = loading;
  previewSpinner.classList.toggle("hidden", !loading);
  previewBtnText.textContent = loading ? "جاري جلب المعاينة..." : "عرض المعاينة";
}

previewForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const url = urlInput.value.trim();
  if (!url) return;

  clearAlert();
  dlProgressBox.className = "dl-progress hidden";
  setPreviewLoading(true);

  try {
    const res = await fetch("/api/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url })
    });
    const data = await res.json();
    if (!res.ok) {
      showAlert(data.error || "تعذّر جلب المعاينة.");
      previewCard.classList.add("hidden");
      return;
    }

    activeUrl = url;
    const authorName = data.uploader || "creator";
    avatarLetter.textContent = authorName.charAt(0).toUpperCase();
    postAuthor.textContent = authorName;
    postPlatform.textContent = data.platform;
    postDuration.textContent = data.duration || "فيديو";
    postTitle.textContent = data.title || "";

    if (data.thumbnail_url) {
      postThumb.src = data.thumbnail_url;
      postThumb.classList.remove("hidden");
      mediaFallback.classList.add("hidden");
    } else {
      postThumb.classList.add("hidden");
      mediaFallback.classList.remove("hidden");
    }

    previewCard.classList.remove("hidden");
  } catch {
    showAlert("تعذّر الاتصال بالسيرفر. إذا كان الموقع نائماً على Render انتظر 30 ثانية وجرب مرة أخرى.");
  } finally {
    setPreviewLoading(false);
  }
});

async function startMediaDownload(type) {
  if (!activeUrl) return;
  dlMp4Btn.disabled = true;
  dlMp3Btn.disabled = true;
  if (type === "mp4") mp4ActionText.textContent = "جاري التجهيز...";
  if (type === "mp3") mp3ActionText.textContent = "جاري التحويل...";

  dlProgressBox.className = "dl-progress info";
  dlProgressBox.textContent = type === "mp4"
    ? "جاري تجهيز الفيديو بصيغة H.264 المتوافقة مع الآيفون... قد يستغرق 15-40 ثانية."
    : "جاري استخراج الصوت بصيغة MP3...";

  try {
    const res = await fetch("/api/prepare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: activeUrl, type })
    });
    const data = await res.json();
    if (!res.ok) {
      dlProgressBox.className = "dl-progress error";
      dlProgressBox.textContent = data.error || "فشل تجهيز الملف.";
      return;
    }

    dlProgressBox.className = "dl-progress success";
    dlProgressBox.innerHTML = `
      <div><strong>جاهز!</strong> الحجم: ${data.size_mb} MB</div>
      <div>في الآيفون: بعد التنزيل افتح الملف من التنزيلات واضغط مشاركة &larr; حفظ الفيديو.</div>
      <a class="fallback-link" href="${data.download_url}" download>حفظ / تنزيل الملف الآن (${type.toUpperCase()})</a>
    `;
    window.location.assign(data.download_url);
  } catch {
    dlProgressBox.className = "dl-progress error";
    dlProgressBox.textContent = "حدث خطأ في الاتصال بالخادم أثناء تجهيز الملف.";
  } finally {
    dlMp4Btn.disabled = false;
    dlMp3Btn.disabled = false;
    mp4ActionText.textContent = "تحميل";
    mp3ActionText.textContent = "تحميل";
  }
}

dlMp4Btn.addEventListener("click", () => startMediaDownload("mp4"));
dlMp3Btn.addEventListener("click", () => startMediaDownload("mp3"));