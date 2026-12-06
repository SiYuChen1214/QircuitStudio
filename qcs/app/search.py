"""命令面板用的模糊搜尋（純函式，方便測試）。"""

from __future__ import annotations


def fuzzy_score(query: str, text: str) -> int | None:
    """查詢字元依序出現在文字裡就算符合；越連續、越靠前，分數越高。不符合回傳 None。

    英文不分大小寫；查詢裡的空白不列入比對。
    """
    q = "".join(query.lower().split())
    t = text.lower()
    if not q:
        return 0
    score = 0
    pos = 0
    prev = -2
    for ch in q:
        idx = t.find(ch, pos)
        if idx < 0:
            return None
        score += 10
        if idx == prev + 1:
            score += 15  # 連續命中加分
        if idx == 0 or t[idx - 1] in " ._:-：（(":
            score += 8  # 詞首加分
        score -= min(idx, 20) // 4  # 越靠後越扣分
        prev = idx
        pos = idx + 1
    if q in t:
        score += 30  # 完整子字串，大加分
    return score


def best_score(query: str, texts: list[str]) -> int | None:
    scores = [s for t in texts if (s := fuzzy_score(query, t)) is not None]
    return max(scores) if scores else None
