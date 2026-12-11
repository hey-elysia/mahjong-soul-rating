# Mahjong Soul Rating

Mahjong Soul Rating 是我发起并维护的 Windows 雀魂赛后复盘整合项目。它把国服四麻半庄牌谱、本地 Mortal 评分和趋势报告串在一起，便于回看一段时间内的表现。

![综合报告示例。图中演示玩家、对局、日期和分数均为合成数据。](sample-report.png)

*图中展示 32 场合成对局。UID 101 为演示编号，图中没有真实账号或牌谱。*

## 功能

| 功能 | 说明 |
| --- | --- |
| 选择对局 | 支持金南、玉南和王座南入口，默认最近 50 场玉南。王座南真实批次尚待验证。 |
| 获取或导入牌谱 | 在服务规则允许且账号本人授权时获取完整牌谱。已有任务也可导入合法取得的 Tenhou 6 JSON。 |
| 本地评分 | 通过 Mortal Community VoidShine-298k 进行赛后评分。Windows x64 支持 CPU 和具备相应运行环境时的 DirectML。 |
| 查看结果 | 综合报告展示 Rating、AI 一致率、5%／10% 恶手率、顺位及可取得的段位分，并标注数据覆盖。可导出 PNG、CSV、XLSX 和 JSON。 |
| 中断后继续 | 按场保存检查点和缓存，重新打开原任务可继续处理未完成的场次。项目也提供 Codex Skill 入口。 |

本地已验证安装、升级、续跑、CPU 与 DirectML 同场评分和金南单场在线取谱。此处分享项目介绍和合成示例图。程序源码、安装包和模型文件仍在本地保存，公开下载暂未开放。

## 延伸阅读

- [评分与报告口径](docs/metrics.md)
- [隐私与本地数据](docs/privacy.md)
- [第三方来源与鸣谢](THIRD_PARTY_NOTICES.md)

## 鸣谢

项目基于 **Acet1cAcid** 的工具做整合，保留并改编了部分上游代码。[majsoul-mortal-rating](https://github.com/Acet1cAcid/majsoul-mortal-rating)

本地分析使用 **Equim-chan** 的 Mortal 与 mjai-reviewer，以及 **VoidShine** 的模型权重。[Mortal](https://github.com/Equim-chan/Mortal) · [mjai-reviewer](https://github.com/Equim-chan/mjai-reviewer) · [VoidShine 模型](https://huggingface.co/VoidShine/mortal-298k)

感谢 **ninkjin** 提供便携运行时和取谱组件，以及 **SAPikachu** 提供可选战绩数据服务。[Majsoul-Mortal-Analyzer](https://github.com/ninkjin/Majsoul-Mortal-Analyzer) · [牌谱屋](https://github.com/SAPikachu/amae-koromo)

第三方代码、模型和服务归各自作者及权利人。鸣谢说明项目来源，项目整体许可及再分发权仍待确认。
