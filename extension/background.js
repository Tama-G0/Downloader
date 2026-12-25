const APP = "http://127.0.0.1:17654";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function running() {
  try {
    const r = await fetch(`${APP}/ping`, { signal: AbortSignal.timeout(1000) });
    return (await r.json()).app === "artia";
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

async function send(url, referer) {
  if (!(await ensureApp())) throw new Error("Artia Downloader tidak terbuka");
  const headers = { "User-Agent": navigator.userAgent };
  if (/^https?:/.test(referer || "")) headers.Referer = referer.split("#")[0];
  const cookies = await chrome.cookies.getAll({ url }).catch(() => []);
  if (cookies.length) headers.Cookie = cookies.map((c) => `${c.name}=${c.value}`).join("; ");
  const r = await fetch(`${APP}/add`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ items: [{ url, headers }] }),
    signal: AbortSignal.timeout(3000),
  });
  if (!r.ok) throw new Error(`Artia Downloader menjawab ${r.status}`);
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

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() =>
    chrome.contextMenus.create({
      id: "artia",
      title: "Unduh dengan Artia Downloader",
      contexts: ["link", "image", "video", "audio"],
    })
  );
});

chrome.contextMenus.onClicked.addListener(async (info) => {
  const url = info.linkUrl || info.srcUrl;
  if (!/^https?:/.test(url || "")) return badge(false);
  await send(url, info.pageUrl).then(() => badge(true), () => badge(false));
});
