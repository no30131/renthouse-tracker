// 等時圈地圖的物件 popup。Leaflet 的 bindPopup(字串) 會直接設成 innerHTML，
// 物件標題、行政區來自爬蟲（房東自填），原樣放進去就能執行任意 JS、讀走 localStorage 的登入 token。
// 所以每個插進 HTML 的值都要經過 escapeHtml，也不用 inline 事件屬性（點擊事件由頁面在 popupopen 時掛上）。

export interface PopupHouse {
  id: string;
  title: string;
  district: string | null;
  rent_price: number | null;
  size_ping: number | null;
  min_distance_km: number | null;
  min_commute_mins: number | null;
}

const HTML_ESCAPES: Record<string, string> = {
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
};

export function escapeHtml(value: unknown): string {
  return String(value).replace(/[&<>"']/g, (ch) => HTML_ESCAPES[ch]);
}

// 頁面用這個 selector 找到「查看詳情」連結並掛點擊事件
export const DETAIL_LINK_SELECTOR = "a[data-house-detail]";

export function buildPopupHtml(house: PopupHouse, baseUrl: string): string {
  const priceHtml = house.rent_price
    ? `<span style="font-weight:700;color:#059669;">$${escapeHtml(house.rent_price.toLocaleString())}</span>`
    : "";
  const sizeHtml = house.size_ping
    ? `<span style="color:#777;font-size:12px;">${escapeHtml(house.size_ping)} 坪</span>`
    : "";
  const districtHtml = house.district
    ? `<div style="font-size:11px;color:#888;margin-bottom:5px;">${escapeHtml(house.district)}</div>`
    : "";
  const commuteHtml = (house.min_distance_km != null || house.min_commute_mins != null)
    ? `<div style="display:flex;gap:10px;align-items:center;margin-bottom:8px;padding:5px 8px;background:#f0fdf4;border-radius:6px;">
        ${house.min_distance_km != null ? `<span style="font-size:11px;color:#059669;font-weight:600;">📍 ${escapeHtml(Number(house.min_distance_km).toFixed(1))} km</span>` : ""}
        ${house.min_commute_mins != null ? `<span style="font-size:11px;color:#059669;font-weight:600;">🚗 約 ${escapeHtml(house.min_commute_mins)} 分鐘</span>` : ""}
      </div>`
    : "";
  const detailHref = escapeHtml(`${baseUrl}houses/${encodeURIComponent(house.id)}`);
  return `
    <div style="font-family:-apple-system,sans-serif;min-width:170px;max-width:230px;">
      <div style="font-weight:700;font-size:13px;line-height:1.3;margin-bottom:4px;color:#1a1a1a;">${escapeHtml(house.title)}</div>
      ${districtHtml}
      <div style="display:flex;gap:8px;align-items:center;margin-bottom:8px;">${priceHtml}${sizeHtml ? `&nbsp;${sizeHtml}` : ""}</div>
      ${commuteHtml}
      <a href="${detailHref}" data-house-detail style="display:block;text-align:center;padding:5px 0;background:#10B981;color:#fff;border-radius:7px;font-size:12px;font-weight:600;text-decoration:none;">查看詳情</a>
    </div>
  `;
}
