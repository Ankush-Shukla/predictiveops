#!/usr/bin/env python
"""Install a synthetic combined-scope champion for the isolated demo endpoint.

This deliberately does NOT install host/application production champions. In production,
app startup loads this root champion only as demo_predictor, where it cannot feed policy,
alerts, or remediation.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.models import registry
from data.synthetic.generator import GeneratorConfig, generate_dataset
from training.train import TrainConfig, run_training


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=14)
    parser.add_argument("--series", type=int, default=4)
    parser.add_argument("--seed", type=int, default=settings.synthetic_seed)
    parser.add_argument("--horizon", type=int, default=settings.horizon_minutes)
    parser.add_argument("--model-type", choices=("hgb", "logreg"), default="hgb")
    parser.add_argument("--replace-demo", action="store_true",
                        help="replace an existing synthetic combined-scope demo champion")
    args = parser.parse_args(argv)

    if args.days < 3 or args.series < 2:
        parser.error("--days must be >= 3 and --series must be >= 2")
    if not 15 <= args.horizon <= 30:
        parser.error("--horizon must be between 15 and 30 minutes")

    root = settings.model_dir
    existing = registry.champion_version(root)
    if existing:
        existing_meta_path = root / existing / "metadata.json"
        try:
            existing_meta = json.loads(existing_meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            parser.error(f"Existing champion {existing!r} has unreadable metadata; refusing to replace it.")
        is_demo = (
            existing_meta.get("scope", "combined") == "combined"
            and existing_meta.get("data_source") == "synthetic"
        )
        if not is_demo:
            parser.error(
                f"Existing root champion {existing!r} is not a synthetic combined demo; "
                "refusing to overwrite it."
            )
        if not args.replace_demo:
            print(json.dumps({
                "status": "already_installed",
                "version": existing,
                "model_role": "demo_only",
                "model_root": str(root),
            }, indent=2))
            return 0

    frame = generate_dataset(GeneratorConfig(
        days=args.days,
        n_series=args.series,
        seed=args.seed,
        horizon_minutes=args.horizon,
    ))
    result = run_training(
        frame,
        TrainConfig(
            model_type=args.model_type,
            scope="combined",
            horizon_minutes=args.horizon,
            seed=args.seed,
            model_root=root,
            use_mlflow=False,
            promote=False,
        ),
    )

    result.bundle.metadata.update({
        "model_role": "demo_only",
        "production_qualified": False,
        "disclaimer": (
            "DEMO ONLY: trained on synthetic data to exercise the PredictiveOps demo "
            "inference path. Not production-qualified and must not be used as evidence "
            "of real-world failure risk."
        ),
    })
    result.bundle.save(root / result.version)
    registry.set_champion(root, result.version)

    print(json.dumps({
        "status": "installed",
        "version": result.version,
        "model_role": "demo_only",
        "scope": "combined",
        "data_source": "synthetic",
        "production_qualified": False,
        "model_root": str(root),
        "quality_gates": result.report["gates"],
        "note": "Installed only for the isolated demo endpoint; production host/application registries are unchanged.",
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
