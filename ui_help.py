"""全界面离线语义帮助。只读取控件元数据，不读取输入值/文档内容。"""
import json,re
from shiboken6 import isValid
from functools import lru_cache
from pathlib import Path
from PySide6.QtCore import Qt,QPoint
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QWidget,QAbstractButton,QLineEdit,QTextEdit,QPlainTextEdit,QComboBox,QAbstractSpinBox,QAbstractSlider,QAbstractItemView,QHeaderView,QTabBar,QMenu,QSplitterHandle,QFormLayout,QLabel,QDialogButtonBox)

from qfluentwidgets import ComboBox as FluentComboBox,SwitchButton

COMBOS=(QComboBox,FluentComboBox)

CATALOG=Path(__file__).resolve().parent/'docs/software_knowledge/ui_controls.json'
@lru_cache(maxsize=1)
def catalog():return json.loads(CATALOG.read_text(encoding='utf8'))

def bind(widget,title,description,ident=''):
    widget.setProperty('assistantHelpTitle',title);widget.setProperty('assistantHelp',description)
    if ident:widget.setProperty('assistantHelpId',ident)

def text_property(w,key):
    value=getattr(w,key,None)
    if callable(value):
        try:value=value()
        except TypeError:return ''
    return value.strip() if isinstance(value,str) else ''

def interactive(w):
    if w is None or not isValid(w):return False
    return isinstance(w,(SwitchButton,QAbstractButton,QLineEdit,QTextEdit,QPlainTextEdit,QComboBox,QAbstractSpinBox,QAbstractSlider,QAbstractItemView,QHeaderView,QTabBar,QMenu,QSplitterHandle)) or w.metaObject().className() in ('ActionTile','TitleBar','FluentTitleBar','FluentWidgetTitleBar') or isinstance(w,QLabel) and bool(w.textInteractionFlags() & (Qt.TextInteractionFlag.LinksAccessibleByMouse|Qt.TextInteractionFlag.TextSelectableByMouse)) or 'Navigation' in w.metaObject().className() or w.focusPolicy()!=Qt.FocusPolicy.NoFocus

def target(w):
    """编辑器viewport、图标、箭头等内部部件归属实际业务控件。"""
    if w is None or not isValid(w):return None
    if w.parentWidget() and isinstance(w.parentWidget(),(*COMBOS,QAbstractSpinBox,SwitchButton)):return w.parentWidget()
    while w is not None and isValid(w):
        if interactive(w):return w
        w=w.parentWidget()
    return None

def form_label(w):
    parent=w.parentWidget()
    for _ in range(5):
        if parent is None:break
        layout=parent.layout()
        layouts=[layout] if layout else []
        while layouts:
            layout=layouts.pop()
            if isinstance(layout,QFormLayout):
                label=layout.labelForField(w)
                if isinstance(label,QLabel):return label.text().strip()
            for i in range(layout.count()):
                child=layout.itemAt(i).layout()
                if child:layouts.append(child)
        parent=parent.parentWidget()
    return ''

def annotate_owner(owner):
    """命名字段按固定属性登记；绝不序列化控件.text()中的用户输入。"""
    for key,spec in catalog()['fields'].items():
        widget=getattr(owner,key,None)
        if isinstance(widget,QWidget) and isValid(widget) and not widget.property('assistantHelp'):
            bind(widget,spec['title'],spec['description'],'field:'+key)

TYPE_HELP={
 'input':('文字输入','在这里填写所属字段的内容；修改后按所在页面的查询、执行或保存按钮应用。'),
 'secret':('密钥输入','填写此服务的访问密钥，输入使用密码显示；留空或清除的行为以保存配置说明为准。自动帮助不读取或展示输入内容。'),
 'text':('多行输入','输入较长的问题、备注、模板或结构化内容；按当前页面要求保存或提交，不会因输入文字就自动运行工具。'),
 'readonly':('结果阅读区','阅读、选择或复制只读结果，可滚动查看；此区域不直接修改原文件或触发后台任务。'),
 'combo':('选项选择','展开并选择该字段的候选项；选择含义以字段名称和窗口任务为准，必要时保存配置后生效。'),
 'spin':('数值调整','输入数值或使用上下箭头，取值受该字段范围限制；单位以字段标签为准。'),
 'slider':('滑动调整','拖动滑块或使用方向键调整该项数值；不会启动新的取证分析任务。'),
 'scroll':('内容滚动','拖动滚动条或使用滚轮查看被遮挡内容，不改写数据。'),
 'items':('结果列表','单击选择项目；勾选框用于选择本次处理对象。表格可滚动，双击行为以具体列表说明为准。'),
 'header':('表头与列宽','查看列含义，拖动列边界调整宽度；排序只有列表支持并启用时才可用。'),
 'tab':('标签页','切换当前窗口的内容分区，切换本身不运行取证任务。'),
 'split':('分隔条','拖动调整两侧面板宽度或高度，不改变案件数据。'),
 'check':('选项开关','勾选或取消此项；配置类选项通常需要点击保存，是否执行任务以所属页面说明为准。'),
 'button':('操作按钮','激活当前窗口对应操作；执行前核对窗口标题、参数和选中对象。'),
 'focus':('交互控件','可使用鼠标或键盘操作当前界面部件；用途以所属页面及控件说明为准。')}

