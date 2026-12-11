# 开始任务、续跑与离线导入

在 Codex 中调用 `$mahjong-soul-rating`，或在 PowerShell 中使用安装后的脚本。默认取最近 50 场玉南。`-Room` 可用 `jade`、`gold`、`throne`，`-Games` 为正整数。在线取谱限本人授权账号，登录信息只在本机弹出的登录窗口填写。

```powershell
$skill = Join-Path $env:USERPROFILE '.agents/skills/mahjong-soul-rating'
$run = Join-Path $skill 'scripts/run.ps1'
& $run -Room jade -Games 20
```

使用 `-LaunchOnly` 会返回进程号和 `StatusFile`，便于跟踪进度；省略该参数则等待结束。可用 `-ExpectUid` 核对已知 UID。授权、限流或访问限制会体现在状态文件中。

## 继续已有任务

用实际的任务路径替换示例目录。路径下需有 `results.json`。续跑沿用原任务锁定的对局，而重新查询会按当前记录选择样本。

```powershell
& $run -ResumeFolder 'D:\Demo\existing-task'
```

## 导入完整 Tenhou 6 JSON

文件须合法取得，并包含对应场次的 UUID、四家与完整事件。分享链接列表只提供对局定位。该离线导入方式需要已有任务；如果运行时尚未部署，启动仍可能下载依赖。

```powershell
& $run -ResumeFolder 'D:\Demo\existing-task' -ReplayPath 'D:\Demo\full-replay.json'
```

已有牌谱工房批量授权时，可在明确选择该来源后，用 `-ResumeFolder` 和 `-AuthorizedBridge` 对锁定清单继续取谱。该选项会向相应服务提交必要的分享链接，应遵守服务授权和冷却期。

使用桌面应用继续旧任务时，须在当前会话中选择「使用牌谱工房」才会向该服务提交分享链接。也可登录雀魂、导入完整牌谱或继续使用已有缓存。

## 查看报告

报告目录含 `综合_UID.png`、XLSX、CSV、JSON 及说明；没有已评分场次时前缀为 `战绩`。检查状态中的 `scored`、`complete_replays`、`blocker` 和 `exit_code` 确认覆盖。仅用已有缓存重绘可使用源码 CLI 的 `--resume --report-only --no-show --out <任务目录>`。
