// 等時圈地圖的物件 popup：Leaflet 會把字串直接設成 innerHTML，
// 物件標題來自爬蟲（房東自填），任何欄位都不能原樣進 HTML。
import assert from "node:assert/strict";
import { test } from "node:test";
import { buildPopupHtml, escapeHtml, type PopupHouse } from "./isochronePopup.ts";

const ATTACK = `<img src=x onerror="alert(1)">'"&`;

function house(overrides: Partial<PopupHouse> = {}): PopupHouse {
  return {
    id: "00000000-0000-0000-0000-000000000001",
    title: "信義區兩房",
    district: "信義區",
    rent_price: 28000,
    size_ping: 14,
    min_distance_km: 1.23,
    min_commute_mins: 8,
    ...overrides,
  };
}

test("escapeHtml 跳脫 HTML 特殊字元", () => {
  assert.equal(escapeHtml(`<a href="x">'&`), "&lt;a href=&quot;x&quot;&gt;&#39;&amp;");
  assert.equal(escapeHtml(14), "14");
});

test("標題與行政區的 HTML 會被跳脫，不會變成標籤", () => {
  const html = buildPopupHtml(house({ title: ATTACK, district: ATTACK }), "/");
  assert.ok(!html.includes("<img"), html);
  assert.ok(!html.includes(`onerror="`), html);
  assert.equal(html.split("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;&#39;&quot;&amp;").length - 1, 2);
});

test("型別以外的值（例如被竄改成字串的坪數）也會被跳脫", () => {
  const html = buildPopupHtml(house({ size_ping: ATTACK as unknown as number }), "/");
  assert.ok(!html.includes("<img"), html);
});

function unescapeHtml(s: string): string {
  return s
    .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'").replace(/&amp;/g, "&");
}

test("不使用 inline 事件屬性，id 只會出現在編碼過的 href 裡", () => {
  const id = `x'"><script>`;
  const html = buildPopupHtml(house({ id }), "/app/");
  assert.ok(!/\son\w+=/i.test(html), html);
  assert.ok(!html.includes("<script>"), html);
  const hrefs = [...html.matchAll(/href="([^"]*)"/g)].map((m) => unescapeHtml(m[1]));
  assert.deepEqual(hrefs, [`/app/houses/${encodeURIComponent(id)}`]);
});

test("正常資料照常顯示", () => {
  const html = buildPopupHtml(house(), "/");
  assert.ok(html.includes("信義區兩房"));
  assert.ok(html.includes("$28,000"));
  assert.ok(html.includes("14 坪"));
  assert.ok(html.includes("1.2 km"));
  assert.ok(html.includes("約 8 分鐘"));
  assert.ok(html.includes(`href="/houses/00000000-0000-0000-0000-000000000001"`));
  assert.ok(html.includes("data-house-detail"));
});
