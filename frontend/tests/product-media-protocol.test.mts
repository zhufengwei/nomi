import assert from "node:assert/strict";
import test from "node:test";

import { uploadToIntent } from "../src/lib/api.ts";

test("产品图片上传仍复用原协议：/api/backend 代理 + X-Upload-Token + FormData，不被分类改造改动", async () => {
  const calls: { url: string; init: RequestInit }[] = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    calls.push({ url: String(input), init: init || {} });
    return new Response(JSON.stringify({ file_asset_id: "fa-1", file_asset_version_id: "fv-1" }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  }) as typeof fetch;
  try {
    const file = new File([new Uint8Array([1, 2, 3])], "basket.png", { type: "image/png" });
    const uploaded = await uploadToIntent(
      "/api/v1/workbench/products/p-1/images/upload-intents/intent-1/upload",
      "upload-token-1",
      file,
    ) as { file_asset_id: string; file_asset_version_id: string };

    assert.deepEqual(uploaded, { file_asset_id: "fa-1", file_asset_version_id: "fv-1" });
    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, "/api/backend/workbench/products/p-1/images/upload-intents/intent-1/upload");
    assert.equal(calls[0].init.method, "POST");
    assert.equal(new Headers(calls[0].init.headers).get("X-Upload-Token"), "upload-token-1");
    assert.equal(new Headers(calls[0].init.headers).get("Content-Type"), null, "FormData 不得手写 Content-Type");
    const body = calls[0].init.body;
    assert.ok(body instanceof FormData);
    const sent = body.get("file");
    assert.ok(sent instanceof File);
    assert.equal(sent.name, "basket.png");
    assert.equal(sent.type, "image/png");
  } finally {
    globalThis.fetch = originalFetch;
  }
});
