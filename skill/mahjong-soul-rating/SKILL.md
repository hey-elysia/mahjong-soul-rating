---
name: mahjong-soul-rating
description: 查询本人授权的雀魂国服四麻玉南、金南或王座南近期对局，默认最近 50 场玉南。使用 Windows 本地 Mortal Community VoidShine-298k 逐场评分，支持续跑、导入完整牌谱和导出深蓝综合图与明细。用户提到雀魂战绩、最近场次或本地 Mortal Rating 时使用。
---

# 雀魂战绩与本地 Mortal 评分

默认查询国服四麻玉南最近 50 场。房间参数为 `jade`、`gold`、`throne`，场数用 `-Games`。整个流程使用 Windows 本机 GUI 和已有 VoidShine-298k 权重。

## 开始与续跑

1. 用 PowerShell 运行本 Skill 的 `scripts/run.ps1 -LaunchOnly`。实际命令应以本 Skill 目录为基准。用户另有要求时传入 `-Room` 或 `-Games`，需要核对指定账号时传入 `-ExpectUid`。首次运行会自动补齐依赖。
2. 提示账号本人在「雀魂国服 · 本机取谱登录」输入邮箱和游戏密码。凭据只在本机进程内存和专用匿名管道中传递。引导用户在窗口输入，避免聊天、命令行、截图、配置和日志接触凭据。用户已在聊天贴出密码时，跳过其中的凭据并打开本机登录窗口。
3. 用脚本返回的 `StatusFile` 跟踪昵称、UID、国服、阶段和最终状态。清单锁定后状态会给出任务目录，可读其中的 `results.json` 和 `replay_progress.json` 查看实时进度。GUI 验证账号后以同一会话读取官方本人历史并获取缺失牌谱。先核验首份新牌谱并取得评分，再逐场保存和继续。
4. 用户说「继续上次」时使用已知任务的 `-ResumeFolder`，按检查点核对登录 UID 并沿用已锁定的清单。用户说「刷新最近」时重新启动查询。同一组 UUID 复用原任务，样本变化时另建任务并复用匹配缓存。
5. 输出结束后，核对 `scored`、`complete_replays`、`blocker` 和 `exit_code`。交付任务目录内 `综合_UID.png`、`综合_UID.xlsx`、`综合_UID.csv` 和覆盖说明。没有已评分场次时文件前缀为 `战绩`。从报告 JSON 的 `overview` 读取各指标覆盖，并以缺失字段保持空值。

遇到登录、授权、限流或访问限制时读取同一任务的阻塞详情，并保留检查点。已合法取得的完整 Tenhou 6 JSON 可用 `-ResumeFolder` 和 `-ReplayPath` 离线导入。只有用户已有牌谱工房批量授权并明确选择该来源时，才用 `-ResumeFolder` 和 `-AuthorizedBridge`。详情见 [部署与故障说明](references/workflow.md)。
