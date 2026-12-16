"""对已标注的来源级查询评测实际分层上下文；草稿结果单独标明，不作为质量结论。"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import DispatchEnvConfig
from railway_agent.rag.evidence import retrieve_context


def source_metrics(sources, relevant, k):
    paths = list(dict.fromkeys(source["source_path"] for source in sources))[:k]
    gold = set(relevant)
    hits = [int(path in gold) for path in paths]
    dcg = sum(hit / math.log2(rank + 2) for rank, hit in enumerate(hits))
    ideal = sum(1 / math.log2(rank + 2) for rank in range(min(k, len(gold))))
    return {"recall": sum(hits) / len(gold) if gold else None,
            "precision": sum(hits) / k if gold else None,
            "ndcg": dcg / ideal if ideal else None,
            "mrr": next((1 / (rank + 1) for rank, hit in enumerate(hits) if hit), 0) if gold else None}


def evaluate_queries(samples, include_drafts=False):
    if not isinstance(samples, list):
        raise ValueError("查询集须为数组")
    routes = DispatchEnvConfig.get("rag.routes")
    k = DispatchEnvConfig.get("rag.context.top_k")
    if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
        raise ValueError("评测要求 rag.context.top_k 为正整数")
    rows, ids = [], set()
    for sample in samples:
        if (not isinstance(sample, dict) or not isinstance(sample.get("id"), str)
                or not sample["id"] or sample["id"] in ids or not isinstance(sample.get("layer"), str)
                or sample["layer"] not in routes
                or not isinstance(sample.get("query"), str) or not sample["query"].strip()
                or sample.get("annotation_status") not in ("draft", "reviewed")):
            raise ValueError("查询样例的标识、层级、问题或标注状态无效")
        ids.add(sample["id"])
        if sample.get("accident_card") is not None and not isinstance(sample["accident_card"], dict):
            raise ValueError("accident_card 须为对象")
        relevant = sample.get("relevant_sources")
        negative = sample.get("expect_no_match", False)
        if (not isinstance(relevant, list) or any(not isinstance(path, str) or not path.strip() for path in relevant)
                or not isinstance(negative, bool) or (negative and relevant) or (not negative and not relevant)):
            raise ValueError("正例须提供相关来源，负例须提供空来源并声明 expect_no_match")
    for sample in samples:
        if sample["annotation_status"] == "draft" and not include_drafts:
            continue
        relevant, negative = sample["relevant_sources"], sample.get("expect_no_match", False)
        started = time.perf_counter()
        packet = retrieve_context(sample["layer"], sample["query"], sample.get("accident_card"))
        sources = packet["sources"]
        route = routes[sample["layer"]]
        rows.append({"id": sample["id"], "layer": sample["layer"], "annotation_status": sample["annotation_status"],
            "status": packet["status"], "sources": sources, "elapsed_ms": (time.perf_counter() - started) * 1000,
            "route_valid": all(s["category"] in route["allowed_categories"] and s["category"] not in route["blocked_categories"] for s in sources),
            "metrics": source_metrics(sources, relevant, k),
            "negative_pass": packet["status"] == "no_match" and not sources if negative else None})
    if not rows:
        raise ValueError("没有可评测的已审核样例；草稿仅可通过 --include-drafts 作初步检查")
    groups = {}
    for state in ("reviewed", "draft"):
        group = [row for row in rows if row["annotation_status"] == state]
        if not group:
            continue
        positives = [row for row in group if row["metrics"]["recall"] is not None]
        negatives = [row for row in group if row["negative_pass"] is not None]
        groups[state] = {"count": len(group), "positive_count": len(positives), "negative_count": len(negatives),
            "mean_metrics": {name: sum(row["metrics"][name] for row in positives) / len(positives) if positives else None
                             for name in ("recall", "precision", "ndcg", "mrr")},
            "negative_pass_rate": sum(row["negative_pass"] for row in negatives) / len(negatives) if negatives else None}
    return {"schema_version": "1.0", "granularity": "unique_source_path", "top_k": k,
            "groups": groups, "rows": rows, "skipped_drafts": sum(s["annotation_status"] == "draft" for s in samples) if not include_drafts else 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queries", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--include-drafts", action="store_true")
    args = parser.parse_args()
    with args.queries.open(encoding="utf-8") as handle:
        result = evaluate_queries(json.load(handle), args.include_drafts)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({"top_k": result["top_k"], "groups": result["groups"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
