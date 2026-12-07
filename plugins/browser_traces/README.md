# 浏览器痕迹分析插件（browser_traces）

用途：解析用户从浏览器导出的历史与下载记录，按访问时间排序，规则标注诈骗/可疑域名并登记为有来源线索。

## 支持的导出格式
- SQLite：Chrome/Edge 的 `History`（urls / visits / downloads）、Firefox 的 `places.sqlite`（moz_places / moz_historyvisits / moz_downloads）。
- CSV / TXT / JSON / JSONL：含 url / title / time 等常见字段的导出文件。

原始数据须先作为文件加入当前案件并导出副本；插件不读取浏览器安装目录，不联网。

## 动作
- `list_sources`：从案件索引筛选候选导出文件。
- `analyze`：`{"inodes": ["..."], "register_high": true}`，只读解析；`register_high` 为真时把 high 级域名登记为线索。
- `mark_domain`：`{"domain": "...", "source": "案件内文件路径", "locator": "可选"}`，人工确认登记域名。
- `report`：生成带来源与理由的痕迹分析报告。
- `history`：查看解析记录。

## 权限与限制
- capabilities：case.read / case.export / audit.append / clue.append / process.local。
- SQLite 以 `mode=ro` 只读打开，不修改导出文件；输出只写 `case.path/plugin_outputs/browser_traces`。
- 风险规则：Punycode、IP 直连、高风险 TLD、可疑关键词、数字同形字。命中为启发式提示，
  不等于诈骗或犯罪认定；自动登记仅在 `register_high` 显式开启，method 标注需人工核实。
- 时间戳来自来源文件字段（Chrome 自 1601、Firefox 自 1970 纪元换算）；字段缺失时如实留空。
