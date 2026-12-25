const box = document.getElementById("capture");
const status = document.getElementById("status");

chrome.storage.local.get("capture").then(({ capture = true }) => (box.checked = capture));
box.addEventListener("change", () => chrome.storage.local.set({ capture: box.checked }));

fetch("http://127.0.0.1:17654/ping", { signal: AbortSignal.timeout(1500) })
  .then((r) => r.json())
  .then((d) => {
    if (d.app !== "artia") throw new Error();
    status.textContent = "Terhubung ke aplikasi.";
  })
  .catch(() => {
    status.textContent = "Artia Downloader sedang tertutup. Ia dibuka otomatis saat ada unduhan.";
  });

const video = document.getElementById("video");
chrome.tabs.query({ active: true, currentWindow: true }).then(([tab]) => {
  video.disabled = !/^https?:/.test(tab?.url || "");
  video.addEventListener("click", () => {
    chrome.runtime.sendMessage({ video: tab.url });
    video.textContent = "Dikirim ke Artia Downloader";
    video.disabled = true;
  });
});
