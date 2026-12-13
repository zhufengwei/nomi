import assert from "node:assert/strict";
import test from "node:test";

import {
  MEDIA_BIND_RETRY_ENABLED,
  classifyMediaBindFailure,
  mediaBindErrorMessage,
  mediaUploadErrorMessage,
} from "../src/lib/product-media-bind-error.ts";

/** 后端 workbench_product_media.py 对一切非 clean 资产返回的同一 409 detail。 */
const BACKEND_409 = "Only an image asset from this enterprise with a clean scan can be attached";

test("F-02：409 clean-scan 只归类为「状态无法确认」，不假报 pending", () => {
  assert.equal(classifyMediaBindFailure({ status: 409, detail: BACKEND_409 }), "clean_scan_unknown");
  assert.equal(classifyMediaBindFailure({ status: 409, detail: { message: BACKEND_409 } }), "clean_scan_unknown");
});

test("F-02：rejected / quarantine / pending 在后端同一 409 下都不被当作等待扫描", () => {
  for (const state of ["pending", "rejected", "quarantine", "infected"]) {
    const message = mediaBindErrorMessage(
      classifyMediaBindFailure({ status: 409, detail: BACKEND_409 }),
      `asset scan ${state}: ${BACKEND_409}`,
    );
    assert.match(message, /无法确认图片的安全扫描状态/);
    assert.doesNotMatch(message, /等待安全扫描|正在等待|扫描完成后重试/);
    assert.match(message, /服务端原因/);
  }
  assert.equal(MEDIA_BIND_RETRY_ENABLED, false);
});

test("F-02：非 clean-scan 的 409 与其他状态走普通失败提示，不套用扫描状态", () => {
  assert.equal(classifyMediaBindFailure({ status: 409, detail: "This image asset is already attached to a product" }), "other");
  assert.equal(classifyMediaBindFailure({ status: 422, detail: BACKEND_409 }), "other");
  assert.equal(classifyMediaBindFailure(null), "other");
  assert.equal(classifyMediaBindFailure({ status: 409 }), "other");
  assert.match(mediaBindErrorMessage("other", "asset already attached"), /图片绑定失败：asset already attached/);
  assert.equal(mediaBindErrorMessage("other", null), "图片绑定失败，请稍后重试。");
});

test("F-07：失败提示优先给出服务端原因，无原因时用安全兜底文案", () => {
  assert.match(mediaBindErrorMessage("clean_scan_unknown", BACKEND_409), /服务端原因：Only an image asset/);
  assert.match(mediaBindErrorMessage("clean_scan_unknown", null), /后端未返回可区分的状态/);
  assert.equal(mediaUploadErrorMessage("upload token expired"), "图片上传失败：upload token expired");
  assert.equal(mediaUploadErrorMessage(null), "图片上传失败，请稍后重试。");
});
