"""内置只读文件预览器：让软件自己能"读取大部分文件"，而不是只会输出成品。

取证规范（NIST SP 800-86 / CFTT 思路）在 UI 层的落地：
  1. 只读原则 —— 所有文件均以只读方式打开（二进制 'rb' / SQLite 只读 URI），预览不改原件；
  2. 完整性可见 —— 每次预览都展示字节数、SHA-256 与文件头魔数，可人工比对；
  3. 未知类型不猜 —— 识别不了的格式如实给"十六进制视图"，不假装看懂。

支持的预览类型：
  文本（txt/log/md/xml/html/ini/json/脚本等，UTF-8/GBK 自适应）
  图片（png/jpg/bmp/gif/webp 等）
  音频（wav/mp3 等，内置播放）
  视频（mp4 等，内置播放）
  CSV/TSV（表格视图）
  JSON（美化视图 + 解析失败回退原文）
  ZIP 压缩包（列目录）
  SQLite 数据库（列库表 + 抽样行）
  PDF（装了 pypdf 则提取文字，否则元信息 + 十六进制）
  其余类型：十六进制视图 + 魔数识别
"""
import hashlib, json, csv, zipfile, sqlite3, os
from pathlib import Path
from datetime import datetime
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QPixmap, QDesktopServices
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QTextBrowser, QTableWidget,
    QTableWidgetItem, QAbstractItemView, QHeaderView, QTabWidget, QApplication, QComboBox, QWidget)
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtMultimediaWidgets import QVideoWidget
from qfluentwidgets import PushButton, PrimaryPushButton, BodyLabel, CaptionLabel

TEXT_EXT = {'.txt', '.log', '.md', '.markdown', '.xml', '.html', '.htm', '.ini', '.cfg', '.conf',
            '.json', '.yaml', '.yml', '.py', '.js', '.css', '.sql', '.bat', '.ps1', '.sh', '.srt',
            '.vtt', '.eml', '.m3u', '.plist', '.svg', '.csv', '.tsv', '.url'}
IMAGE_EXT = {'.png', '.jpg', '.jpeg', '.bmp', '.gif', '.webp', '.ico', '.tif', '.tiff'}
AUDIO_EXT = {'.wav', '.mp3', '.m4a', '.flac', '.ogg', '.wma', '.aac', '.opus'}
VIDEO_EXT = {'.mp4', '.mkv', '.avi', '.mov', '.webm', '.wmv', '.flv', '.mpg', '.mpeg', '.3gp'}
ARCHIVE_EXT = {'.zip'}
SQLITE_EXT = {'.db', '.sqlite', '.sqlite3', '.db3', '.sqlite-wal'}
PDF_EXT = {'.pdf'}

# 常见文件头魔数（用于"未知扩展名"时的类型识别）
MAGIC = [
    (b'\x89PNG', 'PNG 图片'),
    (b'\xff\xd8\xff', 'JPEG 图片'),
    (b'GIF8', 'GIF 图片'),
    (b'BM', 'BMP 图片'),
    (b'PK\x03\x04', 'ZIP 压缩包（或 Office/DOCX/XLSX）'),
    (b'%PDF', 'PDF 文档'),
    (b'\x1f\x8b', 'GZIP 压缩'),
    (b'Rar!\x1a\x07', 'RAR 压缩包'),
    (b'7z\xbc\xaf\x27\x1c', '7-Zip 压缩包'),
    (b'SQLite format 3\x00', 'SQLite 数据库'),
    (b'ID3', 'MP3 音频'),
    (b'OggS', 'Ogg 音频/容器'),
    (b'RIFF', 'RIFF 容器（WAV 音频 / AVI 视频）'),
    (b'\x1aE\xdf\xa3', 'Matroska/WebM 视频'),
    (b'\x00\x00\x01\x00', 'ICO 图标'),
    (b'\xd0\xcf\x11\xe0', '旧版 Office 文档（doc/xls/ppt）'),
    (b'{\\rtf', 'RTF 文档'),
]


def human_size(size):
    try:
        size = float(size)
    except (TypeError, ValueError):
        return '未知'
    for unit in ('B', 'KB', 'MB', 'GB'):
        if size < 1024 or unit == 'GB':
            return ('%d %s' % (size, unit)) if unit == 'B' else ('%.1f %s' % (size, unit))
        size /= 1024


