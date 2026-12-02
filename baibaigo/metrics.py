"""字元錯誤率（CER）：先去掉標點與空白（只留文字與數字），再算編輯距離 ÷ 參考字數。"""
import re


def normalize(text):
    return re.sub(r"[^\w]|_", "", text or "")


def cer(reference, hypothesis):
    ref, hyp = normalize(reference), normalize(hypothesis)
    d = list(range(len(hyp) + 1))
    for i, rc in enumerate(ref, 1):
        prev, d[0] = d[0], i
        for j, hc in enumerate(hyp, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (rc != hc))
    return d[len(hyp)] / max(1, len(ref))
