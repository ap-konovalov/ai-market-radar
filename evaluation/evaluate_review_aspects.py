"""Сравнивает найденные темы отзывов с подготовленными правильными ответами."""

import json
from collections import Counter
from pathlib import Path

from app.reviews.aspects import classify_review

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "demo-sites" / "reviews.json"


def main() -> None:
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    reviews = corpus["reviews"]
    size = len(reviews)

    tp = fp = fn = 0
    sentiment_ok = sentiment_bad = 0
    per_aspect: dict[str, Counter] = {}
    for review in reviews:
        gold = {item["aspect"]: item["sentiment"] for item in review["aspects"]}
        predicted = {
            item.aspect.value: item.sentiment.value
            for item in classify_review(review["review_id"], review["text"]).aspects
        }
        for aspect in gold:
            bucket = per_aspect.setdefault(aspect, Counter())
            if aspect in predicted:
                tp += 1
                bucket["tp"] += 1
                if gold[aspect] == predicted[aspect]:
                    sentiment_ok += 1
                    bucket["sentiment_ok"] += 1
                else:
                    sentiment_bad += 1
            else:
                fn += 1
                bucket["fn"] += 1
        for aspect in predicted:
            if aspect not in gold:
                fp += 1
                per_aspect.setdefault(aspect, Counter())["fp"] += 1

    print(f"отзывов: {size}, упоминаний в эталоне: {tp + fn}")
    print(f"Aspect Precision: {tp / (tp + fp):.3f}  ({tp} из {tp + fp})")
    print(f"Aspect Recall:    {tp / (tp + fn):.3f}  ({tp} из {tp + fn})")
    print(f"Sentiment Accuracy: {sentiment_ok / (sentiment_ok + sentiment_bad):.3f} "
          f"({sentiment_ok} из {sentiment_ok + sentiment_bad})")
    print()
    print(f"{'аспект':20} {'найдено':>8} {'пропущено':>10} {'лишних':>8} {'тональность':>12}")
    for aspect, bucket in sorted(per_aspect.items()):
        found = bucket["tp"]
        sentiment = (
            f"{bucket['sentiment_ok'] / found:.3f}" if found else "—"
        )
        print(f"{aspect:20} {found:>8} {bucket['fn']:>10} {bucket['fp']:>8} {sentiment:>12}")


if __name__ == "__main__":
    main()
