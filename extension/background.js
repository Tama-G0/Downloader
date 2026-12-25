const APP = "http://127.0.0.1:17654";
let latest = "";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function running() {
  try {
    const r = await fetch(`${APP}/ping`, { signal: AbortSignal.timeout(1000) });
    const app = await r.json();
    if (app.app === "artia" && app.extension) latest = app.extension;
    return app.app === "artia";
  } catch {
    return false;
  }
}

// Pastikan Artia Downloader terbuka. Kalau tertutup, minta Windows membukanya.
let opening = null;
async function ensureApp() {
  if (await running()) return true;
  opening ??= (async () => {
    try {
      await chrome.runtime.sendNativeMessage("id.artia.host", { open: true });
    } catch {
      return false; // Artia Downloader belum dipasang lewat Artia-Downloader-Setup.exe
    }
    for (let i = 0; i < 40; i++) {
      if (await running()) return true;
      await sleep(400);
    }
    return false;
  })().finally(() => (opening = null));
  return opening;
}

async function send(url, referer, video = false) {
  if (!(await ensureApp())) throw new Error("Artia Downloader tidak terbuka");
  const headers = { "User-Agent": navigator.userAgent };
  if (/^https?:/.test(referer || "")) headers.Referer = referer.split("#")[0];
  // Video YouTube publik tidak perlu login, jadi cookie akun Google tidak pernah dikirim.
  const skip = video && /(^|\.)(youtube\.com|youtu\.be)$/.test(new URL(url).hostname);
  const cookies = skip ? [] : await chrome.cookies.getAll({ url }).catch(() => []);
  if (cookies.length) headers.Cookie = cookies.map((c) => `${c.name}=${c.value}`).join("; ");
  const r = await fetch(`${APP}/add`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ items: [{ url, headers, video }] }),
    signal: AbortSignal.timeout(3000),
  });
  if (!r.ok) throw new Error(`Artia Downloader menjawab ${r.status}`);
  setTimeout(refreshSelf, 5000);
}

// Pembaruan aplikasi juga mengganti folder ekstensi ini. Muat ulang supaya versi barunya dipakai.
// Dicoba sekali per versi, karena salinan ekstensi di folder lain tidak ikut berubah.
async function refreshSelf() {
  if (!latest || latest === chrome.runtime.getManifest().version) return;
  const { tried } = await chrome.storage.local.get("tried");
  if (tried === latest) return;
  await chrome.storage.local.set({ tried: latest });
  chrome.runtime.reload();
}

function badge(ok) {
  chrome.action.setBadgeBackgroundColor({ color: ok ? "#12876F" : "#C2382B" });
  chrome.action.setBadgeText({ text: ok ? "OK" : "!" });
  setTimeout(() => chrome.action.setBadgeText({ text: "" }), 4000);
}

// File hasil kiriman formulir (POST) tidak bisa diambil ulang lewat link, jadi biarkan browser.
const posted = new Map();
chrome.webRequest.onBeforeRequest.addListener(
  (d) => {
    if (d.method === "POST") posted.set(d.url, Date.now());
    else posted.delete(d.url);
    if (posted.size > 100) posted.delete(posted.keys().next().value);
  },
  { urls: ["http://*/*", "https://*/*"], types: ["main_frame", "sub_frame"] }
);

async function take(item, url) {
  const { capture = true } = await chrome.storage.local.get("capture");
  if (!capture) return false;
  try {
    await send(url, item.referrer);
  } catch {
    return false;
  }
  await chrome.downloads.cancel(item.id).catch(() => {});
  await chrome.downloads.erase({ id: item.id }).catch(() => {});
  badge(true);
  return true;
}

// Berjalan sebelum Chrome menentukan nama file, jadi dialog "Simpan sebagai" tidak sempat muncul.
// Kalau Artia Downloader tidak bisa dihubungi, suggest() membuat Chrome mengunduh seperti biasa.
chrome.downloads.onDeterminingFilename.addListener((item, suggest) => {
  const url = item.finalUrl || item.url;
  if (!/^https?:/.test(url) || posted.has(url) || item.byExtensionId) return;
  take(item, url).then((ok) => ok || suggest(), () => suggest());
  return true;
});

chrome.runtime.onInstalled.addListener(async () => {
  await chrome.contextMenus.removeAll();
  chrome.contextMenus.create({
    id: "file",
    title: "Unduh dengan Artia Downloader",
    contexts: ["link", "image", "video", "audio"],
  });
  chrome.contextMenus.create({ id: "video", title: "Unduh video di halaman ini", contexts: ["page", "video"] });
});

const sendVideo = (url) => send(url, url, true).then(() => badge(true), () => badge(false));

chrome.runtime.onMessage.addListener((msg) => {
  if (msg.video) sendVideo(msg.video);
});

chrome.contextMenus.onClicked.addListener(async (info) => {
  if (info.menuItemId === "video") return sendVideo(info.pageUrl);
  const url = info.linkUrl || info.srcUrl;
  if (!/^https?:/.test(url || "")) return badge(false);
  await send(url, info.pageUrl).then(() => badge(true), () => badge(false));
});
