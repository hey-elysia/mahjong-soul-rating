# 本地构建与发行验收

`VERSION` 是工程版本的来源。构建输入由 `scripts/Build.ps1` 的文件白名单定义。示例从源码根运行，目标 ZIP 应尚未存在。

构建将文本统一为 UTF-8，Windows 脚本使用 CRLF，其余文本使用 LF；ZIP 条目顺序和时间戳固定。复验时使用相同 PowerShell 与压缩运行库，比较 ZIP 的 SHA-256。`git archive` 导出的纯净源码无需本机开发环境路径即可运行构建脚本；ONNX 是显式提供并核对散列的可选输入。

```powershell
& .\scripts\Build.ps1 -Archive 'dist/windows.zip' -SkillArchive 'dist/skill.zip'
Get-FileHash -Algorithm SHA256 'dist/windows.zip', 'dist/skill.zip'
```

候选发行可使用同一白名单构建入口，自动生成两种 ZIP、`SHA256SUMS.txt` 和环境记录 `BUILD.json`。目标目录必须尚未存在，避免覆盖之前的候选包。

```powershell
& .\scripts\Build-Release.ps1 -Destination 'dist/0.1.0-candidate'
```

安装包的 `mahjong-soul-rating/assets/documentation/` 包含中英文 README、安装使用指南及源码分发状态说明。包内模型许可不代表项目整体已经获得再分发授权。候选包标记仅限本地验收；正式发行前仍需通过下列门槛。

可显式传入 `-OnnxPath` 指向清单锁定的 ONNX。构建会校验散列；装入发行包前还需完成模型分发义务审核。ZIP 自带版本、安装或 Skill 入口与必要的配置；运行时、权重与 wheel 按对应清单从发布源下载。

候选验收时检查 ZIP 成员、SHA-256、版本与安装入口。保留固定构建环境记录并复核重复构建。使用独立的安装状态、Skill 和输出目录验证首次安装与升级。验收续跑、报告生成、CPU 及 DirectML；真实账号验证须单独授权。

公开发行前需确认原项目及第三方再分发权、模型对应材料与依赖通知、依赖安全、服务条款、冒烟测试和隐私扫描。完成正式授权后，再用实际批准的版本标签和候选包制作发布说明及校验文件。