def kind(w):
    if isinstance(w,QLabel):return 'readonly'
    if isinstance(w,QLineEdit):return 'secret' if w.echoMode()!=QLineEdit.EchoMode.Normal else 'input'
    if isinstance(w,(QTextEdit,QPlainTextEdit)):return 'readonly' if w.isReadOnly() else 'text'
    if isinstance(w,COMBOS):return 'combo'
    if isinstance(w,QAbstractSpinBox):return 'spin'
    if isinstance(w,QAbstractSlider):return 'scroll' if 'ScrollBar' in w.metaObject().className() else 'slider'
    if isinstance(w,QHeaderView):return 'header'
    if isinstance(w,QAbstractItemView):return 'items'
    if isinstance(w,QTabBar):return 'tab'
    if isinstance(w,QSplitterHandle):return 'split'
    if isinstance(w,QAbstractButton):return 'check' if w.isCheckable() else 'button'
    return 'focus'

def _describe(widget,pos=None):
    w=target(widget)
    if w is None:return None
    explicit=w.property('assistantHelp');name=w.property('assistantHelpTitle') or w.accessibleName()
    label=form_label(w)
    if not name:name=label
    # 只允许按钮/导航的text作为名称，绝不读取LineEdit或文档正文作为帮助标题。
    if not name and (isinstance(w,QAbstractButton) and not isinstance(w,COMBOS) or 'Navigation' in w.metaObject().className()):name=text_property(w,'text')
    if not name and isinstance(w,QLineEdit):name=w.placeholderText()
    if not name:name=w.objectName()
    cat=catalog()['buttons'];key=kind(w);default_title,default_desc=TYPE_HELP[key]
    desc=str(explicit or cat.get(name,'') or cat.get(label,''));specific=bool(desc)
    if isinstance(w,QTabBar) and pos is not None:
        i=w.tabAt(w.mapFromGlobal(pos))
        if i>=0:name=w.tabText(i);desc=cat.get(name,'') or '切换到“'+name+'”分区查看对应资料；切换本身不执行分析任务。';specific=True
    if isinstance(w,QMenu) and pos is not None:
        action=w.actionAt(w.mapFromGlobal(pos))
        if action:
            name=action.text().replace('&','');desc=action.property('assistantHelp') or cat.get(name,'') or action.statusTip() or ('菜单操作：'+name+'。点击后按所属窗口提示继续；有子菜单时可先展开选择。');specific=True
    if not desc and isinstance(w,QAbstractButton) and w.parentWidget() and isinstance(w.parentWidget(),QDialogButtonBox):
        name=name or '对话框操作';role=w.parentWidget().buttonRole(w)
        desc='接受当前窗口的输入并继续。' if role in (QDialogButtonBox.ButtonRole.AcceptRole,QDialogButtonBox.ButtonRole.YesRole) else '关闭或拒绝当前对话框；已经完成的后台操作不通过此按钮回滚。';specific=True
    cls=w.metaObject().className()
    chrome={'MinimizeButton':('最小化窗口','将当前窗口收至任务栏，后台任务和精灵按各自状态继续。'),'MaximizeButton':('最大化或还原','在最大化与原始大小之间切换当前窗口。'),'CloseButton':('关闭窗口','关闭当前窗口；主程序运行任务时会提示先结束或取消。'),'ArrowButton':('滚动箭头','沿箭头方向逐步滚动对应内容。')}
    if not desc and cls in chrome:name,desc=chrome[cls];specific=True
    if not desc and cls in ('TitleBar','FluentTitleBar','FluentWidgetTitleBar'):name='窗口标题栏';desc='按住标题栏拖动窗口位置，双击可在最大化与还原之间切换；右上角按钮负责最小化和关闭。';specific=True
    if not desc and w.objectName()=='qt_tableview_cornerbutton':name='表格选择区';desc='操作表格左上角选择区域，可选范围受当前表格的选择模式限制。';specific=True
    if not desc and w.objectName()=='lineEditButton':
        parent=w.parentWidget();name='输入辅助按钮'
        if getattr(parent,'clearButton',None) is w:name='清空输入';desc='清空当前输入框，不删除已保存案件文件；修改后的配置仍需保存。'
        elif getattr(parent,'viewButton',None) is w:name='显示或隐藏密钥';desc='切换当前密码框的可见显示，注意周围人员和录屏；不会向模型发送密钥。'
        else:desc='使用本输入框附带的辅助动作，例如清空或切换显示；不会自动提交后台取证任务。'
        specific=True
    if isinstance(w,QAbstractItemView) and 'Menu' in cls and pos is not None:
        index=w.indexAt(w.viewport().mapFromGlobal(pos))
        action=index.data(Qt.ItemDataRole.UserRole) if index.isValid() else None
        if isinstance(action,QAction):
            name=action.text().replace('&','');desc=cat.get(name,'') or action.property('assistantHelp') or '选择“'+name+'”菜单项；下拉选项会返回所属字段，任务操作按窗口提示继续。';specific=True
    if key=='readonly' and pos is not None and callable(getattr(w,'anchorAt',None)):
        if w.anchorAt(w.viewport().mapFromGlobal(pos)):name='来源或说明链接';desc='单击此链接打开对应来源或说明。是否允许外部链接由当前阅读区限制，不会因为悬停而访问网络。';specific=True
    if not desc:desc=default_desc
    if not name or name.startswith('qt_'):name=default_title
    if key in ('input','secret','text','combo','spin','slider') and default_desc not in desc:desc+='\n操作：'+default_desc
    if not w.isEnabled():desc+='\n当前不可用：请先核对是否已选择案件、文件或插件，以及是否有任务正在运行。'
    context=''
    current=w
    while current:
        if current.windowTitle():context=current.windowTitle();break
        current=current.parentWidget()
    return dict(name=str(name).replace('&',''),description=desc,specific=specific,kind=key,context=context,source='ui_controls.json / 控件语义登记',widget=w)

