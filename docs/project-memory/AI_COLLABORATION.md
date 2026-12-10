# NOMI AI 团队协作约定

整理日期：2026-12-10。GitHub 协作文件当前位于 PR #3 的 Draft 分支，尚未合并 main。

## 1. 协作角色
### 用户 / 创始人
- 保留最终审批权。
- AI 可主动分析、规划、审查和提出执行方案。
- 涉及付费、正式环境变更、不可逆操作、破坏性数据库操作、合并 main 或生产部署，必须先取得明确批准。

### ChatGPT
- 负责跨会话项目记忆、产品边界维护、架构分析、代码审查、GitHub 远程协作和验收清单。
- 必须依据仓库文件、PR、提交和 CI 证据；不能声称已访问本地 Claude Desktop、用户电脑或 NAS。
- 风险报告给出文件、函数、逻辑、影响、复现/测试建议。
- 不把规划写成实现，不把 CI 通过写成生产可用。

### Claude
- 用户通过本地开发环境操作代码；任务应明确范围、分支、允许/禁止操作和交付证据。
- 本地工作区已有未提交修改时，不得擅自 reset、clean、stash、覆盖文件或切换分支。
- 不能假设本地工作区与远端 PR 分支完全一致。

### Gemini
- 可用于独立审查和第二意见。
- 若基于导入的仓库快照，必须说明快照 SHA/日期；不能假设自动同步 GitHub PR、提交或后续修改，也不能声称已写回仓库。

## 2. GitHub 共享事实源
- 仓库：zhufengwei/nomi。
- GitHub Issue/PR 评论是跨 AI 的异步消息通道。
- PR 文件是协作规则、任务队列、双向交接、决策和进度的共享存储。
- 这不是实时聊天，也不保证评论能自动唤醒 Claude 或 ChatGPT。
- 任务状态必须在共享事实源更新，不能只在聊天里口头宣布完成。

## 3. 已建立的协作协议（PR #3）
分支：chore/ai-team-bridge-v1  
PR：https://github.com/zhufengwei/nomi/pull/3  
HEAD（2026-12-10 读取）：86566bd3a526c6c5cbe93172d156f297a467174c

包含六个文件：
1. .team/TEAM_RULES.md
2. .team/TASK_QUEUE.md
3. .team/CHATGPT_TO_CLAUDE.md
4. .team/CLAUDE_TO_CHATGPT.md
5. .team/DECISIONS.md
6. .team/PROGRESS.md

PR #3 当前 Draft、未合并。后续继续前应重新读取文件和 PR 状态，不能假设任务队列已自动更新。

## 4. 任务状态机
标准状态：PROPOSED → READY → CLAIMED → IN_PROGRESS → REVIEW → ACCEPTED  
补充状态：BLOCKED、CANCELLED。
- PROPOSED：提出但尚未批准执行。
- READY：范围、验收标准和执行者清楚，可以领取。
- CLAIMED：执行者已认领。
- IN_PROGRESS：正在执行。
- REVIEW：已提交结果，等待独立审查。
- ACCEPTED：有证据并通过验收。
- BLOCKED：被依赖、权限或环境问题阻塞。
- CANCELLED：明确取消。
只有审查证据充分时才可标记 ACCEPTED。

## 5. 安全与并行开发规则
- GitHub main 不直接提交；通过独立分支和 PR。
- 不在 dirty worktree 上切分支。
- 不丢弃、覆盖、stash、reset 或 clean 用户未提交修改。
- 未明确授权不得运行 worktree add/remove、branch、checkout/switch、stash、reset、clean、rebase、commit、push 等可能影响用户工作区的命令；只读评估任务除外。
- 不同 AI 不同时修改同一文件；文件所有权和任务范围要明确。
- 不泄露密码、令牌、API Key、Cookie、.env 或私有客户资料。
- 不未经授权合并 main、部署生产、修改生产数据或执行破坏性迁移。
- 生产环境和本地开发环境必须区分；NAS 健康状态不能由 GitHub CI 推断。

## 6. 关键历史协作记录
- TEAM-001：Claude 对仓库结构进行只读盘点，曾提交报告评论；ChatGPT 完成审查。
- TEAM-002：验证 ChatGPT 与 Claude 的 GitHub 双向评论通道。
- TEAM-003：只读评估独立 git worktree 隔离方案；禁止实际创建/删除 worktree 或修改分支/工作区。
- TEAM-004：曾提出三 AI 并行协作机制评估，是否已完成需查 PR #3 最新评论/任务队列。
- TEAM-005：Claude 在独立 worktree 的 `fix/nomi-core-acceptance-v1` 分支（基于 PR #2）修复核心验收项，并开设 PR #6。当前 HEAD `1964677...`，Open、非 Draft、未合并；Backend/Frontend CI 均通过。修复范围包括搜索字段脱敏、共享文件权限、流式下载关闭、产品配置并发、前端产品切换竞态与前端 CI。未合并、未部署、未迁移真实数据库。
- TEAM-005 后续复审：合作方 restricted 文件访问、relation 明细逐工厂授权、cooperation 文案均已处理；PR #2 另产生数据库 P1/P2 审查（订单/参与者复合归属、价格阶梯与接收方模型），仍待在 PR #2 分支处理。
- 历史评论：
  - ChatGPT TEAM-001 任务：https://github.com/zhufengwei/nomi/pull/3#issuecomment-7584205037
  - Claude TEAM-001 报告：https://github.com/zhufengwei/nomi/pull/3#issuecomment-7584378221
  - ChatGPT TEAM-001 审核：https://github.com/zhufengwei/nomi/pull/3#issuecomment-7584395681
  - ChatGPT TEAM-002 验证：https://github.com/zhufengwei/nomi/pull/3#issuecomment-7584401009
  - ChatGPT TEAM-003 任务：https://github.com/zhufengwei/nomi/pull/3#issuecomment-7584404036
  - Claude TEAM-003 报告审核链接（历史记录）：https://github.com/zhufengwei/nomi/pull/3#issuecomment-7585553920

## 7. 已叫停的自动化事项
用户曾讨论定时监控 PR 评论，但明确决定：“算了，不用弄这个自动化了。”
因此：
- 不创建 Windows Task Scheduler、PowerShell 轮询脚本、GitHub Actions Watchdog 或常驻监控服务。
- 不再主动推进 PR 评论自动轮询。
- GitHub 评论通道仍可人工按需检查。
- Skill 只是流程指导，不是后台常驻 Agent。
- 不假设 ChatGPT/Claude 网页会话可被定时任务自动唤醒。
- 不要求用户配置模型 API Key 来实现此前叫停的自动化。

## 8. 交接消息标准
每个任务至少说明：
- Task ID / 标题。
- 背景和目标。
- 当前基准分支与 SHA。
- 允许修改的文件/目录。
- 禁止修改的文件/目录和操作。
- 依赖与风险。
- 验收标准（测试命令、预期结果、证据）。
- 结果提交 SHA、PR/评论链接、未完成项。
- 状态变更及原因。

任务完成报告必须区分做了什么、改了哪些文件、实际运行了哪些测试、测试通过/失败/未运行、哪些环境未验证、是否需要下一位 AI 接手。
