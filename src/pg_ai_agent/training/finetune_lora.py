from __future__ import annotations

import argparse
import math
import inspect
import json
from pathlib import Path
from typing import Any


def format_example(example: dict[str, Any]) -> str:
    instruction = str(example.get("instruction", "")).strip()
    context = str(example.get("input", "")).strip()
    output = str(example.get("output", "")).strip()

    parts = ["### Task", instruction or "(no instruction)"]
    if context:
        parts.extend(["", "### Context", context])
    parts.extend(["", "### Response", output])
    return "\n".join(parts)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="LoRA fine-tuning for local HuggingFace models")
    parser.add_argument("--dataset", required=True, help="Path to JSONL training dataset")
    parser.add_argument("--base-model", required=True, help="Base model id")
    parser.add_argument("--output-dir", required=True, help="Directory for LoRA adapter output")
    parser.add_argument(
        "--resume-adapter-path",
        default="",
        help="Optional existing LoRA adapter directory to continue training from",
    )
    parser.add_argument("--eval-split", type=float, default=0.1, help="Evaluation split ratio (0.0-0.5)")
    parser.add_argument("--max-length", type=int, default=512, help="Tokenized sequence length")
    parser.add_argument("--epochs", type=float, default=1.0, help="Training epochs")
    parser.add_argument("--learning-rate", type=float, default=2e-4, help="Learning rate")
    parser.add_argument("--batch-size", type=int, default=1, help="Per-device train batch size")
    parser.add_argument("--eval-batch-size", type=int, default=1, help="Per-device eval batch size")
    parser.add_argument("--gradient-accumulation", type=int, default=16, help="Gradient accumulation steps")
    parser.add_argument("--warmup-ratio", type=float, default=0.03, help="Warmup ratio used only when --warmup-steps=0")
    parser.add_argument("--warmup-steps", type=int, default=0, help="Explicit warmup steps (preferred on newer transformers)")
    parser.add_argument("--weight-decay", type=float, default=0.0, help="Weight decay")
    parser.add_argument("--logging-steps", type=int, default=10, help="Trainer logging interval")
    parser.add_argument("--save-steps", type=int, default=100, help="Trainer save interval")
    parser.add_argument("--max-train-samples", type=int, default=0, help="Optional cap for training rows")
    parser.add_argument("--max-eval-samples", type=int, default=0, help="Optional cap for eval rows")
    parser.add_argument("--max-steps", type=int, default=0, help="Optional hard cap for optimizer steps (0 disables)")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    parser.add_argument("--lora-r", type=int, default=16, help="LoRA rank")
    parser.add_argument("--lora-alpha", type=int, default=32, help="LoRA alpha")
    parser.add_argument("--lora-dropout", type=float, default=0.05, help="LoRA dropout")
    parser.add_argument(
        "--target-modules",
        default="q_proj,v_proj,k_proj,o_proj,up_proj,down_proj,gate_proj",
        help="Comma-separated module names for LoRA",
    )
    parser.add_argument("--bf16", action="store_true", help="Use bf16 training when supported")
    parser.add_argument("--fp16", action="store_true", help="Use fp16 training when supported")
    parser.add_argument("--gradient-checkpointing", action="store_true", help="Enable gradient checkpointing")
    return parser.parse_args()


def _load_rows(dataset_path: str) -> list[dict[str, Any]]:
    path = Path(dataset_path)
    if not path.exists():
        raise FileNotFoundError(f"Dataset not found: {dataset_path}")

    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        rows.append(json.loads(line))

    if not rows:
        raise ValueError("Dataset is empty")
    return rows


