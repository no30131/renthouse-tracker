import assert from "node:assert/strict";
import { test } from "node:test";
import { entryMeta, formatRunTime, houseLink, runSummary } from "./importRuns.ts";

test("執行時間一律以台北時間顯示，含星期", () => {
  // UTC 13:31 = 台北 21:31，與瀏覽器所在時區無關
  assert.equal(formatRunTime("2026-12-12T13:31:00+00:00"), "12/12（六）21:31");
  // 跨日：UTC 16:00 = 台北隔天 00:00
  assert.equal(formatRunTime("2026-12-13T16:00:00Z"), "12/14（一）00:00");
});

test("物件摘要：行政區、坪數、租金，缺的就略過", () => {
  assert.equal(
    entryMeta({ title: "t", district: "東區", size_ping: 15, rent_price: 10000, source: "591" }),
    "東區・15 坪・$10,000",
  );
  assert.equal(
    entryMeta({ title: "t", district: null, size_ping: 9.5, rent_price: null, source: null }),
    "9.5 坪",
  );
  assert.equal(entryMeta({ title: "t" }), "");
});

test("有物件 id 才給連結，id 一律編碼", () => {
  assert.equal(houseLink({ title: "t", house_id: "abc-123" }), "/houses/abc-123");
  assert.equal(houseLink({ title: "t", house_id: "a/../b" }), "/houses/a%2F..%2Fb");
  assert.equal(houseLink({ title: "t", house_id: null }), null);
  assert.equal(houseLink({ title: "t" }), null);
});

test("執行摘要：抓到／新增／更新／下架；不知道的筆數不顯示", () => {
  const run = {
    id: "r", ran_at: "2026-12-12T13:31:00Z", fetched: 30, skipped: 0, checked: 30,
    created: [{ title: "a" }, { title: "b" }], updated: [], offline: [{ title: "c" }],
  };
  assert.deepEqual(runSummary(run), [
    { label: "抓到", value: 30 },
    { label: "新增", value: 2 },
    { label: "更新", value: 0 },
    { label: "下架", value: 1 },
  ]);
  assert.deepEqual(runSummary({ ...run, fetched: null }).map((s) => s.label), ["新增", "更新", "下架"]);
});
