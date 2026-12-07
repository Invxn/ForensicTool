# 证迹 · ForensicTool

Windows 桌面电子数据取证与案件分析工具。当前版本 **2.17.1**。

采用 Python、PySide6 / Fluent Widgets 和 The Sleuth Kit（TSK）。核心取证离线运行，AI 服务由使用者自行配置与授权。

## 功能

- 案件隔离、镜像加载、分区识别与完整目录索引。
- SHA-256 证据固定、文件浏览与正文预览、单个或批量导出。
- 原件/工作副本/导出副本及追加式审计日志的交付复核。
- 时间线、中文诊断、带来源的 Markdown 报告。
- RAW、分段 RAW、E01/EWF、VHD/VHDX、VMDK、VDI、ISO；AFF 另需 AFFLIB / affcat。
- 六个自带插件：AI 案件助手、浏览器痕迹、OCR/语音转写、音频筛查、报告脱敏、Git 签名快照。
- MCP 工具调用、可编辑任务模板、模型与权限配置、结构化分析报告、完整执行记录和长结果分页。
- 版本化本地知识库、悬停提示、问答窗口和可拖动的动画角色。
- 离线插件流水线、逐文件结果、任务进度、取消与记录留档。

音频筛查输出模型窗口评分；视频鉴伪为扩展接口。Git 快照为本机签名，不自动上链。

## 安装与运行

环境：Windows 10/11 x64、Python 3.12 x64。下载源码后，双击根目录 **一键准备并启动.cmd**。首次安装 Python 依赖需要网络；安装完成后，核心功能与已部署的本地模型可离线使用。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1 -WithMediaInference
powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1
```

后续可双击 `start.bat` 或 `start.vbs` 启动。源码分发与免安装 EXE 不同，不能只下载一个 Python 文件运行。

本仓库保留镜像读取器、音频筛查权重、Whisper 模型配置及各自许可。首次执行“一键准备并启动.cmd”时，安装脚本会从公开来源下载约 75.5 MB 的 Whisper tiny 权重，并按随附 SHA-256 校验；权重不写入 Git 提交。也可用 `tools/restore_whisper_weights.py --from-file <本地权重文件>` 离线恢复。配置完成后，语音转写在本地运行。Python 离线依赖安装可使用 `setup.ps1 -WithMediaInference -Wheelhouse <目录>`；运行前请先用上述恢复命令备好权重。

首次启动创建新的本机账户和空白案件列表。原始镜像应放在案件库之外。AI 初始无密钥，可在插件中心打开 AI 设置，输入自己的模型服务、密钥与权限。远程模型与联网检索需要网络。

## 项目结构

| 目录 / 文件 | 作用 |
| --- | --- |
| `desktop.py`、`*_ui.py` | 原生桌面、插件页面、AI 工作流与结果阅读 |
| `backend/` | Service、案件、索引、校验、审计、MCP 与 AI 运行时 |
| `plugins/` | 六个内置插件与 API v1 清单 |
| `docs/software_knowledge/` | 版本化使用知识与控件说明 |
| `examples/plugins/` | 第三方插件示例 |
| `tests/` | 隔离用例与回归测试 |
| `tools/engine/`、`models/` | 本地 OCR、转写与音频模型 |
| `assets/`、`vendor/` | 产品素材、第三方读取组件与许可 |

插件开发请阅读 [插件开发规范](docs/插件开发规范.md)。第三方 Python 插件是受信代码，安装前应审阅其来源与实现。

## 测试

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
```

自动化用例使用临时案件和合成样本。部分历史环境脚本依赖额外工具，应先检查其前置条件。模型协议测试使用模拟响应配合实际 MCP 执行；真实服务效果取决于使用者配置的模型。

## 隐私与开源

公开版本从独立干净目录建立提交历史，不包含开发者姓名、学号、API 密钥、账户令牌、签名私钥、案件、聊天记录、个人报告或开发环境。请勿将自己的 `data/`、`.env` 或带私人检材的输出目录提交到仓库。详情见 [SECURITY.md](SECURITY.md)。

项目自有代码采用 GPL-3.0，第三方组件、模型和角色素材保留各自许可与署名，见 [第三方说明](THIRD_PARTY_NOTICES.md)。