def file_sha256(path, limit=512 * 1024 * 1024, progress=None):
    """只读计算 SHA-256；超过上限的文件不整体计算，返回提示。"""
    try:
        total=Path(path).stat().st_size
        if total > limit:
            return None
        digest = hashlib.sha256();done=0
        if progress:progress(0,total)
        with open(path, 'rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block);done+=len(block)
                if progress:progress(done,total)
        return digest.hexdigest()
    except OSError:
        return None


def identify_magic(path):
    try:
        with open(path, 'rb') as stream:
            head = stream.read(16)
    except OSError:
        return '无法读取', b''
    for magic, name in MAGIC:
        if head.startswith(magic):
            return name, head
    if len(head) >= 12 and head[4:8] == b'ftyp':
        return 'MP4 视频', head
    return None, head


def _utf16_without_bom(data):
    """识别无BOM的ASCII为主UTF-16配置文本，同时拒绝控制字节型二进制。"""
    if len(data)<8 or len(data)%2:return None
    for encoding,zeros in [('utf-16le',data[1::2]),('utf-16be',data[::2])]:
        if zeros.count(0)/len(zeros)<0.6:continue
        try:text=data.decode(encoding)
        except UnicodeDecodeError:continue
        if all(c.isprintable() or c in '\r\n\t' for c in text):return encoding
    return None

def kind_of(path):
    suffix = Path(path).suffix.lower()
    if suffix in ('.doc', '.docx'): return 'word'
    if suffix in TEXT_EXT:
        if suffix in ('.csv', '.tsv'):
            return 'csv'
        if suffix == '.json':
            return 'json'
        if suffix in ('.md', '.markdown'):
            return 'markdown'
        return 'text'
    if suffix in IMAGE_EXT: return 'image'
    if suffix in AUDIO_EXT: return 'audio'
    if suffix in VIDEO_EXT: return 'video'
    if suffix in ARCHIVE_EXT: return 'zip'
    if suffix in SQLITE_EXT: return 'sqlite'
    if suffix in PDF_EXT: return 'pdf'
    # 扩展名不认识时用魔数兜底
    name, head = identify_magic(path)
    if name and 'PNG' in name or name and 'JPEG' in name or name and 'GIF' in name or name and 'BMP' in name:
        return 'image'
    if name and 'SQLite' in name:
        return 'sqlite'
    if name and 'PDF' in name:
        return 'pdf'
    if name and 'MP4' in name or name and 'Matroska' in name:
        return 'video'
    if name and 'RIFF' in name:
        return 'audio'
    if name and 'MP3' in name or name and 'Ogg' in name:
        return 'audio'
    if name and 'ZIP' in name:
        return 'zip'
    if name and 'RIFF' in name:
        return 'binary'
    # 最后试试是否纯文本（前 4KB 无不可打印字符）
    try:
        with open(path, 'rb') as stream:
            sample = stream.read(4096)
        if sample.startswith((b'\xff\xfe',b'\xfe\xff',b'\xef\xbb\xbf',b'\x00\x00\xfe\xff')):
            return 'text'
        if _utf16_without_bom(sample):return 'text'
        if sample and all(b in (9, 10, 13) or 32 <= b < 127 or b >= 128 for b in sample):
            return 'text'
    except OSError:
        pass
    return 'binary'


def hex_dump(path, length=4096):
    try:
        with open(path, 'rb') as stream:
            data = stream.read(length)
    except OSError as error:
        return '读取失败：%s' % error
    lines = []
    for offset in range(0, len(data), 16):
        chunk = data[offset:offset + 16]
        hexpart = ' '.join('%02x' % b for b in chunk)
        ascii_part = ''.join(chr(b) if 32 <= b < 127 else '.' for b in chunk)
        lines.append('%08x  %-47s  %s' % (offset, hexpart, ascii_part))
    if not lines:
        lines = ['（空文件）']
    return '\n'.join(lines)


def _read_text(path, limit=1024 * 1024):
    """UTF-8 → GBK → Latin-1 三级回退读取文本。"""
    try:
        with open(path, 'rb') as stream:
            data = stream.read(limit)
            truncated = stream.read(1) != b''
    except OSError as error:
        return '读取失败：%s' % error, False
    bom_encoding = 'utf-32' if data.startswith((b'\xff\xfe\x00\x00',b'\x00\x00\xfe\xff')) else 'utf-16' if data.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig'
    for encoding in (_utf16_without_bom(data) or bom_encoding, 'utf-8', 'gb18030', 'latin-1'):
        try:
            return data.decode(encoding), truncated
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode('latin-1', errors='replace'), truncated


def _plain_browser():
    browser = QTextBrowser()
    browser.setReadOnly(True)
    browser.setLineWrapMode(QTextBrowser.LineWrapMode.NoWrap)
    font = browser.font()
    font.setFamily('Consolas')
    font.setPointSize(9)
    browser.setFont(font)
    return browser


class FilePreviewDialog(QDialog):
    """统一只读预览窗口：任何文件都能进来，能读的读内容，读不了的给十六进制。"""

    def __init__(self, path, note='', parent=None, digest_info=None):
        super().__init__(parent)
        self.path = str(path)
        info = Path(self.path)
        self.setWindowTitle('文件预览 · ' + info.name)
        self.resize(940, 660)
        layout = QVBoxLayout(self)

        # ---- 头部：元信息 + 完整性（规范要求：谁、多大、哈希是多少，看得见）----
        kind = kind_of(self.path)
        magic_name, _ = identify_magic(self.path)
        try:
            stat = info.stat()
            size, mtime = stat.st_size, datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M:%S')
        except OSError:
            size, mtime = 0, '不可用'
        digest = file_sha256(self.path) if digest_info is None else digest_info['value']
        head = BodyLabel(
            '文件：{name}\n'
            '路径：{path}\n'
            '类型：{kind}{magic} · 大小：{size} · 修改时间：{mtime}\n'
            'SHA-256：{sha}'.format(
                name=info.name, path=self.path,
                kind={'text': '文本', 'csv': '表格(CSV)', 'json': 'JSON 数据', 'markdown': 'Markdown 文档',
                      'image': '图片', 'audio': '音频（可播放）', 'video': '视频（可播放）', 'zip': 'ZIP 压缩包',
                      'sqlite': 'SQLite 数据库', 'pdf': 'PDF 文档', 'word': 'Word 文档', 'binary': '二进制文件'}.get(kind, '未识别'),
                magic=('（文件头：' + magic_name + '）') if magic_name and kind in ('binary', 'text') else '',
                size=human_size(size), mtime=mtime,
                sha=digest or ('（超过 512MB，未整体计算，请执行完整哈希复核）' if size>512*1024*1024 else '（读取失败，未获得摘要；请检查路径与权限）')))
        head.setWordWrap(True)
        head.setStyleSheet('color:#162b40;padding:10px;background:#eaf1f8;border-radius:8px;')
        layout.addWidget(head)
        if note:
            tip = CaptionLabel(note)
            tip.setWordWrap(True)
            layout.addWidget(tip)
        guard = CaptionLabel('只读预览：本窗口不修改、不删除任何文件；原始证据不受影响。')
        guard.setWordWrap(True)
        layout.addWidget(guard)

        # ---- 主体：内容视图 + 十六进制视图（取证工具的标配双视图）----
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self._build_content(kind, info)
        hex_browser = _plain_browser()
        hex_browser.setPlainText(hex_dump(self.path))
        self.tabs.addTab(hex_browser, '十六进制（前 4KB）')

        # ---- 底部按钮 ----
        row = QHBoxLayout()
        open_external = PushButton('用系统程序打开')
        open_external.setStyleSheet('color:#162b40;')
        open_external.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.path)))
        copy_path = PushButton('复制完整路径')
        copy_path.setStyleSheet('color:#162b40;')
        copy_path.clicked.connect(lambda: QApplication.clipboard().setText(self.path))
        close = PrimaryPushButton('关闭')
        close.clicked.connect(self.reject)
        row.addWidget(open_external)
        row.addWidget(copy_path)
        row.addStretch()
        row.addWidget(close)
        layout.addLayout(row)

    # ---------------------------------------------------------------- 内容视图
    def _build_content(self, kind, info):
        if kind == 'word':
            self._build_word()
        elif kind == 'image':
            self._build_image()
        elif kind in ('audio', 'video'):
            self._build_media(kind)
        elif kind == 'csv':
            self._build_csv()
        elif kind == 'json':
            self._build_json()
        elif kind == 'zip':
            self._build_zip()
        elif kind == 'sqlite':
            self._build_sqlite()
        elif kind == 'pdf':
            self._build_pdf()
        elif kind == 'markdown':
            self._build_markdown()
        elif kind == 'text':
            self._build_text()
        else:
            self.tabs.addTab(self._text_tab('这是二进制数据，不按文本编码解读。\n系统配置等文件没有可直接阅读的正文；原始字节见十六进制页。\n\n'+hex_dump(self.path)), '二进制数据说明')

    def _build_word(self):
        from word_preview import extract_word
        browser = QTextBrowser()
        browser.setFont(QApplication.font())
        browser.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth)
        try:
            text = extract_word(self.path)
            browser.setPlainText('只读正文提取：保留段落和表格文字；分页、图片和原版排版请用系统程序查看。\n\n'+(text or '（文档正文为空）'))
        except Exception as error:
            browser.setPlainText('Word 正文解析失败：%s\n请用系统程序进一步检查，不将二进制数据当作正文显示。' % error)
        self.tabs.addTab(browser, 'Word 正文（只读）')

    def _build_text(self):
        text, truncated = _read_text(self.path)
        if truncated:
            text += '\n\n……（文件较大，仅显示前 1MB）'
        browser = _plain_browser()
        browser.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth)
        browser.setPlainText(text)
        self.tabs.addTab(browser, '内容')

    def _build_markdown(self):
        text, truncated = _read_text(self.path)
        browser = QTextBrowser()
        browser.setMarkdown(text)
        self.tabs.addTab(browser, '内容')

    def _build_json(self):
        text, _ = _read_text(self.path)
        try:
            pretty = json.dumps(json.loads(text), ensure_ascii=False, indent=2)
            browser = _plain_browser()
            browser.setPlainText(pretty)
            label = '内容（已格式化）'
        except (ValueError, TypeError):
            browser = _plain_browser()
            browser.setPlainText(text)
            label = '内容（JSON 解析失败，显示原文）'
        self.tabs.addTab(browser, label)

    def _build_csv(self):
        delimiter = '\t' if Path(self.path).suffix.lower() == '.tsv' else ','
        rows = []
        try:
            with open(self.path, 'r', encoding='utf-8-sig', errors='replace', newline='') as stream:
                for i, row in enumerate(csv.reader(stream, delimiter=delimiter)):
                    rows.append(row)
                    if i >= 499:
                        break
        except OSError as error:
            self.tabs.addTab(self._text_tab('读取失败：%s' % error), '内容')
            return
        widget = QTableWidget()
        widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        widget.setAlternatingRowColors(True)
        if rows:
            columns = max(len(r) for r in rows)
            widget.setRowCount(len(rows))
            widget.setColumnCount(columns)
            for i, row in enumerate(rows):
                for j, value in enumerate(row):
                    item = QTableWidgetItem(value)
                    item.setToolTip(value)
                    widget.setItem(i, j, item)
        widget.verticalHeader().hide()
        widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.tabs.addTab(widget, '内容（前 500 行）')

    def _build_image(self):
        pixmap = QPixmap(self.path)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        if pixmap.isNull():
            layout.addWidget(BodyLabel('图片无法解码（可能是损坏或不受支持的格式），请看“十六进制”视图。'))
        else:
            view = QLabel()
            view.setAlignment(Qt.AlignmentFlag.AlignCenter)
            scaled = pixmap.scaled(880, 520, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
            view.setPixmap(scaled)
            layout.addWidget(view, 1)
            layout.addWidget(CaptionLabel('原始尺寸：%d × %d 像素' % (pixmap.width(), pixmap.height())))
        self.tabs.addTab(page, '内容')

    def _build_media(self, kind):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        self.player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.player.setAudioOutput(self.audio_output)
        self.player.setSource(QUrl.fromLocalFile(self.path))
        if kind == 'video':
            video = QVideoWidget()
            self.player.setVideoOutput(video)
            layout.addWidget(video, 1)
        else:
            placeholder = BodyLabel('音频：' + Path(self.path).name + '（使用下方按钮播放）')
            placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(placeholder)
            layout.addStretch()
        row = QHBoxLayout()
        self._position = CaptionLabel('00:00 / 00:00')
        for caption, slot in (('播放', self.player.play), ('暂停', self.player.pause), ('停止', self.player.stop)):
            button = PushButton(caption)
            button.setStyleSheet('color:#162b40;')
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch()
        row.addWidget(self._position)
        layout.addLayout(row)
        self.player.positionChanged.connect(self._tick)
        self.player.durationChanged.connect(lambda: self._tick(0))
        self.tabs.addTab(page, '内容')

    def _tick(self, position):
        def mmss(value):
            return '%02d:%02d' % (value // 60000, (value // 1000) % 60)
        self._position.setText('%s / %s' % (mmss(self.player.position()), mmss(self.player.duration())))

    def _build_zip(self):
        rows = []
        try:
            with zipfile.ZipFile(self.path) as archive:
                for info in archive.infolist()[:2000]:
                    rows.append((info.filename, human_size(info.file_size), str(info.date_time)))
                count = len(archive.infolist())
        except (OSError, zipfile.BadZipFile) as error:
            self.tabs.addTab(self._text_tab('打开压缩包失败：%s' % error), '内容')
            return
        widget = QTableWidget()
        widget.setColumnCount(3)
        widget.setHorizontalHeaderLabels(['包内路径', '原始大小', '修改时间'])
        widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        widget.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                item = QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                widget.setItem(i, j, item)
        widget.verticalHeader().hide()
        widget.horizontalHeader().setStretchLastSection(True)
        self.tabs.addTab(widget, '内容（%d 项，最多显示 2000）' % count)

    def _build_sqlite(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        try:
            # 只读 URI 打开：数据库文件不会被预览改动
            connection = sqlite3.connect('file:%s?mode=ro' % self.path.replace('?', '%3f'), uri=True)
        except sqlite3.Error as error:
            self.tabs.addTab(self._text_tab('数据库打开失败：%s\n（可能是加密库或非 SQLite 文件，请看十六进制视图）' % error), '内容')
            return
        self._sqlite = connection
        tables = [r[0] for r in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        if not tables:
            layout.addWidget(BodyLabel('（空数据库，没有表）'))
            self.tabs.addTab(page, '内容')
            return
        layout.addWidget(BodyLabel('共 %d 张表。选择一张表查看内容（只读，最多 200 行）：' % len(tables)))
        combo = QComboBox()
        combo.addItems(tables)
        layout.addWidget(combo)
        holder = QVBoxLayout()
        layout.addLayout(holder, 1)
        table = QTableWidget()
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.verticalHeader().hide()
        holder.addWidget(table)
        summary = CaptionLabel('')
        holder.addWidget(summary)

        def show_table():
            name = combo.currentText()
            try:
                cursor = connection.execute('SELECT * FROM "%s" LIMIT 200' % name.replace('"', '""'))
                columns = [d[0] for d in cursor.description]
                total = connection.execute('SELECT COUNT(*) FROM "%s"' % name.replace('"', '""')).fetchone()[0]
                table.setColumnCount(len(columns))
                table.setHorizontalHeaderLabels(columns)
                table.setRowCount(0)
                for i, row in enumerate(cursor):
                    table.insertRow(i)
                    for j, value in enumerate(row):
                        item = QTableWidgetItem('NULL' if value is None else str(value))
                        item.setToolTip(item.text())
                        table.setItem(i, j, item)
                summary.setText('表「%s」共 %d 行，显示前 200 行、%d 列。' % (name, total, len(columns)))
            except sqlite3.Error as error:
                summary.setText('读取表失败：%s' % error)
        combo.currentIndexChanged.connect(lambda _: show_table())
        show_table()
        self.tabs.addTab(page, '内容')

    def _build_pdf(self):
        text = ''
        engine = ''
        try:
            try:
                from pypdf import PdfReader
                engine = 'pypdf'
            except ImportError:
                from PyPDF2 import PdfReader
                engine = 'PyPDF2'
            reader = PdfReader(self.path)
            pages = min(len(reader.pages), 10)
            for i in range(pages):
                text += '（第 %d 页）\n%s\n\n' % (i + 1, reader.pages[i].extract_text() or '（本页无文字层）')
            text = '共 %d 页，提取前 %d 页文字：\n\n%s' % (len(reader.pages), pages, text)
        except Exception:
            browser = _plain_browser()
            browser.setPlainText(
                '无法提取 PDF 文字（未安装 pypdf，或该 PDF 是扫描件/加密文件）。\n'
                '可用「十六进制」视图查看文件头，或点下方「用系统程序打开」调用本机阅读器。')
            self.tabs.addTab(browser, '内容')
            return
        browser = _plain_browser()
        browser.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth)
        browser.setPlainText(text)
        self.tabs.addTab(browser, '内容（文字提取）')

    def _text_tab(self, message):
        browser = _plain_browser()
        browser.setPlainText(message)
        return browser

    def closeEvent(self, event):
        player = getattr(self, 'player', None)
        if player is not None:
            try:
                player.stop()
            except Exception:
                pass
        connection = getattr(self, '_sqlite', None)
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass
        super().closeEvent(event)


def collect_result_files(result, limit=6):
    """从插件返回结果里找出"产物文件"路径（报告、记录、副本等），供界面生成查看按钮。

    只认 dict 里值确实是本机存在文件的字符串，不猜、不拼路径。
    """
    found = []
    seen = set()

    def walk(node):
        if len(found) >= limit:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(value, str) and key.lower() in (
                        'path', 'record_file', 'redacted_path', 'copy', 'index_path', 'out', 'output',
                        'payload_path', 'report_path', 'file') and value not in seen:
                    candidate = Path(value)
                    if candidate.is_file():
                        seen.add(value)
                        found.append((key, value))
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(result if isinstance(result, dict) else {})
    return found
