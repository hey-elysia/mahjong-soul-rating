# Windows 安装、升级与卸载

适用于 Windows x64 和 64 位 PowerShell。首次部署可能需要约 450 MB 下载量，解压另需空间。

## 安装

1. 从手头已核验的本地 Windows ZIP 完整解压，保留 `Install.cmd` 与旁边的 Skill 目录。
2. 双击 `Install.cmd`，或从解压根目录运行 `.\Install.cmd`。安装器按清单校验下载文件、本地运行组件和模型配置。初次启动前还会按需检查环境。
3. 默认 Skill 安装在 `~/.agents/skills/mahjong-soul-rating`，安装状态默认存于 `%LOCALAPPDATA%\MajsoulRatingSkill`。在 Codex 或 [PowerShell](usage.md) 启动任务。

Skill ZIP 可手工解压，将整份 `mahjong-soul-rating` 文件夹放入用户的 Skill 目录。首次运行会补齐运行时。支持 CPU；DirectML 需要通过校验的 ONNX 和可用的驱动与运行库。

## 升级与隔离验收

升级前退出任务，备份 `settings.json` 和实际输出目录。覆盖安装会把旧 Skill 移到安装根目录旁的 `.skill-backups`。环境与报告路径可随状态目录复用。已有工程可显式传入 `-ExistingAppRoot` 复用通过校验的运行时，建议给报告指定单独的 `-OutputRoot`。

报告目录须位于 Skill 目录和应用管理的运行时、依赖目录之外。安装时请使用本人控制的普通目录。复用运行时会校验清单中的关键组件，余下文件仍依赖本地目录的可信性。

在独立测试目录运行时，从 Windows 包解压根目录使用以下参数，三个测试路径可替换为目标路径。后续运行脚本须传入同一个 `-StateRoot`。

```powershell
& .\mahjong-soul-rating\scripts\setup.ps1 -InstallRoot "$PWD\test-skills" -StateRoot "$PWD\test-state" -OutputRoot "$PWD\test-output" -CpuOnly
```

## 卸载

关闭 GUI 和正在运行的任务。移走对应的 Skill 文件夹即可取消该安装。若要清理运行时或数据，先核对安装时用的状态根和 `settings.json` 中的输出根，备份所需报告与缓存。其他安装可能仍在共用运行时，清理前先确认引用。[隐私与数据目录](privacy.md)
