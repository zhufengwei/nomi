# Evidence Pack MANIFEST — WORKBUDDY-NOMI-PHASE1-REAL-API-GAPS-002

All SHA256 values are computed over the **exact bytes committed in this pack**.
`bytes` = file size in this pack. `sanitized` = local absolute paths replaced with `<ISOLATED_ROOT>`.
Machine-readable copy: `MANIFEST.json`. Tabular copy: `MANIFEST.tsv`.
`MANIFEST.md` and `MANIFEST.tsv` are intentionally excluded (self-reference / derived table; their own hashes would drift on regeneration). All evidence, script, fixture, README and MANIFEST.json rows below are stable.

| file | SHA256 | bytes | sanitized | note |
|---|---|---:|---|---|
| `MANIFEST.json` | `d5c10ab6802f66fc72ce76ce9a5f8569b9110d52429ca5f46b5a10eceb6c9331` | 14735 | no | pack metadata (generated at build time) |
| `README.md` | `dbb73f9b7568c04c8762e9a9aeb9cec95ff309a4f0b709f5ee5b0ec11971d29a` | 7186 | no | pack metadata (generated at build time) |
| `evidence/00-baseline-environment.txt` | `db0388dfe6a6389155c763846833032aea6affbb4d3c3a00476490bcb372bd19` | 2966 | no | 原样（已脱敏文本） |
| `evidence/01-isolation-crosscheck.sh` | `c0c3d2b0984b75c49927d48c2ca1dcb5a3b278cccf743a68ed2597498eef5e4d` | 1611 | no | 原样（已脱敏文本） |
| `evidence/01-isolation-crosscheck.txt` | `71393a73c169038f5b176d68e5fc7b146bf90dbe3a00592dde41db59739fcf69` | 1346 | no | 原样（已脱敏文本） |
| `evidence/02-combined-code-sha.txt` | `29a2778582b341f6cd95a9e6e42c962dd9501ee303cad512be40eaa7c57652ae` | 139 | no | 原样（已脱敏文本） |
| `evidence/03-test-oidc.json` | `3df1878348f33e24e439e20b7ba5a346d8fcc7da16225303cc8cec781decaebc` | 331 | no | JWKS 本地路径→<ISOLATED_ROOT>；不含私钥/token 值 |
| `evidence/04-compose-config-redacted.yml` | `ac818162352df918dfda0d788bf83fac867eb13325b0238d94d9dbf08d28a192` | 4804 | yes | 原样（已脱敏文本） |
| `evidence/04-compose-config-resolved.yml` | `ac818162352df918dfda0d788bf83fac867eb13325b0238d94d9dbf08d28a192` | 4804 | yes | 本机绝对路径→<ISOLATED_ROOT>；密码字段原已[REDACTED] |
| `evidence/05-post-start-environment.txt` | `d850fe364a048925460bf1b4e5eacda23bd718dfa33970d89c3e0ce479c997a6` | 2646 | no | 原样（已脱敏文本） |
| `evidence/06-isolated-db-tables.txt` | `0ae1db53c9b06c8285edce2d855b186cb1badd5db61e40505b555c1ca1091b13` | 8192 | no | 原样（已脱敏文本） |
| `evidence/07-seed-table-schema.txt` | `4c48e3f0d234d37c41475a1d5dfa577670747da8bcd677388a8d74423c8e3f7c` | 26503 | no | 原样（已脱敏文本） |
| `evidence/08-media-table-schema.txt` | `d7749f9d4eab15a6f213ac9b6061b36b65b18cba83cacce6575ec28816fb29e0` | 20842 | no | 原样（已脱敏文本） |
| `evidence/09-test-accounts.txt` | `ff661886f37b1fe2a5a6eda0af1818a64bcb047824f9225f4eb2122c94229897` | 801 | no | 原样（已脱敏文本） |
| `evidence/10-seed-result.txt` | `440a4777f5d7d1c1aed627a2faac117254f409ad7506b2b7feacc868d65e6fcd` | 1184 | no | 原样（已脱敏文本） |
| `evidence/11-create-product.txt` | `942228ab502e3e7e107d06778fa667cfc075ca69b455352e564485a0f8557c55` | 266 | no | 原样（已脱敏文本） |
| `evidence/11-product-id.txt` | `9edf224ade02ed8e1a0ce35fb6b697d541f99724f30f17a8795051e02311f427` | 48 | no | 原样（已脱敏文本） |
| `evidence/12-f01-production-relation.txt` | `4489b7f759a1c0666f6772052c54c5bd3fb7da16e79726b0d771082e034d4df9` | 1500 | no | 原样（已脱敏文本） |
| `evidence/13-u1-directory-moq.txt` | `70d8f89f32555cdd4a9990f80f557662a25280224edd1b3dbcb71697b34a6627` | 2496 | no | 原样（已脱敏文本） |
| `evidence/14-u2-media-scan-states.txt` | `dbfe80719d2d03a9357c867d5556ff92331ec7e84c32b538af7daa58708873d3` | 2144 | no | 原样（已脱敏文本） |
| `evidence/14-u2-responses.jsonl` | `e3a066d7a3b9b51ce6af6d6f6215321fd2a7e628d6ae4d94109cb9ecf4102f40` | 887 | no | 原样（已脱敏文本） |
| `evidence/15-classify-real-responses.txt` | `7d67e86feaa5b471acaab373ee9010efdea5322b83c1dffbdc18398362a48239` | 1354 | yes | Node 警告中的本机绝对路径→<ISOLATED_ROOT> |
| `evidence/16-u4-u5-permissions-and-failures.txt` | `13e03d9e77d22a2e10fbf8402d5726eec6a82e160ab0b87b3625f819e9d1f63f` | 6422 | no | 原样（已脱敏文本） |
| `evidence/17-browser-u1-network.json` | `0968ab9e1a8f9aebb4ec3e15e8a2d98574e92b646626707f5a5fe1344710c52c` | 4814 | no | 原样（已脱敏文本） |
| `evidence/17-browser-u2-ui-network.json` | `1ad1dc3ff5ada8fc2bd6694039f972f18841f71ee6fd49eb0110aecffdb1583a` | 5774 | no | 原样（已脱敏文本） |
| `evidence/17-browser-u3-ui-network.json` | `b7839316c62843c05f90d96fc808670f7674b61857d9115c106f25e3b66ee30a` | 6493 | no | 原样（已脱敏文本） |
| `evidence/18-browser-u1.txt` | `3ef3abf0e53ae0cfa2ad9a756a9c49c41853c565c941723171b5681ae70c26e2` | 2326 | no | 原样（已脱敏文本） |
| `evidence/19-browser-u2-ui.txt` | `5238c12b0b425c68b20819e89e02f51c860fd40b42d0e2eeebd12d9be466cbc1` | 493 | no | 原样（已脱敏文本） |
| `evidence/20-browser-u3-ui.txt` | `48c6e0187783eb35308f0fa13ce6561a6288a9562879aa9f1eb288c1b6c11fa7` | 926 | no | 原样（已脱敏文本） |
| `evidence/21-matrix-summary.txt` | `af583495d3470ac74eaa017fdc9dca2d74b6bd6a97fad1656609df884e91ca7d` | 8155 | no | 原样（已脱敏文本） |
| `evidence/22-gaps-002-preflight.txt` | `2ebe0c0728b354ae5cef19cf23d5c4eab77f3c635d5b58e2aeb66a5eae7b5f5c` | 2314 | no | 原样（已脱敏文本） |
| `evidence/23-g02-g05-fixture-seed.txt` | `015aefe469f143edf2ca8c85e7fd4e7d77eb7039f0c0a126be81732761bc5980` | 68 | no | 原样（已脱敏文本） |
| `evidence/24-g02-g05-http.txt` | `5cf38c8873b5c14556fb06b3fad98f2db84032b66342be8ba53e76105425e5ee` | 4199 | no | 原样（已脱敏文本） |
| `evidence/25-g04-cross-enterprise.txt` | `7b021fd712937b12abbce01d60781731739a64e6f515b1594be75f6ee9f7f7bf` | 4268 | no | 原样（已脱敏文本） |
| `evidence/26-g06-fixture-seed.txt` | `5448c7468768b219c878e3c53f88700c72619041f211c2b3a7faa5400ff9ad7d` | 46 | no | 原样（已脱敏文本） |
| `evidence/27-g06-enum-responses.jsonl` | `3baa405e173fb4dffb452bfe7d417ce3328083f150c935d981bb567979587627` | 1575 | no | 原样（已脱敏文本） |
| `evidence/28-g06-enum-http.txt` | `7c13b6be2f0ae748c381a6e61f02345ab559792fb92bfee7e65cd1444a54bdb1` | 1094 | no | 原样（已脱敏文本） |
| `evidence/29-g06-enum-classify.txt` | `b5c9700f02c4341c6202ff3106566ba53666da2ca2a4372b3a93af7feb5c73be` | 1626 | yes | Node 警告中的本机绝对路径→<ISOLATED_ROOT> |
| `evidence/30-g08-matrix.jsonl` | `4cdf005e0d59db7cedc3d409a8f4d9c21c4883b0cefdd3e34cd9c2147037e79e` | 4966 | no | 原样（已脱敏文本） |
| `evidence/31-g08-matrix-http.txt` | `c99f7f0a00ad615f91d9bb0d5041bf59c1f511dfb4d51feb1eee8e9a274f819c` | 1780 | no | 原样（已脱敏文本） |
| `evidence/32-g10-priority.txt` | `14df1dd26f4b43413ac891dd06f3066aade5385dea7d4ba42e66ae8563b66f8c` | 1238 | yes | Node 警告中的本机绝对路径→<ISOLATED_ROOT> |
| `evidence/33-gaps-summary.txt` | `4839a1f9035a6eb9c518316fa724649b6eadce71be20da40a1151d5fc7b5fb84` | 2927 | no | 原样（已脱敏文本） |
| `fixtures/02-gaps-directory-fixture.sql` | `d14d0b82f8977886adb5c0a6e75d79678acfaa4c9c5a5d80f06bf65ef25fd42d` | 2043 | no | 测试库夹具 SQL（.invalid 测试账号） |
| `fixtures/03-gaps-scan-enum-fixture.sql` | `bedaf52b45477e853c9eeb20d574b53bfde869ae9685888376d11d4814ab9543` | 4320 | no | 测试库夹具 SQL（.invalid 测试账号） |
| `scripts/gaps-g02-g05.sh` | `7b69e88ebf8c5a74dca14fb5fd7d1256de7eb01ec417459824a3072b96abaded` | 2002 | no | 测试脚本/夹具，token 仅从文件读取不打印 |
| `scripts/gaps-g04.sh` | `69d1de0c415ad7a2585d16c5bc5ca598aecd9559798161e3770dc18f1d5ef224` | 2772 | no | 测试脚本/夹具，token 仅从文件读取不打印 |
| `scripts/gaps-g06-classify.mts` | `2d51c7b21df7a9544c4ae2e565f9b7175648db8104dea939086c609ac2984a55` | 1728 | no | 测试脚本/夹具，token 仅从文件读取不打印 |
| `scripts/gaps-g06-enum.py` | `cf793b5bfa9a9f344a85e770e5531a49458dcb5df2767bc82eeba5d2df7fe573` | 2507 | no | 测试脚本/夹具，token 仅从文件读取不打印 |
| `scripts/gaps-g08-matrix.py` | `10356bec9b2a829c27489ad5a05735cf89dcae679603d08a76b8c98fb9f8ee92` | 2801 | no | 测试脚本/夹具，token 仅从文件读取不打印 |
| `scripts/gaps-g10-priority.mts` | `c9a5e35d55e37f4e6834c8c89e34928dff22cc0182d8da4b564e7c221825b4a8` | 2317 | no | 测试脚本/夹具，token 仅从文件读取不打印 |
