# 证迹 · ForensicTool

面向磁盘镜像分析、证据交付复核和插件扩展的 Windows 桌面取证工具。当前版本：**2.17.1**。

证迹以案件组织镜像、文件索引、派生证据和审计记录。AI 案件助手通过 MCP 调用取证功能与插件，将执行结果关联为带来源引用的分析报告；软件帮助模块提供基于本地知识库的功能说明、悬停提示和问答。

技术栈：Python · PySide6 · Fluent Widgets · The Sleuth Kit（TSK）。

## 主要功能

| 模块 | 功能 |
| --- | --- |
| 案件与镜像 | 案件隔离、分区识别、目录索引、分页浏览、后缀筛选和文件预览 |
| 完整性与交付 | SHA-256 固定与复核、单个或批量导出、原件与副本核验、追加式审计记录 |
| 分析与报告 | 时间线、中文异常定位、带来源引用的 Markdown 报告和结构化分析结果 |
| AI 案件助手 | MCP 工具调用、插件联动、可编辑任务模板、模型与权限配置、长结果分页和执行记录 |
| 软件帮助 | 版本化本地知识库、悬停提示、问答窗口和可拖动的动画角色 |
| 插件流水线 | 按依赖顺序执行多个本地插件，显示逐步进度、逐文件结果与失败原因 |

### 镜像格式

支持 RAW、分段 RAW、E01/EWF、VHD/VHDX、VMDK、VDI 和 ISO。AFF 接入需要额外配置 AFFLIB / affcat。格式与依赖说明见[多格式镜像读取说明](docs/多格式镜像读取说明.md)。

### 内置插件

- **AI 案件助手**：资料整理、证据问答、工具执行与分析报告。
- **浏览器痕迹**：解析支持的浏览历史与下载记录，保留来源定位。
- **OCR / 语音转写**：本地中文识别与带时间片段的语音转写。
- **音频筛查**：按窗口输出声学检测评分；视频检测预留外部模型接口。
- **报告脱敏**：生成脱敏副本并记录处理结果。
- **Git 签名快照**：本地快照、签名与历史核验。

## 快速开始

### 环境要求

- Windows 10 / 11 x64
- Python 3.12 x64
- 首次安装时可访问 Python 包源及模型下载源

下载并解压源码，双击根目录的 **一键准备并启动.cmd**，或在项目目录执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1 -WithMediaInference
powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1
```

后续可通过 `start.bat` 或 `start.vbs` 启动。

安装脚本会创建虚拟环境、安装依赖，并下载约 75.5 MB 的 Whisper tiny 权重进行 SHA-256 校验。依赖与模型准备完成后，核心取证和本地插件可离线运行；远程模型服务与联网检索需要网络。

### 离线部署

准备 Python wheel 目录和 Whisper 权重文件后，可使用本地文件安装：

```powershell
python -B .\tools\restore_whisper_weights.py --from-file <权重文件路径>
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1 -WithMediaInference -Wheelhouse <wheel目录>
```

## 基本流程

1. 新建案件，登记案件信息和初步调查方向。
2. 选择位于案件库之外的镜像，核对分区、固定 SHA-256 并建立索引。
3. 浏览文件、查看时间线，或运行所需插件及离线流水线。
4. 在 AI 案件助手中确认检材与授权范围，执行分析并沿引用核查结果。
5. 完成交付复核，导出证据副本与报告。

AI 模型服务、API 密钥、任务模板及调用权限在**插件中心 → AI 案件助手 → 配置**中设置。软件帮助模块用于功能解释与入口导航，案件操作在 AI 案件助手工作台执行。

## 插件开发

插件 API v1 通过清单声明动作、参数和配置，由宿主完成生命周期管理与案件访问检查。开发文档与示例：

- [插件开发规范](docs/插件开发规范.md)
- [插件示例](examples/plugins/case_summary/)
- [软件知识库](docs/software_knowledge/)

第三方插件作为受信 Python 代码执行，安装前需审阅其来源与实现。

## 项目结构

| 目录 / 文件 | 作用 |
| --- | --- |
| `desktop.py`、`*_ui.py` | 原生桌面、插件页面、AI 工作流与结果阅读 |
| `backend/` | 案件服务、镜像适配、索引、校验、审计、MCP 与 AI 运行时 |
| `plugins/` | 内置插件及清单 |
| `docs/software_knowledge/` | 使用知识与控件说明 |
| `examples/plugins/` | 第三方插件示例 |
| `tests/` | 自动化测试 |
| `tools/engine/`、`models/` | 本地媒体引擎、模型配置与权重 |
| `assets/`、`vendor/` | 界面素材、第三方组件与许可 |

## 测试

在已配置依赖的独立测试环境中运行：

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
```

测试使用临时案件与合成样本；模型协议用例采用模拟服务，取证工具通过本地接口执行。

## 安全与许可

运行数据与模型凭据保存在本地。数据管理、远程模型授权及插件信任边界见[安全说明](SECURITY.md)。

项目自有代码采用 [GPL-3.0](LICENSE)。第三方组件、模型及角色素材遵循各自许可与署名要求，见[第三方说明](THIRD_PARTY_NOTICES.md)。
