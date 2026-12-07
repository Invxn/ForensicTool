"""离线构建全界面帮助覆盖快照；不初始化取证服务、不运行插件、不调用模型。"""
import os,sys,json,tempfile,ast
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE),str(BASE/'backend')]
from PySide6.QtWidgets import QApplication,QWidget
from desktop import ForensicWindow,PluginArgsDialog,configure_application
from ai_workbench import WorkbenchStore
from ui_help import coverage,annotate_owner,catalog,interactive,describe

FILES=['plugin_records_ui.py','browser_records_ui.py','workflow_ui.py','ai_flow_ui.py','compact_helper_ui.py','desktop.py','ai_workspace_ui.py','software_assistant_ui.py','whale_companion.py','file_preview.py','word_preview.py','ui_design.py','startup_splash.py']
def source_inventory():
    rows=[]
    for name in FILES:
        for n in ast.walk(ast.parse((BASE/name).read_text(encoding='utf8'))):
            if not isinstance(n,ast.Call):continue
            fn=getattr(n.func,'attr',getattr(n.func,'id',''))
            if fn in ('button','PushButton','PrimaryPushButton','QPushButton','CheckBox','addAction','addRow','dialog_button_row') and n.args and isinstance(n.args[0],ast.Constant) and isinstance(n.args[0].value,str) and n.args[0].value:
                label=n.args[0].value;rows.append(dict(label=label,file=name,line=n.lineno,registered=label in catalog()['buttons']))
    return rows

def construct():
    with patch.object(ForensicWindow,'initialize',lambda self:None):w=ForensicWindow()
    w.actor='offline-help-audit';w.token='test-only';w.job=lambda *a,**k:None
    rows=[]
    for p in (BASE/'plugins').glob('*/manifest.json'):
        m=json.loads(p.read_text(encoding='utf8'));m.update(enabled=True,settings_schema=m.get('settings',[]),settings={f['id']:f.get('default','') for f in m.get('settings',[])})
        rows.append(m)
    w.fill_plugins(rows)
    with tempfile.TemporaryDirectory() as temp:w.ai_settings.render(WorkbenchStore(Path(temp)).get(w.actor))
    for r in rows:w.open_plugin(r['id'])
    annotate_owner(w);annotate_owner(w.ai_settings);annotate_owner(w.software_assistant);annotate_owner(w.software_assistant.pet.bubble)
    return w,rows

def main():
    app=QApplication.instance() or QApplication([]);configure_application(app);w,plugins=construct();w.show();app.processEvents()
    records=coverage(w)+coverage(w.software_assistant.pet.bubble)
    inv=source_inventory();missing=[r for r in inv if not r['registered']]
    result=dict(version='2.12.0',network_used=False,source_controls=len(inv),unregistered_source_controls=missing,catalog_entries=len(catalog()['buttons']),named_fields=len(catalog()['fields']),runtime_controls=len(records),specific_controls=sum(r['specific'] for r in records),type_help_controls=sum(not r['specific'] for r in records),records=records,plugins=[r['id'] for r in plugins],source_inventory=inv)
    (BASE/'docs/ui-help-coverage.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('records','source_inventory')},ensure_ascii=False))
    w.software_assistant.shutdown();w.hide()
    if missing:raise SystemExit('存在未登记的源码入口')
if __name__=='__main__':main()
