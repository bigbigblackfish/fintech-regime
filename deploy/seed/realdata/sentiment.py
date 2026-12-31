"""舆情情绪打分 —— 词典法（可解释）

为什么不用大模型或第三方情绪 API：
  1. 可解释：答辩时能逐条说清「这条新闻为什么被判负面」——
     matched_terms 列直接给出命中的词，比一个来源不明的分数有说服力得多；
  2. 零依赖：不引入外部服务的延迟、成本与稳定性问题；
  3. 可复现：同一份输入永远得到同一份分数。

算法（sentiment_method = 'dict-cn-fin-v1'）：
  1. 对标题 + 摘要做分词/子串匹配，统计正面词与负面词命中数
  2. 统计否定词命中数——否定词翻转极性（「利好落空」不是利好）
  3. score = (pos - neg) / (pos + neg)，无命中则为 0
  4. 标签：|score| < 0.15 判 NEUTRAL；正负都命中判 MIXED

★ 诚实边界：词典法对反讽、复杂长句、隐含语义无能为力。
  score 应被当作「关键词强度的粗粒度度量」，不是「真实情绪」。
  这一点已写入 docs/02-数据需求清单.md，不夸大为语义理解。
"""
from __future__ import annotations

POSITIVE = {
    "上涨": 1, "大涨": 1.2, "涨停": 1.2, "走高": 1, "反弹": 1, "回升": 1, "新高": 1.2,
    "利好": 1.2, "增长": 1, "大涨": 1.2, "盈利": 1, "增持": 1, "回购": 1, "分红": 0.8,
    "中标": 1, "突破": 1, "复苏": 1, "改善": 1, "超预期": 1.5, "创新高": 1.5, "扩产": 0.8,
    "订单": 0.8, "合作": 0.6, "签约": 0.8, "获批": 1, "上调": 1, "降准": 1, "降息": 1,
    "宽松": 1, "提振": 1, "净流入": 1, "买入": 0.8, "增持评级": 1.2, "推荐": 1,
    "看好": 1, "受益": 1, "机会": 0.6, "空间": 0.5, "领先": 0.8, "优势": 0.6,
}

NEGATIVE = {
    "下跌": 1, "大跌": 1.2, "跌停": 1.2, "走低": 1, "回调": 0.8, "下挫": 1.2, "新低": 1.2,
    "利空": 1.2, "下滑": 1, "亏损": 1.2, "减持": 1, "退市": 1.5, "暴跌": 1.5,
    "低于预期": 1.5, "风险": 1, "警示": 1, "问询": 0.8, "处罚": 1.2, "违规": 1.2,
    "调查": 1, "停牌": 1.2, "违约": 1.5, "债务": 0.8, "裁员": 1, "破产": 1.5,
    "净流出": 1, "抛售": 1.2, "卖出": 0.8, "下调": 1, "加息": 1, "收紧": 1,
    "衰退": 1.5, "疲软": 1, "承压": 1, "拖累": 1, "恶化": 1.2, "跌": 0.6,
    "减产": 0.8, "停产": 1, "违约风险": 1.5, "泡沫": 1.2, "崩": 1.5,
}

# 否定词：出现在命中词前后窗口内则翻转极性
NEGATORS = {"不", "未", "无", "没有", "难以", "并未", "尚未", "无法", "不再", "否认", "辟谣"}

_WINDOW = 6  # 命中词前后各取 N 字判断否定


def _hits(text: str, lexicon: dict[str, float]) -> tuple[float, list[str]]:
    total = 0.0
    terms: list[str] = []
    for term, weight in lexicon.items():
        start = 0
        while True:
            i = text.find(term, start)
            if i < 0:
                break
            total += weight
            terms.append(term)
            start = i + len(term)
    return total, terms


def score_one(title: str, summary: str) -> dict:
    """对单条新闻打分。返回可直接入库的各列。"""
    text = f"{title or ''}。{summary or ''}"
    pos_w, pos_terms = _hits(text, POSITIVE)
    neg_w, neg_terms = _hits(text, NEGATIVE)

    # 否定翻转：若命中词附近存在否定词，扣掉该权重的一半并计入 negator
    negator = 0
    for term in set(pos_terms + neg_terms):
        start = 0
        while True:
            i = text.find(term, start)
            if i < 0:
                break
            ctx = text[max(0, i - _WINDOW): i + len(term) + _WINDOW]
            if any(n in ctx for n in NEGATORS):
                negator += 1
                if term in POSITIVE:
                    pos_w -= POSITIVE[term] * 0.5
                else:
                    neg_w -= NEGATIVE[term] * 0.5
            start = i + len(term)

    pos_w, neg_w = max(pos_w, 0.0), max(neg_w, 0.0)
    denom = pos_w + neg_w
    score = (pos_w - neg_w) / denom if denom > 0 else 0.0

    if pos_w > 0 and neg_w > 0:
        label = "MIXED"
    elif score >= 0.15:
        label = "POSITIVE"
    elif score <= -0.15:
        label = "NEGATIVE"
    else:
        label = "NEUTRAL"

    return {
        "sentiment_score": round(float(score), 4),
        "sentiment_label": label,
        "positive_hits": len(pos_terms),
        "negative_hits": len(neg_terms),
        "negator_count": negator,
        "matched_terms": ",".join(sorted(set(pos_terms + neg_terms))[:20]),
        "sentiment_method": "dict-cn-fin-v1",
    }