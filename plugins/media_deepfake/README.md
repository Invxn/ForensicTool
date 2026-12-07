# 音视频鉴伪筛查插件（media_deepfake）

对当前案件中的录音/视频做**鉴伪筛查**，结果为概率性提示，必须人工复核，不作真伪认定。

## 功能边界

- **语音**：调用本机RawNetLite轻量模型（IJCNN 2025，MIT），CPU可跑，无需联网。对整段录音逐个3秒窗口检测，尾窗补零；返回窗口起止位置、分数、整体均值、最高窗口分数和覆盖时长。分数未经概率校准。
- **视频**：**仅预留接口**。未安装视频模型时一律返回 `needs_engine`，不会伪造结论；用户自行安装模型并配置 `video_detector_cmd` 后可导入其结论（`import_verdict`）。
- 不修改原镜像；只处理案件清单中的正常文件，内容通过 `export` 导出只读副本后检测。

## 动作

- `list_media`：列出案件中的音视频（区分 audio/video）。
- `detect`：`{"inodes": ["..."]}`，语音走 RawNetLite，视频走预留接口。
- `import_verdict`：`{"source": "/AUDIO.WAV", "verdict": "外部工具判定疑似拼接", "tool": "某工具", "score": 0.7}`，导入外部结论。
- `history`：查看鉴伪记录；`report`：生成带免责声明的筛查报告。

## 设置

- `detector_cmd`：推理适配器路径，留空则自动用 `tools/engine/rawdetect.py`。
- `model`：`rawnet_lite`（默认）等 5 个已下载权重之一。
- `threshold`：疑似伪造阈值（默认 0.5）。
- `video_detector_cmd`：视频引擎命令，留空表示未安装（默认）。
- `max_mb`：单文件大小上限（默认 50 MB）。

## 依赖与安装

语音检测需在本机Python环境安装CPU版torch，并将RawNetLite权重放到`models/rawnetlite/weights/`（MIT许可见`models/rawnetlite/LICENSE`）。本机已经部署；常见音频格式由FFmpeg在临时目录解码，逐窗读取，不一次载入整段PCM。缺引擎时返回`needs_engine`。

## 合规提示

模型训练域为 FakeOrReal / ASVspoof2021 / CodecFake，对未见生成器泛化能力不明。输出分数只是统计提示，受压缩、转码、背景噪声影响很大。**不得据此认定文件真伪或作出处置决定。**
