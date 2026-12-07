"""各耗时阶段的真实进度，未知总量使用等待状态，不伪造总体百分比。"""
def report(stage,completed=None,total=None,unit='',detail=''):
    from legacy_core import TASK_CONTEXT
    callback=getattr(TASK_CONTEXT,'progress',None)
    if callback:
        percent=round(min(100,max(0,completed/total*100)),1) if total and completed is not None else None
        callback(dict(stage=stage,completed=completed,total=total,unit=unit,percent=percent,detail=detail))
