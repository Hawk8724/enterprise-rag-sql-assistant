from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.rag.sample_docs import seed_sample_documents
from app.rag.store import HybridRAGStore

DEFAULT_GOLDEN_PATH = PROJECT_ROOT / "eval" / "golden_set.json"
MODES = ("bm25_only", "vector_only", "hybrid_rrf")


def load_golden_set(path: Path | None = None) -> list[dict[str, Any]]:
    target = Path(path) if path is not None else DEFAULT_GOLDEN_PATH
    return json.loads(target.read_text(encoding="utf-8"))


def evaluate_mode(
    store: HybridRAGStore,
    golden_set: list[dict[str, Any]],
    search_mode: str,
    top_k: int = 5,
) -> dict[str, Any]:
    hits = 0
    rr_sum = 0.0
    latencies_ms: list[float] = []

    for case in golden_set:
        question = case["question"]
        expected_doc = case["expected_doc_id"]
        must_contain = case.get("must_contain")

        t0 = time.perf_counter()
        results = store.search(question, top_k=top_k, search_mode=search_mode)
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        rank_found: int | None = None
        for idx, item in enumerate(results, start=1):
            doc_ok = item["doc_id"] == expected_doc
            text_ok = (must_contain in item["text"]) if must_contain else True
            if doc_ok and text_ok:
                rank_found = idx
                break

        if rank_found is not None:
            hits += 1
            rr_sum += 1.0 / rank_found

    total = max(1, len(golden_set))
    avg_ms = sum(latencies_ms) / max(1, len(latencies_ms))
    return {
        "mode": search_mode,
        "total": len(golden_set),
        "hits": hits,
        "recall_at_k": round(hits / total, 4),
        "mrr": round(rr_sum / total, 4),
        "avg_latency_ms": round(avg_ms, 2),
    }


def run_evaluation(
    golden_path: Path | None = None,
    top_k: int = 5,
) -> dict[str, dict[str, Any]]:
    golden = load_golden_set(golden_path)
    with tempfile.TemporaryDirectory() as tmpdir:
        store = HybridRAGStore(db_path=Path(tmpdir) / "eval_rag.db")
        seed_sample_documents(store)
        return {mode: evaluate_mode(store, golden, mode, top_k=top_k) for mode in MODES}


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate RAG retrieval modes.")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--min-recall", type=float, default=0.8)
    parser.add_argument("--golden", type=Path, default=DEFAULT_GOLDEN_PATH)
    args = parser.parse_args()

    summary = run_evaluation(golden_path=args.golden, top_k=args.top_k)
    print(f"{'Mode':<14} {'Recall@' + str(args.top_k):<10} {'MRR':<8} {'Avg Latency (ms)':<18}")
    print("-" * 52)
    for mode in MODES:
        m = summary[mode]
        print(
            f"{m['mode']:<14} {m['recall_at_k']:<10.4f} {m['mrr']:<8.4f} {m['avg_latency_ms']:<18.2f}"
        )

    hybrid_recall = summary["hybrid_rrf"]["recall_at_k"]
    if hybrid_recall < args.min_recall:
        print(
            f"FAIL: hybrid_rrf Recall@{args.top_k}={hybrid_recall:.4f} < min_recall={args.min_recall:.4f}",
            file=sys.stderr,
        )
        return 1
    print(f"PASS: hybrid_rrf Recall@{args.top_k}={hybrid_recall:.4f} >= {args.min_recall:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
