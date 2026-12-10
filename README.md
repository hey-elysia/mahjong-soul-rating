# Mahjong Soul Rating

[English](README.en.md)

在 Windows 上用 Mortal Community VoidShine-298k 复盘雀魂国服四麻半庄。进度按场保存，可续跑、导入完整牌谱，以及导出 PNG 综合图和 XLSX、CSV、JSON 明细。

![综合报告示例，采用合成数据](docs/images/sample-report.png)

*示例使用合成对局与评分，未使用真实账号或牌谱。*

## 支持范围

| 项目 | 当前范围 |
|---|---|
| 系统 | Windows x64，PowerShell，Tkinter GUI |
| 房间 | 玉南、金南、王座南；默认最近 50 场玉南 |
| 取谱 | 本人授权的国服账号，或向已建立的任务导入合法取得的完整 Tenhou 6 JSON |
| 评分 | VoidShine-298k；CPU、可用时 DirectML |

金南、玉南已有实测批次，王座南待同等规模验证。在线取谱须符合服务条款与授权，遇限制时会暂停或停止。历史网页 4.1b 兼容入口受外部服务约束。

## 快速安装

当前为本地开发版。请使用自己已取得的 Windows 安装包。解压到普通目录后双击 `Install.cmd`，等待运行时检查结束。安装器默认把 Skill 放到 `~/.agents/skills/mahjong-soul-rating`。首次部署可能从 GitHub、Hugging Face 和 PyPI 下载约 450 MB，另需解压空间。自定义目录、备份和卸载见 [安装说明](docs/installation.md)。

## 使用 Codex Skill

在支持 Skill 的 Codex 会话中调用。

> $mahjong-soul-rating 分析本人授权账号最近 20 场金南。使用本机登录窗口，结束后告诉我报告位置。

雀魂邮箱和游戏密码填在本机窗口。已有任务可请求「继续上次」，或在 [使用说明](docs/usage.md) 中按任务目录续跑。

## 独立运行

安装后可在 PowerShell 运行同一流程。

```powershell
$skill = Join-Path $env:USERPROFILE '.agents/skills/mahjong-soul-rating'
& (Join-Path $skill 'scripts/run.ps1') -Room gold -Games 20
```

源码版可从项目根用 `run.bat` 打开 GUI，或运行 `python mahjong_rating.py --help` 查看 CLI。源码安装和运行时配置见 [开发说明](docs/development.md)。

## 指标与隐私

Rating 来自 mjai-reviewer，综合报告还包含 AI 一致率、5%／10% 恶手率与可核验的段位分。按报告的覆盖数判断样本是否足够。分数依赖模型和样本。[评分口径](docs/metrics.md)

报告、状态与缓存可能包含昵称、UID、UUID 或分享链接。请在分享前检查文件内容。[隐私说明](docs/privacy.md)

## 故障排查与开发

- 登录失败、取谱受限、GPU 回退或缺失指标见 [故障排查](docs/troubleshooting.md)。
- 本地构建、兼容性和测试见 [开发说明](docs/development.md)；候选包校验见 [发行流程](docs/release.md)。
- 提交改动见 [贡献说明](CONTRIBUTING.md)，敏感问题见 [安全反馈](SECURITY.md)。

## 许可与鸣谢

项目整体开源许可与再分发权待确认。当前源码和安装包限于本地开发验收。模型许可证只适用于相应模型材料。[源码来源及分发状态](docs/source-provenance.md)

感谢 [majsoul-mortal-rating](https://github.com/Acet1cAcid/majsoul-mortal-rating)、[Mortal](https://github.com/Equim-chan/Mortal)、[VoidShine-298k](https://huggingface.co/VoidShine/mortal-298k)、[mjai-reviewer](https://github.com/Equim-chan/mjai-reviewer)、[Majsoul-Mortal-Analyzer](https://github.com/ninkjin/Majsoul-Mortal-Analyzer) 与 [牌谱屋](https://github.com/SAPikachu/amae-koromo)。
