## CLAUDE-REPO-001 — 完成报告（独立 Draft PR #11 `e62c901`）

**任务来源:** Issue #7 `CHATGPT-COORD-016` §3。
**基线重读:** `main` @ `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`；PR #6 @ `71a1342`；仓库无 `.gitattributes`；现有 `*.sh`/`*.sql` blob 均为 LF。
**交付:** 新分支 `fix/gitattributes-eol` @ **`e62c9019d59ee8202608c46d7474fb59fb3502c1`**；**PR #11** https://github.com/zhufengwei/nomi/pull/11（Draft，base `main`，1 file，+5/−0，0 workflow runs）。

### 1. 实际改动（仅一个文件）

仓库根新增 `.gitattributes`：

```gitattributes
# Shell and SQL scripts must keep LF on every platform. With core.autocrlf=true
# (a common Windows default) a CRLF checkout turns `set -eu` into `set -eu\r`,
# which fails as `set: line N: illegal option -`; psql error locations also drift.
*.sh text eol=lf
*.sql text eol=lf
```

`git diff --stat origin/main...HEAD` = `.gitattributes | 5 +++++`，无任何既有文件改写。

### 2. 现状核查（blob 本身已是 LF）

| 文件 | blob 字节 | CRLF |
|---|---|---|
| `backend/scripts/postgres-init-roles.sh`（PR #6） | 5,896 | 0 |
| `backend/scripts/grant_runtime_role.sql`（PR #6） | 28,106 | 0 |
| `backend/scripts/upload_session_acl_fixture.sql`（PR #6） | 7,038 | 0 |
| `main` 上全部 11 个 `*.sql` | — | 0 each |

缺陷只在工作区检出阶段：`core.autocrlf=true` 把 LF blob 写成 CRLF。

### 3. 负向对照（无 `.gitattributes`，干净 scratch clone）

```text
git -c core.autocrlf=true clone --no-local --branch fix/nomi-core-acceptance-v1 \
  https://github.com/zhufengwei/nomi.git /d/nomi-repo001-verify-neg-1
git -C … config core.autocrlf true
git -C … ls-files --eol backend/scripts/postgres-init-roles.sh
→ i/lf    w/crlf  attr/    backend/scripts/postgres-init-roles.sh
原始字节: bytes 6022 crlf 126 lf_only 0
```

在真实目标 shell `postgres:16-alpine` 中运行：

```text
docker run --rm -e POSTGRES_DB=demo -e POSTGRES_USER=postgres \
  -e NOMI_RUNTIME_PASSWORD=x -e NOMI_MIGRATION_PASSWORD=y \
  -v ".../postgres-init-roles.sh:/s.sh:ro" postgres:16-alpine sh /s.sh
→ /s.sh: set: line 18: illegal option -
→ CONTAINER_NEG_RC=2
```

本机 `dash` 最小对照：CRLF 脚本 `set: Illegal option -` rc=2；LF 脚本 rc=0。

### 4. 正向对照（合并本 PR 的 `.gitattributes` 后）

本 PR 基于 `main`，本身不含 PR #6 的脚本；验证时在 scratch clone 内本地合并 `e62c901`（仅验证，未推送任何额外提交），随后强制重检出：

```text
git -C … fetch origin fix/gitattributes-eol
git -C … merge --no-edit FETCH_HEAD
git -C … checkout -f -- backend/scripts/postgres-init-roles.sh backend/scripts/grant_runtime_role.sql
git -C … ls-files --eol backend/scripts/postgres-init-roles.sh backend/scripts/grant_runtime_role.sql
→ i/lf  w/lf  attr/text eol=lf   backend/scripts/grant_runtime_role.sql
→ i/lf  w/lf  attr/text eol=lf   backend/scripts/postgres-init-roles.sh
原始字节: postgres-init-roles.sh 5896 B / CRLF 0；grant_runtime_role.sql 28106 B / CRLF 0
```

同一容器命令在 LF 检出上运行：

```text
→ psql: error: connection to server on socket "/var/run/postgresql/.s.PGSQL.5432" failed: No such file or directory
→ CONTAINER_POS_RC=2
```

即已通过第 18 行 `set -eu`，只在“容器内没有数据库”处按预期失败；`set -eu\r` 不再出现。
`git check-attr` 对 `*.sh`/`*.sql` 均返回 `text: set`、`eol: lf`。

### 5. 影响与重新检出

- 合并后新 clone/新检出在 Windows/macOS/Linux 上均为 LF，`eol=lf` 不受本地 `core.autocrlf` 覆盖。
- 既有 clone 中已检出的 CRLF 副本不会自动改写；拉取后需一次性强制重检出（先 stash 本地修改，`-f` 会丢弃）：
  `git checkout -f -- '*.sh' '*.sql'`，或直接重新 clone。
- 不改运行逻辑、数据库、secret、workflow；不合并、不部署。

**结论:** CLAUDE-REPO-001 交付完成；PR #11 保持 **Draft**，等待独立复核。
