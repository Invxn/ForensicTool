"""最小受信插件示例；模块导入不执行任何取证或网络操作。"""
def execute(context,action,args):
    if action!='inspect_case':raise ValueError('不支持的动作')
    service=context.service
    # 不接收 args 中的任意案件路径或操作身份；使用宿主已经授权的当前案件。
    with service.lock:
        case=service.case(context.case_id,context.actor)
        evidence=case.meta.get('evidence') or {}
        page=service.files(context.case_id,context.actor,page=1)
        return {'case_id':context.case_id,'number':case.meta['number'],
            'label':context.settings.get('label','课堂演示'),
            'registered_sha256':evidence.get('sha256'),
            'first_page_items':len(page['items']),
            'limitation':'读取登记信息和索引，本次未重算镜像摘要，不能作为完整性复核结论。'}
