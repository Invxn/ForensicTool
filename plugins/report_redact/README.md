# 报告脱敏插件（report_redact）

用途：对当前案件已生成的报告制作脱敏副本，遮蔽手机号、邮箱、身份证号、银行卡号；原版保持不变，另存处理记录。

## 动作
- `list_reports`：列出当前案件 reports 目录内的报告。
- `preview`：`{"report": "文件名.md"}`，预览命中与脱敏结果，不落盘。
- `redact`：`{"report": "文件名.md"}`，生成脱敏副本与处理记录。
- `history`：查看处理记录。

## 权限与限制
- capabilities：case.read / audit.append / report.write。
- 只处理当前案件 reports 目录内的 .md/.txt 文件，路径经案件目录校验；原版报告不被修改。
- 遮蔽为规则式（手机号保留前3后4、邮箱遮蔽本地部分、身份证保留前4后2、银行卡保留前6后4），
  不保证覆盖所有敏感信息，脱敏副本须人工复核后方可对外提供。
- 处理记录只含策略、命中计数与双方 SHA-256，不保存任何被遮蔽的明文字符串。
- 输出只写 `case.path/plugin_outputs/report_redact`。
