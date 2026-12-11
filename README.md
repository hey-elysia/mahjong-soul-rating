# Mahjong Soul Rating · 雀魂 Rating 查询与 AI 复盘

[![Windows CI](https://github.com/hey-elysia/mahjong-soul-rating/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/hey-elysia/mahjong-soul-rating/actions/workflows/ci.yml?query=branch%3Amain)
[![Release v0.1.0 prerelease](https://img.shields.io/badge/Release-v0.1.0%20pre--release-8250df)](https://github.com/hey-elysia/mahjong-soul-rating/releases/tag/v0.1.0)
[![Windows x64](https://img.shields.io/badge/Windows-x64-0078d4)](docs/installation.md)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776ab)](.github/workflows/ci.yml)
[![Mortal VoidShine-298k](https://img.shields.io/badge/Mortal-VoidShine--298k-2f6f64)](https://huggingface.co/VoidShine/mortal-298k)
[![Codex Skill](https://img.shields.io/badge/Codex-Skill-343a46)](skill/mahjong-soul-rating/SKILL.md)

[English](README.en.md)

在 Windows 上查询雀魂战绩、批量跑谱，并用 Mortal Community VoidShine-298k 在本地分析国服四麻半庄。雀魂评分报告汇总每场 Rating、AI 一致率、5%／10% 恶手率及可核验的战绩数据。

- **批量牌谱分析**：按房间和局数选择对局，可导入完整牌谱；按场保存处理进度，支持续跑。
- **本地 AI 复盘**：支持 CPU，在环境兼容时可使用 DirectML GPU 加速；可从 Codex Skill 或 PowerShell 启动。
- **报告导出**：生成 PNG 综合图，并提供 XLSX、CSV、JSON 明细。

![综合报告示例，采用合成数据](docs/images/sample-report.png)

*示例使用合成对局与评分，未使用真实账号或牌谱。*

## 支持范围

| 项目 | 当前范围 |
|---|---|
| 系统 | Windows x64，PowerShell，Tkinter GUI |
| 房间 | 玉南、金南、王座南；默认最近 50 场玉南 |
| 取谱 | 本人授权的国服账号，或向已建立的任务导入合法取得的完整 Tenhou 6 JSON |
| 评分 | VoidShine-298k；CPU、可用时 DirectML |

支持金南、玉南和王座南取谱。在线取谱须符合服务条款与授权，遇限制时会暂停或停止。历史网页 4.1b 兼容入口受外部服务约束。

## 快速安装

从 [v0.1.0](https://github.com/hey-elysia/mahjong-soul-rating/releases/tag/v0.1.0) 下载 Windows x64 ZIP 和 `SHA256SUMS.txt`，核对散列后解压并双击 `Install.cmd`。安装器默认把 Skill 放到 `~/.agents/skills/mahjong-soul-rating`。首次部署可能从 GitHub、Hugging Face 和 PyPI 下载约 450 MB，另需解压空间。自定义目录、备份和卸载见 [安装说明](docs/installation.md) · [版本记录](https://github.com/hey-elysia/mahjong-soul-rating/blob/main/CHANGELOG.md)。

## 使用 Codex Skill

在支持 Skill 的 harness会话中调用。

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

## 鸣谢

我发起并维护 Mahjong Soul Rating 整合项目，负责将取谱、评分、续跑、报告和 Windows 安装流程整合在一起。上游代码、模型和服务归各自作者及权利人。

- **Acet1cAcid** 的项目是本工程的代码起点。整合版保留并修改了部分上游代码，包括评分工具和图表逻辑。[majsoul-mortal-rating](https://github.com/Acet1cAcid/majsoul-mortal-rating)
- **Equim-chan** 的 Mortal 提供推理框架，mjai-reviewer 执行逐局检讨；**VoidShine** 提供本地评分使用的 298k 模型权重。[Mortal](https://github.com/Equim-chan/Mortal) · [mjai-reviewer](https://github.com/Equim-chan/mjai-reviewer) · [VoidShine 模型](https://huggingface.co/VoidShine/mortal-298k)
- **ninkjin** 的 Analyzer 提供便携运行时和取谱组件；**SAPikachu** 的牌谱屋为可选的战绩查询提供数据服务。[Majsoul-Mortal-Analyzer](https://github.com/ninkjin/Majsoul-Mortal-Analyzer) · [牌谱屋](https://github.com/SAPikachu/amae-koromo)

鸣谢用于说明来源。项目整体许可与再分发权仍待确认。模型许可证只适用于相应材料。[第三方声明](THIRD_PARTY_NOTICES.md) · [源码来源及分发状态](docs/source-provenance.md)
