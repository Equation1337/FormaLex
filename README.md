# FormaLex

FormaLex 是一款在本机运行的写作工作台。你可以在同一个项目中导入资料、起草文稿、逐版审阅并导出终稿。它支持离线写作，也可以接入兼容 OpenAI Chat Completions 的模型服务。

## 主要功能

- **管理资料**。支持导入 PDF、DOCX、Markdown、BibTeX 和 RIS，也可以直接粘贴文本。扫描版 PDF 需要先做文字识别。
- **协同写作**。资料分析、提纲规划、正文撰写和内容审校分工处理。工作台会更新任务状态和正在生成的草稿。
- **审阅与版本**。可以直接编辑文稿、提交退回意见，并逐行比较任意两个版本。恢复旧稿会另存一版，方便保留后续修改。
- **终稿导出**。审核通过后可导出 Word、PDF、LaTeX、Markdown、HTML 和纯文本。
- **本地工作区**。每个账号独立管理项目、资料、对话和版本。支持项目归档、恢复和 JSON 备份。

## 从源码运行

安装 Python 3.11 或更新版本，在仓库根目录运行以下命令。用于导入和导出文档的依赖随源码提供。

```sh
python server.py --open
```

工作台默认打开于 `http://127.0.0.1:8765/`。如果系统提供的是 `python3`，请使用 `python3` 执行命令。可用 `--port` 指定其他端口，用 `--data-dir` 指定工作区目录。在终端按 Ctrl+C 停止服务。首次启动时，可以在示例项目「城市绿地与公共生活」中试用版本比较和审核。

## 发行包

0.3.0 支持以下发行形式，均内置 Python。构建方式见下文。

| 系统 | 架构 | 启动方式 |
| --- | --- | --- |
| Windows 10 / 11 | x86_64 | 双击 `FormaLex.exe`，或双击带版本号的 EXE。独立桌面窗口使用 Microsoft Edge WebView2 Runtime。 |
| Linux | x86_64、ARM64 | 解压后运行 `./formalex`。可运行 `./install-desktop` 将其加入应用菜单。 |
| macOS | Apple 芯片、Intel | 解压后双击 `FormaLex.app`。 |

Linux 和 macOS 版使用默认浏览器显示工作台。Linux 运行时需要 glibc 2.17 或更新版本及 `libgcc_s.so.1`。macOS 内置运行时的最低部署版本为 Intel 10.15、Apple 芯片 11。两个 macOS 包已通过架构、依赖和启动入口检查，仍待 macOS 原生桌面运行验证，当前也尚未进行 Developer ID 签名或公证。

关闭 Windows 窗口会结束它启动的服务。Linux 和 macOS 关闭浏览器标签后会保留服务，再次启动可复用当前工作区。停止服务前请保存文稿，在 Linux 运行 `./formalex --stop`，在 macOS 双击随包提供的「停止 FormaLex.command」。

## 模型和 LaTeX

在「设置 → 模型设置」填写兼容接口地址、模型名称和 API 密钥。启用后，工作流会把与任务相关的要求、资料摘录或草稿发送给你配置的服务商。额度显示支持 DeepSeek 余额、OpenRouter 密钥预算和同源自定义接口，显示结果取决于服务商返回的数据。

本地模式可根据导入的资料生成结构化初稿，并按明确指令替换、删除或追加文字。「设置 → 插件」可以检测已有的 LaTeX 引擎，也可下载安装适合当前平台的 Tectonic。首次下载引擎和宏包需要联网。随包字体支持常规文字 PDF 离线导出，包括中文、常用数学符号和表情。完整的公式排版需要可用的 LaTeX 引擎和宏包。

## 数据位置与迁移

| 系统 | 默认工作区 |
| --- | --- |
| Windows | `%LOCALAPPDATA%\FormaLex\workspace` |
| Linux | `$XDG_DATA_HOME/FormaLex/workspace`，未设置时为 `~/.local/share/FormaLex/workspace` |
| macOS | `~/Library/Application Support/FormaLex/workspace` |

启动器可识别已有的 `workspace-data`。跨设备迁移时，使用「设置 → 数据管理」导出和导入项目备份。备份包含稿件、资料、对话和版本历史，模型密钥需在目标设备重新填写。Windows 使用 DPAPI 保护持久化密钥，Linux 和 macOS 将密钥保存在仅当前系统用户可读写的本地账号文件中。

## 开发、测试与构建

| 路径 | 内容 |
| --- | --- |
| [`server.py`](server.py) 和 [`backend/`](backend/) | 本地 HTTP 服务、项目与版本、模型接入、导入导出 |
| [`web/`](web/) | 工作台、文稿编辑与设置界面 |
| [`tools/`](tools/) | 各平台启动器、打包脚本和测试 |
| [`.github/workflows/release.yml`](.github/workflows/release.yml) | Windows、Linux 和 macOS 的构建及验收流程 |

```sh
python tools/smoke.py
python tools/smoke_platform_formats.py
```

Windows 打包使用 `python tools/package.py --help` 查看参数，需要 Windows x64 CPython 3.12、WebView2 SDK、.NET Framework C# 编译器和 ImageMagick。Linux 和 macOS 打包使用 `python tools/package_unix.py --help` 查看参数，可传入目标架构的可重定位 CPython 运行时归档及其 SHA-256。

在 GitHub Actions 中手动启动「Build and verify desktop releases」，或推送与 `backend/profile.py` 中版本号相符的标签（例如 `v0.3.0`），可构建并验证五个平台与架构组合。成功的构建产物可从对应工作流的 Artifacts 下载。把五个发行包放入 `dist/0.3.0/` 后，运行 `python tools/finalize_release.py` 可生成源码归档和 SHA-256 校验清单。

## 许可证

FormaLex 采用 GNU GPL v3.0。请参阅 [LICENSE](LICENSE)。随包运行时、库和字体适用各自的上游许可，详见 [`tools/licenses/`](tools/licenses/) 和 [`backend/vendor/`](backend/vendor/)。
