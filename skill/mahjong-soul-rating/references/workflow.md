# 部署与故障说明

## Windows x64 部署

解压 Windows 安装包后双击根目录的 `Install.cmd`。安装到当前 Windows 用户的 `~/.agents/skills/mahjong-soul-rating`。安装器会备份该目录下旧名的 Skill，沿用原先的运行时与数据位置。也可以从 Skill ZIP 解压并复制整个 `mahjong-soul-rating` 文件夹，首次运行时会部署组件。从 Codex 中调用 `$mahjong-soul-rating`，或在 PowerShell 执行 `scripts/run.ps1`，默认查询国服四麻玉南最近 50 场。

可用 `scripts/setup.ps1 -ExistingAppRoot <已有项目目录>` 关联已部署的 `majsoul-mortal-rating` 项目。校验通过后复用该项目运行时，默认使用它的 `rating_out`。可通过 `-OutputRoot` 另选报告与缓存位置。默认独立安装的数据路径为 `%LOCALAPPDATA%\MajsoulRatingSkill`。新机首次部署需要从 GitHub、Hugging Face 和 PyPI 下载约 450 MB，另外需要解压空间。若源站暂不可达，可以将已按依赖清单核验的文件放进 `downloads`，然后重新执行安装脚本。

- `assets/runtime.json` 记录便携包、内置 reviewer、VoidShine 权重和 DirectML 图的 SHA-256。`assets/wheels.json` 锁定各 Windows Python wheel。运行时和模型从原发布方下载。DirectML 图由固定版权重通过随包提供的 `mortal_engine.py` 导出，沿用权重的 AGPL-3.0 许可证。
- 安装时运行本地推理自检。如果 DirectML 不能推理，程序照常用 CPU 和相同的 VoidShine 权重。`-CpuOnly` 可直接跳过 GPU 检查。
- `-LaunchOnly` 返回运行状态文件和进程号，让 Codex 能在用户填写窗口期间继续等待。省略该参数时脚本等待最终状态并返回相同退出码。退出码 `0` 为正常完成，`2` 为部分评分或执行失败，`3` 为访问限制，`4` 为历史样本不足，`5` 为批量授权缺失，`6` 为登录或核对失败，`7` 为暂停或取消。

## 续跑与取谱限制

- 新查询只锁定同一授权会话的官方记录。只计四麻半庄，按开局时间降序排取。以 UID、房间和牌谱 UUID 验证任务与缓存，已评分对局可以直接复用。
- `1002` 在登录或会话验证阶段停止。`429`、`540` 和服务端退避时间记录在状态文件中。没有 `Retry-After` 的限频默认等待至少 30 分钟，然后由用户明确发起继续。访问被拒绝时停止在线取谱，同时保留完整牌谱和本地评分。避免用其他账号、IP 或公开转换端点继续同一个批次。
- `-ResumeFolder <任务目录> -ReplayPath <完整牌谱文件>` 离线校验并分析，不发起取谱请求。可传入多个文件。导入格式为包含原 UUID、四家和完整事件的 Tenhou 6 JSON。
- `-ResumeFolder <任务目录> -AuthorizedBridge` 仅用于已锁定的官方清单，且仅接受已配置的牌谱工房批量授权。沿用 `MORTAL_PAIPU_API_KEY` 或由 `MORTAL_PAIPU_CONFIG` 指定的授权配置；聊天和日志仅记录授权或阻塞状态。已记录的国服冷却期同样适用。

## 报告口径

Rating 由 `mjai-reviewer` 计算。一致率为与 AI 一致的有效决策占比。5%／10% 恶手率在温度 0.1 下，分别统计与 AI 不一致且实际动作 softmax 权重 ≤5% 或 ≤10% 的决策，再除以有效决策数。技术统计按已验证的小局加权，逐场 PT 使用可核验的官方结算值。明细保留空值，覆盖说明列出各项覆盖的场次。
