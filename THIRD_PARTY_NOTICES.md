# 第三方声明 / Third-Party Notices

本整合项目由我发起并维护。我的贡献是 Mahjong Soul Rating 的工作流整合、维护和工程化。下列代码、模型、工具和服务归各自作者及权利人。作者使用上游公开署名。

I founded and maintain this integration. The upstream code, models, tools, and services below are credited to their respective authors and rights holders. Attribution does not grant redistribution rights or set a license for the integration.

| 组件 | 作者及上游 | 使用或修改方式 | 已记录的许可与分发状态 |
| --- | --- | --- | --- |
| majsoul-mortal-rating | [Acet1cAcid](https://github.com/Acet1cAcid/majsoul-mortal-rating/tree/527348cd1a5197a77c6c38a08775a13293bc3df0) | 源码起点。整合版保留并改编了其中的评分工具、数据与图表逻辑，相关代码位于 `app/`。 | 已审计的上游提交未发现明确许可证，再分发权待确认。 |
| Majsoul-Mortal-Analyzer | [ninkjin 与贡献者](https://github.com/ninkjin/Majsoul-Mortal-Analyzer/releases/tag/v2.2.1) | 安装时直取 v2.2.1 便携运行时。整合版参考其组件接口，封装本机取谱与推理流程。 | 已审计资料指向 AGPL-3.0-or-later。便携包内各组件仍按各自许可处理。 |
| Mortal / libriichi | [Equim-chan 与贡献者](https://github.com/Equim-chan/Mortal) | 使用便携运行时内的推理框架和 libriichi 0.1.0，以外层适配代码连接本地分析与报告流程。 | 已审计运行时资料指向 AGPL-3.0-or-later。 |
| VoidShine Mortal 298k | [VoidShine](https://huggingface.co/VoidShine/mortal-298k/tree/dbbea7e3d34f99ec43fc4834ab7f2aaaed70b6ee) | 基于 Equim-chan 的 Mortal。原 PTH 安装时从模型仓库直取。本地候选包另含由该权重转换的 DirectML ONNX、配置和模型许可文本。 | 模型卡标注 AGPL-3.0。ONNX 对应材料与通知义务尚未结案。 |
| mjai-reviewer | [Equim-chan 与贡献者](https://github.com/Equim-chan/mjai-reviewer) | 便携运行时提供 1.5.10 可执行文件，整合版通过进程调用并解析逐局检讨结果。历史网页兼容入口使用其 [Mortal 服务](https://mjai.ekyu.moe/)。 | 已审计源码标注 Apache-2.0。候选包不直接装入该可执行文件。 |
| tensoul | [ssttkkl](https://github.com/ssttkkl/tensoul) | 便携运行时内的牌谱相关依赖，整合版使用运行时提供的取谱接口。 | 已审计的 0.1.8 安装元数据标为 MIT。 |
| amae-koromo（牌谱屋） | [SAPikachu 与贡献者](https://github.com/SAPikachu/amae-koromo) | 可选的外部战绩和历史对局数据服务。 | 服务访问与软件再分发分别处理，按服务方实际授权及访问规则使用。 |
| 雀魂麻将、牌谱工房 | [雀魂官网](https://www.maj-soul.com/) · [牌谱工房组件来源](https://github.com/ninkjin/Majsoul-Mortal-Analyzer) | 雀魂是对局来源。牌谱工房是可选的转换服务。 | 两者的服务条款和账号授权须分别判断。项目为独立的赛后复盘工具。 |

便携运行时还包含 [CPython（Python Software Foundation 与贡献者）](https://github.com/python/cpython)、[PyTorch 项目](https://github.com/pytorch/pytorch)、[UnityPy（K0lb3 与贡献者）](https://github.com/K0lb3/UnityPy) 和 [aiohttp（aio-libs 与贡献者）](https://github.com/aio-libs/aiohttp) 等组件。报告和 DirectML 使用 [Matplotlib](https://github.com/matplotlib/matplotlib)、[NumPy](https://github.com/numpy/numpy)、[Pillow](https://github.com/python-pillow/Pillow)、[fontTools](https://github.com/fonttools/fonttools)、[openpyxl](https://foss.heptapod.net/openpyxl/openpyxl)、[ONNX Runtime（Microsoft 与贡献者）](https://github.com/microsoft/onnxruntime) 等依赖。具体下载版本、项目源和校验值以工程的运行时与 wheel 清单为准。各依赖的版权、许可和 NOTICE 适用于其对应文件。

本声明记录已知来源及整合方式。鸣谢不构成原作者背书或再分发授权，也不替代正式分发所需的完整许可文本、版权声明、NOTICE 和对应源码材料。项目整体许可证仍未确定，脱敏源码和安装包仅用于私有验收。
