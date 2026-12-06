"""Fine-tune DistilBERT to tag SROIE receipt fields (company, date, address, total).

Data (same 70/30 split as scripts/evaluate.py, so the test split stays unseen):
  dev receipts 1-388   -> training
  dev receipts 389-438 -> validation: picks the best epoch
  test receipts        -> not used here; scored once by scripts/evaluate_distilbert.py

Text = the dataset's own OCR text, rebuilt into lines exactly as in evaluate.py.
Labels = SROIE's field values located in that text and turned into word BIO tags
(dms/bert_ner.py). Receipts where a labelled field can't be located are skipped.

Training: plain PyTorch loop, AdamW, learning rate 5e-5 with linear warm-up and decay,
batches of 8 windows of up to 256 tokens, cross-entropy on each word's first token.

Usage:
  python scripts/finetune_distilbert.py                 # 4 epochs, ~1 h on a plugged-in laptop CPU
  python scripts/finetune_distilbert.py --epochs 1 --limit 16   # quick check
Saves the best model to models/distilbert-sroie/ and results/distilbert_training.json.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dms.bert_ner import (BASE_MODEL, LABELS, MODEL_DIR, BertNER, bio_tags,  # noqa: E402
                          encode_windows, label_spans, pad_batch)
from evaluate import SROIE, gold_text, is_correct, is_near  # noqa: E402

RESULTS = ROOT / "results"
SEED = 42


def receipt_ids() -> dict[str, list[str]]:
    ids = sorted(p.stem for p in (SROIE / "key").glob("*.json"))
    dev = ids[: round(len(ids) * 0.7)]
    return {"train": dev[:388], "val": dev[388:]}


def load_gold(rid: str) -> dict:
    return json.loads((SROIE / "key" / f"{rid}.json").read_text(encoding="utf-8", errors="replace"))


def training_windows(ids: list[str], tokenizer) -> tuple[list[dict], int]:
    windows, skipped = [], 0
    for rid in ids:
        text = gold_text(rid)
        spans = label_spans(text, load_gold(rid))
        if not all(spans.values()):  # a field we couldn't locate would be taught as "O"
            skipped += 1
            continue
        tagged = bio_tags(text, spans)
        windows += encode_windows(tokenizer, [w for w, _ in tagged], [t for _, t in tagged])
    return windows, skipped


def validate(ner: BertNER, ids: list[str]) -> dict[str, float]:
    """Share of validation receipts with each field right (address: >= 90% similar)."""
    correct = {"company": 0, "date": 0, "total": 0, "address": 0}
    for rid in ids:
        gold, text = load_gold(rid), gold_text(rid)
        found = ner.fields(text)
        for field in ("company", "date", "total"):
            correct[field] += is_correct(field, found[field], gold)
        correct["address"] += is_near(found["address"], gold["address"])
    scores = {f: c / len(ids) for f, c in correct.items()}
    scores["mean"] = sum(scores.values()) / len(correct)
    return scores


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, default=4)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--lr", type=float, default=5e-5)
    parser.add_argument("--limit", type=int, default=None, help="use only N training receipts (quick check)")
    # On the development laptop (Intel Core Ultra 7 155H, torch 2.4 CPU) backward passes with
    # more than one thread gave wrong gradients (~22x too large), so training uses one thread.
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--out", type=Path, default=MODEL_DIR)
    args = parser.parse_args()

    import torch
    from transformers import AutoModelForTokenClassification, AutoTokenizer, get_linear_schedule_with_warmup

    torch.set_num_threads(args.threads)
    random.seed(SEED)
    torch.manual_seed(SEED)

    ids = receipt_ids()
    if args.limit:
        ids = {"train": ids["train"][: args.limit], "val": ids["val"][: max(4, args.limit // 4)]}
    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL)
    model = AutoModelForTokenClassification.from_pretrained(
        BASE_MODEL, num_labels=len(LABELS),
        id2label=dict(enumerate(LABELS)), label2id={l: i for i, l in enumerate(LABELS)})

    windows, skipped = training_windows(ids["train"], tokenizer)
    steps_per_epoch = -(-len(windows) // args.batch_size)
    print(f"{len(ids['train']) - skipped} training receipts ({skipped} skipped: field not located), "
          f"{len(windows)} windows, {steps_per_epoch} steps per epoch; "
          f"{len(ids['val'])} validation receipts", flush=True)

    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    total_steps = steps_per_epoch * args.epochs
    scheduler = get_linear_schedule_with_warmup(optimizer, int(0.1 * total_steps), total_steps)

    log = {"base_model": BASE_MODEL, "labels": LABELS, "train_receipts": len(ids["train"]) - skipped,
           "skipped": skipped, "val_receipts": len(ids["val"]), "windows": len(windows),
           "epochs": [], "args": {k: str(v) for k, v in vars(args).items()}}
    best = -1.0
    started = time.time()
    for epoch in range(1, args.epochs + 1):
        model.train()
        random.shuffle(windows)
        losses = []
        for step in range(steps_per_epoch):
            batch = pad_batch(windows[step * args.batch_size:(step + 1) * args.batch_size],
                              tokenizer.pad_token_id)
            loss = model(**batch).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            optimizer.zero_grad()
            losses.append(loss.item())
            if (step + 1) % 10 == 0:
                print(f"  epoch {epoch} step {step + 1}/{steps_per_epoch} "
                      f"loss {sum(losses[-10:]) / 10:.4f} ({(time.time() - started) / 60:.1f} min)", flush=True)

        model.eval()
        ner = BertNER.__new__(BertNER)  # reuse the in-memory model, no save/load needed
        ner.tokenizer, ner.model, ner._torch = tokenizer, model, torch
        scores = validate(ner, ids["val"])
        entry = {"epoch": epoch, "train_loss": sum(losses) / len(losses), "val": scores,
                 "minutes": (time.time() - started) / 60}
        log["epochs"].append(entry)
        print(f"epoch {epoch}: loss {entry['train_loss']:.4f}, validation "
              + ", ".join(f"{k} {v:.3f}" for k, v in scores.items()), flush=True)
        if scores["mean"] > best:
            best = scores["mean"]
            log["best_epoch"] = epoch
            args.out.mkdir(parents=True, exist_ok=True)
            model.save_pretrained(args.out)
            tokenizer.save_pretrained(args.out)
            print(f"  saved to {args.out}", flush=True)

    RESULTS.mkdir(exist_ok=True)
    name = "distilbert_training.json" if not args.limit else "distilbert_training_quick.json"
    (RESULTS / name).write_text(json.dumps(log, indent=2), encoding="utf-8")
    print(f"best epoch {log['best_epoch']} (validation mean {best:.3f}); "
          f"{(time.time() - started) / 60:.0f} min in all", flush=True)


if __name__ == "__main__":
    main()
