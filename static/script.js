const form = document.getElementById("downloadForm");
const urlInput = document.getElementById("videoUrl");
const pasteBtn = document.getElementById("pasteBtn");
const submitBtn = document.getElementById("submitBtn");
const btnText = submitBtn.querySelector(".btn-text");
const spinner = document.getElementById("spinner");
const statusBox = document.getElementById("statusBox");

function showStatus(message, type) {
  statusBox.textContent = message;
  statusBox.className = `status-box ${type}`;
}

function setLoading(isLoading) {
  submitBtn.disabled = isLoading;
  urlInput.disabled = isLoading;
  spinner.classList.toggle("hidden", !isLoading);
  btnText.textContent = isLoading ? "جاري المعالجة..." : "تحميل الفيديو";
}

pasteBtn.addEventListener("click", async () => {
  try {
    const text = await navigator.clipboard.readText();
    if (text) urlInput.value = text.trim();
  } catch {
    showStatus("اضغط مطولاً داخل خانة الرابط واختر لصق.", "info");
  }
});

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const url = urlInput.value.trim();

  if (!url) {
    showStatus("الرجاء وضع رابط الفيديو أولاً.", "error");
    return;
  }

  setLoading(true);
  showStatus("جاري سحب الفيديو وتجهيزه... قد يستغرق الأمر من 10 إلى 40 ثانية.", "info");

  try {
    const response = await fetch("/api/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });

    if (!response.ok) {
      let errorMessage = "فشل تحميل الفيديو.";
      try {
        const errData = await response.json();
        if (errData.error) errorMessage = errData.error;
      } catch {
      }
      showStatus(errorMessage, "error");
      return;
    }

    const blob = await response.blob();
    const headerName = response.headers.get("X-File-Name");
    let filename = "video.mp4";
    if (headerName) {
      try {
        filename = decodeURIComponent(headerName);
      } catch {
        filename = "video.mp4";
      }
    }

    const blobUrl = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = blobUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();

    setTimeout(() => URL.revokeObjectURL(blobUrl), 10000);
    showStatus("تم تجهيز الفيديو وبدأ التحميل على جهازك!", "success");
  } catch {
    showStatus("تعذّر الاتصال بالخادم. إذا كان الموقع نائماً على Render انتظر 30 ثانية وجرب مرة أخرى.", "error");
  } finally {
    setLoading(false);
  }
});