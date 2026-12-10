# 本地开发与历史数据兼容

`app/` 存放唯一一份应用源码。`skill/mahjong-soul-rating/` 存放 Skill 定义、脚本和依赖清单。`installer/` 存放 Windows 安装入口。构建从白名单复制文件到独立的 `build/` 子目录。`VERSION` 记录本地工程版本，构建将其放到 Skill 的 `assets/VERSION`。

## 本地入口

使用项目自己的 Python 环境安装 `requirements.txt`，然后运行 `python mahjong_rating.py --help`，也可直接调用 `python app/mahjong_rating.py`。`run.bat` 启动项目 `.venv` 中的 Tkinter GUI。便携运行时、权重与报告依赖的固定版本见 Skill 的 `assets/runtime.json` 和 `assets/wheels.json`。

`powershell -NoProfile -File scripts/Build.ps1` 会生成包含安装入口和 Skill 的暂存目录。可传入显式的 `-OnnxPath`，其 SHA-256 必须匹配清单。若未提供，仍可使用 CPU，安装时也可复用通过校验的已有 ONNX。使用 `-Archive` 和 `-SkillArchive` 指定两个本地 ZIP 的输出路径。这些产物仅供本地验收。

## 自动化验收

在 Windows x64 的 Python 3.12 虚拟环境中，安装轻量报告测试依赖，然后执行与 CI 相同的验证入口。

```powershell
python -m pip install --only-binary=:all: -r tests/requirements.txt
& ./scripts/Test-Local.ps1
```

可用 `-Python <解释器路径>` 指定虚拟环境中的 Python。脚本检查 Git 跟踪文件和 Python、PowerShell 语法，运行离线用例，校验无模型 ZIP 的成员和内容，并验证错误的 ONNX 散列会被拒绝。构建检查产物留在忽略的 `build/`。

只运行回归用例可执行 `python -I -B -X utf8 tests/run_offline.py`。测试进程使用独立临时目录，拒绝网络连接、域名解析与子进程。合成牌谱和检讨样本见 `tests/fixtures/`，用于验证导入与评分解析，不代表真实模型输出。安装器运行依赖由自己的清单维护。

GitHub Actions 在 Windows 上执行同一入口，工作流使用只读权限。真实账号、全新部署、CPU 和 DirectML 推理仍属于单独的实机验收，请使用独立安装状态和输出目录。[发行验收](release.md)

## 继续历史任务

在独立目录验证时，将原项目的 `rating_out` 所需子目录复制到测试根。保留模型标识目录、任务目录、牌谱、逐局检讨与战绩缓存的相对布局。使用 `MAJSOUL_RATING_OUTPUTS` 选择这份副本，用 `MAJSOUL_RATING_RUNTIME` 显式指定准备好的运行时。

重绘报告时可运行以下命令，其中路径应指向含 `results.json` 的任务目录。

```powershell
python mahjong_rating.py --resume --report-only --no-show --out '<任务副本>'
```

旧任务仍使用原有字段和模型标识。加载时校验正整数 UID、房间、对局编号与座位；未确定座位的记录仍允许使用空值。格式错误会终止该任务。报告重绘会写入任务目录，请在副本中验证。GUI 的「继续上次」可能读取缓存中的原任务绝对路径，隔离测试应显式指定任务副本。

若确有早期 batchmortal 历史，设置 `MAJSOUL_RATING_LEGACY_HISTORY` 可读取其中的清单和分析缓存。牌谱屋授权密钥仍可从 GUI 显式输入。新工程的牌谱屋请求状态保存在其输出目录，请在完成已有冷却期后再切换到新工程测试在线取谱。

Skill 升级验收应使用独立的 `-StateRoot`、`-InstallRoot` 和 `-OutputRoot`。默认参数指向用户正常安装位置。
