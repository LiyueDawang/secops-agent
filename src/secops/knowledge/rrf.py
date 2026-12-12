"""RRF（Reciprocal Rank Fusion）：免训练的多路排序融合。

score(doc) = Σ_path 1 / (k + rank_path(doc))，rank 从 1 开始；
不在某一路候选里的 doc 该路贡献 0。k 是平滑常数（惯例 60）。

对比线性加权（0.70*bm25 + 0.20*vector + 0.10*exact）：
- RRF 只吃名次不吃原始分数：各路分数量纲不同（BM25 无上界、cosine 在
  [0,1]）时不用归一化，鲁棒、免调权重；
- 代价是丢掉分数强度信息（第 1 名和第 2 名差距 10 倍也只看名次），
  而且 k 本身也是超参，只是不如权重那么敏感。
"""

from __future__ import annotations

from typing import Sequence

DEFAULT_K = 60


def rrf_fuse(
    rankings: Sequence[Sequence[str]],
    k: int = DEFAULT_K,
) -> dict[str, float]:
    """rankings: 每路一个有序 doc_id 列表（名次从 1 开始）。

    返回 {doc_id: rrf 总分}。doc 在多路都出现时分数累加——这正是 RRF
    奖励"多路共识"的方式。
    """
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank)
    return scores
