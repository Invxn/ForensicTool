# OCR 与语音转写插件（media_transcribe）

用途：对当前案件索引中的截图、扫描件、录音生成带页码或时间戳的可检索文字，规则抽取手机号、邮箱、域名、账号并登记为有来源线索。

## 动作
- `list_media`：按后缀筛选案件索引中的媒体文件（不重算镜像摘要）。
- `transcribe`：`{"inodes": ["..."]}`，导出副本后运行本机RapidOCR（图片）或Whisper tiny / CPU int8（录音），返回页码或时间戳。也可显式配置Tesseract或外部Whisper。
- `import_transcript`：`{"source": "案件内文件路径", "text": "转写文字", "locator": "可选定位"}`，导入外部已生成的转写。
- `extract_clues`：从转写文字抽取线索，登记到当前案件（method 标注需人工核实）。
- `index`：生成 `searchable_index.md`，按定位组织。
- `history`：查看转写记录。

## 权限与限制
- capabilities：case.read / case.export / audit.append / clue.append / process.local。
- 输入 inode 必须来自当前案件清单正常文件；不接受任意路径；导出走内置 Service，含完整性与审计。
- 本机已部署默认引擎。Whisper tiny权重位于`models/faster-whisper-tiny`，来源及摘要见该目录`source.json`；执行时`local_files_only=True`，不会自动下载。首次安装依赖需联网，之后本地识别离线运行。
- 所有输出写入 `case.path/plugin_outputs/media_transcribe`，不修改原镜像或历史审计。
