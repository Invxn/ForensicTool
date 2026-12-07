"""浏览器记录明细：分页、风险筛选、URL全文和复制；只展示，不自动访问网址。"""
import time
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QTableWidget,QTableWidgetItem,QAbstractItemView,QHeaderView,QApplication,QTextBrowser
from qfluentwidgets import LineEdit,ComboBox,PushButton,BodyLabel,CaptionLabel
from ui_help import bind

class BrowserRecordsDialog(QDialog):
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.cid=owner.cid;self.rows=[];self.offset=0;self.next_offset=None
        self.setWindowTitle('浏览器网址明细');area=owner.screen().availableGeometry();self.resize(min(1120,area.width()-32),min(740,area.height()-32))
        layout=QVBoxLayout(self);intro=BodyLabel('查看具体网址、访问时间和下载位置；选中记录可查看完整内容。');intro.setWordWrap(True);layout.addWidget(intro)
        row=QHBoxLayout();self.risk=ComboBox()
        for label,value in [('全部风险',''),('高风险','high'),('中风险','medium'),('低风险','low')]:self.risk.addItem(label,userData=value)
        row.addWidget(self.risk);self.query=LineEdit();self.query.setPlaceholderText('搜索网址、域名、标题或下载位置');self.query.setMaxLength(200);row.addWidget(self.query,1);self.search=PushButton('查询');self.search.clicked.connect(self.first);row.addWidget(self.search)
        self.copy=PushButton('复制网址');self.copy.clicked.connect(self.copy_url);row.addWidget(self.copy);layout.addLayout(row)
        self.state=CaptionLabel('正在读取已保存的浏览器记录…');self.state.setWordWrap(True);layout.addWidget(self.state)
        self.table=QTableWidget(0,7);self.table.setHorizontalHeaderLabels(['记录时间','类型','风险','域名','网址','下载位置','来源文件']);self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);self.table.setWordWrap(False)
        self.table.setColumnWidth(0,180);self.table.setColumnWidth(1,65);self.table.setColumnWidth(2,65);self.table.setColumnWidth(3,175);self.table.setColumnWidth(4,340);self.table.horizontalHeader().setStretchLastSection(True);self.table.itemSelectionChanged.connect(self.selected);layout.addWidget(self.table,1)
        self.detail=QTextBrowser();self.detail.setMinimumHeight(170);self.detail.setMaximumHeight(240);self.detail.setStyleSheet('background:white;color:#29475e;padding:9px;border:1px solid #d2e1ec;border-radius:6px;');layout.addWidget(self.detail)
        row=QHBoxLayout();self.previous=PushButton('上一页');self.previous.clicked.connect(lambda:self.fetch(max(0,self.offset-100)));row.addWidget(self.previous);self.next=PushButton('下一页');self.next.clicked.connect(lambda:self.fetch(self.next_offset or 0));row.addWidget(self.next);row.addStretch();close=PushButton('关闭');close.clicked.connect(self.accept);row.addWidget(close);layout.addLayout(row)
        bind(self.table,'网址明细表','逐条查看浏览器访问和下载记录，选择一行后在下方查看完整网址和定位信息。','browser-details-table')
        bind(self.detail,'网址记录详情','查看完整网址、下载位置、时间、风险原因及来源文件，可选中文字复制。','browser-details-text')
        self.risk.currentIndexChanged.connect(self.first);self.query.returnPressed.connect(self.first);QTimer.singleShot(0,self.first)
    def first(self,*unused):self.fetch(0)
    def fetch(self,offset):
        if self.owner.busy:return
        args=dict(offset=offset,limit=100,risk=self.risk.currentData(),query=self.query.text().strip());self.state.setText('正在读取网址明细…')
        for widget in (self.risk,self.query,self.search,self.previous,self.next):widget.setEnabled(False)
        def run():
            try:
                ident=self.owner.api('cases/'+self.cid+'/plugins/browser_traces/history',args)['task_id'];self.owner.active_task=ident
                while True:
                    state=self.owner.api('tasks/'+ident)
                    if state['status']=='completed':return state['result']
                    if state['status']!='running':return dict(error=state.get('error','读取失败'))
                    time.sleep(.2)
            except Exception as exc:return dict(error=str(exc))
        self.owner.job('读取浏览器网址明细',run,self.render)
    def render(self,result):
        if not self.isVisible():return
        for widget in (self.risk,self.query,self.search):widget.setEnabled(True)
        if result.get('error'):self.state.setText(result['error']);self.previous.setEnabled(False);self.next.setEnabled(False);return
        self.offset=result.get('offset',0);self.next_offset=result.get('next_offset');self.rows=result.get('items',[])
        self.state.setText('全部 '+str(result.get('count',len(self.rows)))+' 条 · 当前筛选 '+str(result.get('filtered_count',len(self.rows)))+' 条 · 本页 '+str(len(self.rows))+' 条')
        self.table.setRowCount(len(self.rows))
        risks=dict(high='高',medium='中',low='低');kinds=dict(history='访问',download='下载',note='说明')
        for i,row in enumerate(self.rows):
            values=[row.get('time',''),kinds.get(row.get('kind'),'其他'),risks.get(row.get('risk'),'未标注'),row.get('host',''),row.get('url',''),row.get('target_path',''),row.get('source','')]
            for j,value in enumerate(values):item=QTableWidgetItem(str(value));item.setToolTip(str(value));self.table.setItem(i,j,item)
        self.previous.setEnabled(self.offset>0);self.next.setEnabled(self.next_offset is not None)
        if self.rows:self.table.selectRow(0);self.selected()
        else:self.detail.setPlainText('没有符合筛选条件的已保存记录。可修改筛选，或先运行浏览器分析流程。')
    def selected(self):
        index=self.table.currentRow()
        if not 0<=index<len(self.rows):return
        row=self.rows[index];risks=dict(high='高风险',medium='中风险',low='低风险')
        self.detail.setPlainText('网址：'+str(row.get('url') or '未记录')+'\n域名：'+str(row.get('host',''))+'\n下载位置：'+str(row.get('target_path') or '—')+'\n记录时间：'+str(row.get('time',''))+'\n风险提示：'+risks.get(row.get('risk'),'未标注')+'\n提示原因：'+'；'.join(row.get('reasons',[]))+'\n来源文件：'+str(row.get('source',''))+'\n定位：'+str(row.get('locator','')))
    def copy_url(self):
        index=self.table.currentRow()
        if 0<=index<len(self.rows):QApplication.clipboard().setText(str(self.rows[index].get('url','')));self.state.setText('已复制选中记录的网址。')
