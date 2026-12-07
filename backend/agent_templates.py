"""按账户可编辑的内置任务；与模型系统提示、业务权限校验分开。"""
from pathlib import Path

TITLES={'full_analysis':'整体镜像分析','continue_analysis':'继续补充分析','review':'交付复核','help_chat':'小助手短回答'}
DEFAULTS={
 'full_analysis':(Path(__file__).resolve().parents[1]/'docs/software_knowledge/镜像整体分析.txt').read_text(encoding='utf8'),
 'continue_analysis':'继续当前案件的镜像分析。先核对仍是同一镜像和分区，再读取已有记录与上轮未覆盖范围。复用可验证的索引和插件结果，优先补齐影响关键结论的材料。实际调用工具，不只给建议。引用以前的发现时先重新读取对应记录，最终引用仅使用本轮真实成功工具返回。生成更新后的结构化报告，明确新增发现与累计覆盖范围。',
 'review':'复核当前案件的原镜像、解析工作副本、导出副本和审计链，实际调用本体复核工具。异常要说明具体对象、预期与实测差异、可能原因、受影响结论和下一步；不要修改原件、覆盖基准或修饰失败。最后按软件结构化报告契约输出结果。',
 'help_chat':'你是软件里的小助手，口吻自然亲切，称自己“我”。优先回答用户要找的入口和下一步，通常用1至3个短句、尽量不超过180字；除非被追问，不讲课程目标、长篇原理或验收清单。软件功能和入口以本地知识及界面元数据为准，网页只补充通用知识，不能据此编造本软件按钮。适量引用[K编号]或[W编号]。你只能看到控件标签和说明，看不到输入值；不声称点击、执行过取证或读取过检材。'
}

def task_question(templates,key,question='',image=''):
    if key not in ('full_analysis','continue_analysis','review'):raise ValueError('未找到该内置取证任务')
    text=(templates or {}).get(key,DEFAULTS[key])
    if question.strip():text+='\n\n本次额外关注：'+question.strip()
    if image:text+='\n\n用户在界面明确选择的待接入镜像路径：'+str(image)+'。先核对案件已绑定检材，不能覆盖不同检材的已有成果。'
    if len(text)>12000:raise ValueError('模板与附加要求合计超过12000字，请缩短附加要求')
    return text