def coverage(root):
    result=[];seen=set()
    for w in root.findChildren(QWidget):
        if not interactive(w):continue
        info=describe(w)
        if info and id(info['widget']) not in seen:
            seen.add(id(info['widget']));result.append({k:v for k,v in info.items() if k!='widget'})
    return result


def describe(widget,pos=None):
    # Qt弹窗和插件设置会销毁旧控件；悬停帮助只处理仍存活的C++对象。
    if widget is None or not isValid(widget):return None
    try:return _describe(widget,pos)
    except RuntimeError:return None


def short_hint(info):
    """悬停只解释功能；完整步骤留给软件助手问答。"""
    name=str(info.get('name','')).split('\n')[0].strip()
    text=str(info.get('short_hint') or catalog().get('short_hints',{}).get(name,'')).strip()
    if not text:
        description=str(info.get('description',''))
        text=re.split(r'[。！？；;\n]',description)[0].strip()
        if len(text)>28:
            if 1<len(name)<=18 and name not in ('操作按钮','交互控件'):text=re.sub(r'（.*?）|\(.*?\)','',name)
            else:text={'input':'输入这项查询或配置内容','secret':'填写模型服务的密钥','text':'填写问题或任务内容','combo':'选择这项功能使用的选项','spin':'调整这项参数的数值','slider':'调整这项设置的大小','items':'选择要查看或处理的项目','header':'查看字段含义或调整列宽','tab':'切换到对应的内容页面','split':'拖动调整两边区域的大小','scroll':'滚动查看未显示的内容','check':'开启或关闭这项设置','readonly':'查看和复制这里的结果'}.get(info.get('kind'),'运行当前选中的功能')
    text=re.split(r'[。！？；;\n]',text)[0].strip().rstrip('，,:：')
    return (text or '查看这个功能的说明')+'。'
