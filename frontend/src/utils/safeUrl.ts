// 物件網址來自爬蟲與手動輸入，打開前再確認一次只會是 http／https：
// javascript: 網址一旦被 window.open 打開，會在本站執行並讀走 localStorage 的登入 token。
// 後端也會擋，這裡是第二道，防的是舊資料或繞過 API 寫進去的值。
export function safeExternalUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
    if (!parsed.hostname) return null;
    return parsed.href;
  } catch {
    return null;
  }
}

// noopener：外部網頁拿不到 window.opener，不能把本站分頁偷換成釣魚頁
export function openExternal(url: string | null | undefined): void {
  const safe = safeExternalUrl(url);
  if (safe) window.open(safe, "_blank", "noopener,noreferrer");
}
