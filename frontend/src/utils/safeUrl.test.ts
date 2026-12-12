// 用 Node 內建測試執行：yarn test（不另裝測試框架）
import assert from "node:assert/strict";
import { test } from "node:test";
import { safeExternalUrl } from "./safeUrl.ts";

test("http／https 網址原樣可用", () => {
  assert.equal(safeExternalUrl("https://rent.591.com.tw/123"), "https://rent.591.com.tw/123");
  assert.equal(safeExternalUrl("http://example.com/a?b=1"), "http://example.com/a?b=1");
});

test("會執行程式碼或非 http 的網址一律不給開", () => {
  for (const url of [
    "javascript:alert(1)",
    "JAVASCRIPT:alert(1)",
    " javascript:alert(1)",
    "java\tscript:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    "vbscript:msgbox(1)",
    "file:///etc/passwd",
  ]) {
    assert.equal(safeExternalUrl(url), null, url);
  }
});

test("相對路徑與格式錯誤的網址不給開", () => {
  for (const url of ["//evil.example/x", "/houses/1", "not a url", "https://", ""]) {
    assert.equal(safeExternalUrl(url), null, url);
  }
});

test("沒有網址時回傳 null", () => {
  assert.equal(safeExternalUrl(null), null);
  assert.equal(safeExternalUrl(undefined), null);
});
