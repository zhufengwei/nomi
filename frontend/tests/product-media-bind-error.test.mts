import assert from "node:assert/strict";
import test from "node:test";

import {
  MEDIA_BIND_RETRY_ENABLED,
  classifyMediaBindFailure,
  mediaBindErrorMessage,
  mediaBindMessageLevel,
  mediaUploadErrorMessage,
} from "../src/lib/product-media-bind-error.ts";

/** PR #35 `workbench_product_media.py::_get_clean_image_asset` 的四类 409 detail。 */
const BACKEND_DETAILS = {
  pending: "Image asset is awaiting the security scan",
  quarantined: "Image asset was quarantined by the security scan",
  rejected: "Image asset was rejected by security validation",
  unknown: "Image asset scan status could not be confirmed",
  generic: "Only an image asset from this enterprise with a clean scan can be attached",
} as const;

test("F-02：四类后端 detail 分别归类，不互相串状态", () => {
  assert.equal(classifyMediaBindFailure({ status: 409, detail: BACKEND_DETAILS.pending }), "awaiting_scan");
  assert.equal(classifyMediaBindFailure({ status: 409, detail: BACKEND_DETAILS.quarantined }), "quarantined");
  assert.equal(classifyMediaBindFailure({ status: 409, detail: BACKEND_DETAILS.rejected }), "rejected");
  assert.equal(classifyMediaBindFailure({ status: 409, detail: BACKEND_DETAILS.unknown }), "scan_unknown");
  assert.equal(classifyMediaBindFailure({ status: 409, detail: BACKEND_DETAILS.generic }), "clean_scan_generic");
  // 对象形态的 detail 同样可识别
  assert.equal(classifyMediaBindFailure({ status: 409, detail: { message: BACKEND_DETAILS.rejected } }), "rejected");
});

test("F-02：只有 pending 显示等待扫描，rejected/quarantined 显示原因且不提示重试", () => {
  const pending = mediaBindErrorMessage("awaiting_scan", BACKEND_DETAILS.pending);
  assert.match(pending, /等待安全扫描/);
  assert.match(pending, /服务端原因/);
  assert.equal(mediaBindMessageLevel("awaiting_scan"), "info");

  for (const kind of ["rejected", "quarantined"] as const) {
    const text = mediaBindErrorMessage(kind, BACKEND_DETAILS[kind]);
    assert.doesNotMatch(text, /等待安全扫描|扫描完成后重试|重试绑定/);
    assert.match(text, /无法绑定/);
    assert.match(text, /不要重复提交/);
    assert.match(text, /服务端原因/);
    assert.equal(mediaBindMessageLevel(kind), "warning");
  }
  assert.equal(MEDIA_BIND_RETRY_ENABLED, false);
});

test("F-02：状态无法确认 / 旧通用 409 一律不假报待扫描", () => {
  for (const kind of ["scan_unknown", "clean_scan_generic"] as const) {
    const text = mediaBindErrorMessage(kind, BACKEND_DETAILS[kind === "scan_unknown" ? "unknown" : "generic"]);
    assert.match(text, /无法确认图片的安全扫描状态/);
    assert.doesNotMatch(text, /等待安全扫描|扫描完成后重试/);
    assert.match(text, /服务端原因/);
  }
});

test("F-02：非 409 / 非 clean-scan 的 409 走普通失败提示", () => {
  assert.equal(classifyMediaBindFailure({ status: 409, detail: "This image asset is already attached to a product" }), "other");
  assert.equal(classifyMediaBindFailure({ status: 422, detail: BACKEND_DETAILS.pending }), "other");
  assert.equal(classifyMediaBindFailure(null), "other");
  assert.equal(classifyMediaBindFailure({ status: 409 }), "other");
  assert.match(mediaBindErrorMessage("other", "asset already attached"), /图片绑定失败：asset already attached/);
  assert.equal(mediaBindErrorMessage("other", null), "图片绑定失败，请稍后重试。");
  assert.equal(mediaBindMessageLevel("other"), "error");
});

test("F-07：失败提示优先给出服务端原因，无原因时用安全兜底文案", () => {
  assert.match(mediaBindErrorMessage("rejected", BACKEND_DETAILS.rejected), /服务端原因：Image asset was rejected/);
  assert.match(mediaBindErrorMessage("scan_unknown", null), /无法确认/);
  assert.equal(mediaUploadErrorMessage("upload token expired"), "图片上传失败：upload token expired");
  assert.equal(mediaUploadErrorMessage(null), "图片上传失败，请稍后重试。");
});