def main() -> None:
    args = parse_args()

    # Heavy dependencies are imported here so basic project workflows don't require training stack.
    import torch
    from datasets import Dataset
    from peft import LoraConfig, PeftModel, TaskType, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer, Trainer, TrainingArguments

    rows = _load_rows(args.dataset)

    dataset = Dataset.from_list(rows)
    if args.max_train_samples > 0:
        dataset = dataset.select(range(min(args.max_train_samples, len(dataset))))

    if args.eval_split > 0 and len(dataset) > 1:
        split = dataset.train_test_split(test_size=min(max(args.eval_split, 0.01), 0.5), seed=args.seed)
        train_ds = split["train"]
        eval_ds = split["test"]
    else:
        train_ds = dataset
        eval_ds = None

    if eval_ds is not None and args.max_eval_samples > 0:
        eval_ds = eval_ds.select(range(min(args.max_eval_samples, len(eval_ds))))

    tokenizer = AutoTokenizer.from_pretrained(args.base_model, use_fast=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    def _tokenize(batch: dict[str, list[Any]]) -> dict[str, list[list[int]]]:
        inputs = batch.get("input", [""] * len(batch["instruction"]))
        texts = [
            format_example({"instruction": i, "input": inp, "output": o})
            for i, inp, o in zip(batch["instruction"], inputs, batch["output"])
        ]
        encoded = tokenizer(
            texts,
            truncation=True,
            padding="max_length",
            max_length=args.max_length,
        )
        labels = []
        for ids, mask in zip(encoded["input_ids"], encoded["attention_mask"]):
            # Ignore padded tokens for loss computation.
            labels.append([tok if attn == 1 else -100 for tok, attn in zip(ids, mask)])
        encoded["labels"] = labels
        return encoded

    remove_cols = [col for col in train_ds.column_names if col in {"instruction", "input", "output"}]
    train_tok = train_ds.map(_tokenize, batched=True, remove_columns=remove_cols)
    eval_tok = eval_ds.map(_tokenize, batched=True, remove_columns=remove_cols) if eval_ds is not None else None

    use_cpu = not torch.cuda.is_available()

    model = AutoModelForCausalLM.from_pretrained(
        args.base_model,
        dtype=torch.bfloat16 if args.bf16 else (torch.float16 if args.fp16 else torch.float32),
    )
    if args.gradient_checkpointing:
        model.gradient_checkpointing_enable()

    resume_adapter_path = args.resume_adapter_path.strip()
    if resume_adapter_path:
        try:
            model = PeftModel.from_pretrained(model, resume_adapter_path, is_trainable=True)
        except TypeError:
            # Older peft versions may not support is_trainable parameter.
            model = PeftModel.from_pretrained(model, resume_adapter_path)
            for name, param in model.named_parameters():
                if "lora_" in name:
                    param.requires_grad = True
        print(f"Resuming LoRA training from: {resume_adapter_path}")
    else:
        lora_cfg = LoraConfig(
            r=args.lora_r,
            lora_alpha=args.lora_alpha,
            lora_dropout=args.lora_dropout,
            target_modules=[x.strip() for x in args.target_modules.split(",") if x.strip()],
            task_type=TaskType.CAUSAL_LM,
        )
        model = get_peft_model(model, lora_cfg)

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Keep compatibility across transformers versions by filtering unsupported args.
    supported = set(inspect.signature(TrainingArguments.__init__).parameters.keys())
    kwargs: dict[str, Any] = {
        "output_dir": str(output_dir),
        "num_train_epochs": args.epochs,
        "max_steps": args.max_steps if args.max_steps > 0 else -1,
        "per_device_train_batch_size": args.batch_size,
        "per_device_eval_batch_size": args.eval_batch_size,
        "gradient_accumulation_steps": args.gradient_accumulation,
        "learning_rate": args.learning_rate,
        "weight_decay": args.weight_decay,
        "logging_steps": args.logging_steps,
        "save_steps": args.save_steps,
        "eval_steps": args.save_steps if eval_tok is not None else None,
        "dataloader_pin_memory": not use_cpu,
        "use_cpu": use_cpu,
        "bf16": args.bf16,
        "fp16": args.fp16,
        "seed": args.seed,
        "report_to": [],
        "load_best_model_at_end": eval_tok is not None,
        "metric_for_best_model": "eval_loss" if eval_tok is not None else None,
        "greater_is_better": False,
    }

    if "evaluation_strategy" in supported:
        kwargs["evaluation_strategy"] = "steps" if eval_tok is not None else "no"
    elif "eval_strategy" in supported:
        kwargs["eval_strategy"] = "steps" if eval_tok is not None else "no"

    # Newer transformers prefer warmup_steps over warmup_ratio.
    estimated_steps = max(1, math.ceil(len(train_tok) / max(1, args.batch_size * args.gradient_accumulation)))
    if args.max_steps > 0:
        estimated_steps = min(estimated_steps, args.max_steps)
    warmup_steps = args.warmup_steps if args.warmup_steps > 0 else max(0, int(estimated_steps * args.warmup_ratio))
    kwargs["warmup_steps"] = warmup_steps

    if "warmup_ratio" in supported:
        kwargs["warmup_ratio"] = None

    filtered_kwargs = {k: v for k, v in kwargs.items() if k in supported and v is not None}
    training_args = TrainingArguments(**filtered_kwargs)

    print(
        f"Training setup -> device={'CPU' if use_cpu else 'GPU'}, "
        f"train_rows={len(train_tok)}, eval_rows={len(eval_tok) if eval_tok is not None else 0}, "
        f"estimated_steps={estimated_steps}, warmup_steps={warmup_steps}"
    )

    trainer = Trainer(
        model=model,
        args=training_args,
        train_dataset=train_tok,
        eval_dataset=eval_tok,
    )

    train_result = trainer.train()
    train_metrics = dict(train_result.metrics)
    trainer.save_model(str(output_dir))
    tokenizer.save_pretrained(str(output_dir))

    eval_metrics: dict[str, Any] = {}
    if eval_tok is not None:
        eval_metrics = trainer.evaluate()

    run_summary = {
        "base_model": args.base_model,
        "dataset": args.dataset,
        "resume_adapter_path": resume_adapter_path,
        "train_rows": len(train_ds),
        "eval_rows": len(eval_ds) if eval_ds is not None else 0,
        "output_dir": str(output_dir),
        "train_metrics": train_metrics,
        "eval_metrics": eval_metrics,
        "lora": {
            "r": args.lora_r,
            "alpha": args.lora_alpha,
            "dropout": args.lora_dropout,
            "target_modules": [x.strip() for x in args.target_modules.split(",") if x.strip()],
        },
    }
    (output_dir / "run_summary.json").write_text(json.dumps(run_summary, indent=2), encoding="utf-8")

    print("Fine-tuning complete")
    print(f"Output directory: {output_dir}")
    print(f"Train rows: {len(train_ds)}")
    if eval_ds is not None:
        print(f"Eval rows: {len(eval_ds)}")
    print(f"Train metrics: {train_metrics}")
    if eval_metrics:
        print(f"Eval metrics: {eval_metrics}")


if __name__ == "__main__":
    main()
