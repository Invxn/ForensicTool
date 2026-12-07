"""YunYueSama蓝色大肥鱼的透明动作图集适配器，不执行上游代码。"""
import bisect,json,math
from collections import OrderedDict
from pathlib import Path
from PySide6.QtGui import QPixmap

ASSETS=Path(__file__).resolve().parent/'assets/companion_dafeiyu'
STATES={'idle':'idle','working':'think','done':'understood','sleeping':'sleep','question':'waiting','read':'dictionary','hum':'hum','stretch':'stretch','tail':'tail-sway','carrying':'drag','error':'sorry'}

class DafeiyuFrames:
    def __init__(self):
        self.manifest=json.loads((ASSETS/'manifest.v4.json').read_text(encoding='utf8'))
        self.clips=self.manifest['clips'];self.cache=OrderedDict();self.atlases=OrderedDict()
        # 高清待机有睁眼/闭眼两帧；稀疏眨眼配合原生呼吸缩放，避免一直静止。
        self.clips['idle']=dict(frames=[['idle-front',0],['idle-front',1],['idle-front',0]],times=[2400,130,900],loop=True)
    def source(self,state):
        clip=self.clips[STATES.get(state,'idle')]
        return clip,len(clip['frames']),sum(clip['times'])/1000
    def frame_at(self,state,elapsed):
        clip,count,duration=self.source(state);ms=max(0,elapsed*1000)
        if state not in ('sleeping','carrying'):ms%=duration*1000
        end=[];total=0
        for t in clip['times']:total+=t;end.append(total)
        return self.frame(state,min(bisect.bisect_right(end,ms),count-1))
    def frame(self,state,index):
        clip,count,duration=self.source(state);name,original=clip['frames'][index%count]
        meta=self.manifest['atlases'][name];location=meta['frames'].index(original);key=(name,original)
        if key in self.cache:self.cache.move_to_end(key);return self.cache[key]
        if name not in self.atlases:
            pix=QPixmap(str(ASSETS/(name+'-256.webp')))
            if pix.isNull():raise ValueError('角色动作素材损坏或缺失：'+name)
            self.atlases[name]=pix
            while len(self.atlases)>4:self.atlases.popitem(last=False)
        self.atlases.move_to_end(name)
        pix=self.atlases[name].copy(location%meta['columns']*256,location//meta['columns']*256,256,256)
        self.cache[key]=pix
        while len(self.cache)>100:self.cache.popitem(last=False)
        return pix
