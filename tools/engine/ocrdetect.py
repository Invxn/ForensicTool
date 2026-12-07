"""随包模型的离线OCR适配器；不联网、不修改输入。"""
import argparse,json,sys
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--image',required=True);args=parser.parse_args()
    try:
        from rapidocr_onnxruntime import RapidOCR
        engine=RapidOCR(intra_op_num_threads=2,inter_op_num_threads=1)
        result,_=engine(args.image)
        lines=[dict(text=str(row[1]),confidence=float(row[2])) for row in (result or [])]
        return dict(status='ok' if lines else 'empty',engine='RapidOCR（本地ONNX）',segments=[dict(locator='第1页',text='\n'.join(x['text'] for x in lines))] if lines else [],lines=lines,reason='' if lines else '图片已处理，未识别到文字')
    except ImportError:return dict(status='needs_engine',reason='缺少 rapidocr-onnxruntime，本地OCR引擎不可用',segments=[])
    except Exception as e:return dict(status='error',reason='本地OCR处理失败：'+str(e)[:200],segments=[])
if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    print(json.dumps(main(),ensure_ascii=False))
