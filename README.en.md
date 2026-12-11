# Mahjong Soul Rating · Batch replay analysis with Mortal

[![Windows CI](https://github.com/hey-elysia/mahjong-soul-rating/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/hey-elysia/mahjong-soul-rating/actions/workflows/ci.yml?query=branch%3Amain)
[![Release v0.1.0 prerelease](https://img.shields.io/badge/Release-v0.1.0%20pre--release-8250df)](https://github.com/hey-elysia/mahjong-soul-rating/releases/tag/v0.1.0)
[![Windows x64](https://img.shields.io/badge/Windows-x64-0078d4)](docs/installation.md)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776ab)](.github/workflows/ci.yml)
[![Mortal VoidShine-298k](https://img.shields.io/badge/Mortal-VoidShine--298k-2f6f64)](https://huggingface.co/VoidShine/mortal-298k)
[![Codex Skill](https://img.shields.io/badge/Codex-Skill-343a46)](skill/mahjong-soul-rating/SKILL.md)

[简体中文](README.md)

Look up match history and run batch replay analysis for four-player Mahjong Soul China South matches on Windows. This Majsoul Rating tool uses Mortal Community VoidShine-298k for local AI review and reports per-match Rating, AI agreement, serious mistake rates, and available match statistics.

- **Batch replay analysis:** Select a room and match count, import complete replays, and resume from progress saved after each match.
- **Local Mortal review:** Run on CPU or use DirectML GPU acceleration when available. Start with the Codex Skill or from PowerShell.
- **Report exports:** View a PNG dashboard and export XLSX, CSV, or JSON data.

![Dashboard preview made with synthetic data](docs/images/sample-report.png)

*The preview uses fictional matches and ratings.*

## Supported workflow

| Item | Scope |
|---|---|
| Platform | Windows x64 with PowerShell and a Tkinter GUI |
| Rooms | Four-player South matches on Mahjong Soul China. Jade, Gold, and Throne rooms. The default is the latest 50 Jade South matches |
| Replays | Use your own authorized China account, or import complete Tenhou 6 JSON that you obtained lawfully into an existing job |
| Analysis | VoidShine-298k on CPU or DirectML when available |

Gold South and Jade South have been tested in real batches. Throne South awaits equivalent validation. Follow the service terms and any replay access limits. The legacy web 4.1b entry depends on an external service.

## Quick start

Download the Windows x64 ZIP and `SHA256SUMS.txt` from the [v0.1.0 prerelease](https://github.com/hey-elysia/mahjong-soul-rating/releases/tag/v0.1.0). Verify the ZIP's checksum, extract it, and double-click `Install.cmd`. The installer defaults to `~/.agents/skills/mahjong-soul-rating`. First-time setup may download around 450 MB from GitHub, Hugging Face, and PyPI, and requires additional disk space to unpack. See [installation, backup, and removal](docs/installation.md) in Chinese and the [changelog](https://github.com/hey-elysia/mahjong-soul-rating/blob/main/CHANGELOG.md).

## Codex Skill

In a Codex session with the Skill installed, try this prompt.

> $mahjong-soul-rating Review the latest 20 Gold South matches for my authorized account. Open the local sign-in window and tell me where the report was saved.

Enter your China account email and game password in the local window. To resume, ask Codex to continue the last saved job or select a task folder as described in the [usage guide](docs/usage.md).

## Run from PowerShell

```powershell
$skill = Join-Path $env:USERPROFILE '.agents/skills/mahjong-soul-rating'
& (Join-Path $skill 'scripts/run.ps1') -Room gold -Games 20
```

From a prepared source checkout, launch the GUI with `run.bat` or view CLI options with `python mahjong_rating.py --help`. See [local development](docs/development.md) for the runtime configuration.

## Metrics and privacy

mjai-reviewer produces the per-match Rating. The dashboard also reports AI agreement, the 5% and 10% serious-mistake rates, and verifiable rank-point changes. Check coverage before interpreting a sample. Ratings depend on the model and selected matches. See [metric definitions](docs/metrics.md).

Reports and local caches may contain nicknames, player IDs, replay IDs, and share links. Review these files before sharing. See [privacy and data storage](docs/privacy.md).

## Troubleshooting and development

- [Troubleshooting](docs/troubleshooting.md) covers sign-in, replay limits, downloads, and GPU fallback.
- [Development](docs/development.md) covers local builds, compatibility, and tests. [Release checks](docs/release.md) cover ZIP verification.
- See [contributing](CONTRIBUTING.md) and [security reporting](SECURITY.md).

## Acknowledgements

I started and maintain the Mahjong Soul Rating integration, which brings together replay retrieval, scoring, checkpoint recovery, reporting, and Windows installation. Third-party code, models, and services remain credited to their respective authors and rights holders.

- **Acet1cAcid** created the upstream tool. This integration retains and adapts parts of its source, including rating and chart logic. [majsoul-mortal-rating](https://github.com/Acet1cAcid/majsoul-mortal-rating)
- **Equim-chan** provides the Mortal inference framework and mjai-reviewer game review tool. **VoidShine** provides the 298k model weights used for local scoring. [Mortal](https://github.com/Equim-chan/Mortal) · [mjai-reviewer](https://github.com/Equim-chan/mjai-reviewer) · [VoidShine model](https://huggingface.co/VoidShine/mortal-298k)
- **ninkjin** provides the Analyzer portable runtime and replay retrieval components. **SAPikachu** provides the optional amae-koromo match history service. [Majsoul-Mortal-Analyzer](https://github.com/ninkjin/Majsoul-Mortal-Analyzer) · [amae-koromo](https://github.com/SAPikachu/amae-koromo)

These credits identify the sources. Redistribution rights and the overall project license remain unresolved. Model terms apply to their respective materials. [Third-party notices](THIRD_PARTY_NOTICES.md) · [Source provenance](docs/source-provenance.md)
