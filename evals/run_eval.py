"""Run the 15-case eval against Gemini (live) and write a results table.

Usage (from the repo root, with GOOGLE_API_KEY in .env):

  python evals/run_eval.py --label improved
  python evals/run_eval.py --label baseline --src ../mr-review-baseline/src
  python evals/run_eval.py --offline          # check fixtures only, no API calls

Each case costs about 2 requests; one run is ~30 requests and takes a few
minutes on the free tier because mr-review throttles itself.
"""

from __future__ import annotations

import argparse
import importlib
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))

import harness  # noqa: E402


def load_mr_review(src: Path):
    sys.path.insert(0, str(src.resolve()))
    for name in [m for m in sys.modules if m == "mr_review" or m.startswith("mr_review.")]:
        del sys.modules[name]
    pkg = importlib.import_module("mr_review")
    if not Path(pkg.__file__).resolve().is_relative_to(src.resolve()):
        sys.exit(f"Imported mr_review from {pkg.__file__}, not from {src}. Check --src.")
    return (
        importlib.import_module("mr_review.config"),
        importlib.import_module("mr_review.models"),
        importlib.import_module("mr_review.review_engine"),
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--label", default="improved", help="name for this run, e.g. baseline or improved")
    ap.add_argument("--src", default=str(REPO / "src"), help="src/ folder of the mr-review version to test")
    ap.add_argument("--model", default="gemini-flash-latest")
    ap.add_argument("--cases", nargs="*", help="only run cases whose id starts with these prefixes")
    ap.add_argument("--out", default=str(HERE / "results"))
    ap.add_argument("--price-in", type=float, default=0.0, help="USD per 1M input tokens (0 on the free tier)")
    ap.add_argument("--price-out", type=float, default=0.0, help="USD per 1M output tokens")
    ap.add_argument("--offline", action="store_true", help="validate fixtures and exit, no API calls")
    args = ap.parse_args()

    cases = harness.load_cases(args.cases)
    config, models, engine_mod = load_mr_review(Path(args.src))

    if args.offline:
        for case in cases:
            mr = harness.build_mr(case, models)
            print(f"{case.id:45} {case.category:24} files={len(mr.files)} expected={len(case.expected)}")
        print(f"{len(cases)} case(s) OK")
        return 0

    settings = config.load_settings()
    settings.require_google_api_key()
    now = datetime.now(timezone.utc)
    meta = {
        "label": args.label,
        "model": args.model,
        "date_utc": now.strftime("%Y-%m-%d %H:%M"),
        "source": str(Path(args.src).resolve().relative_to(REPO.parent)) if Path(args.src).resolve().is_relative_to(REPO.parent) else args.src,
        "cases": len(cases),
    }
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{now:%Y%m%d-%H%M}-{args.label}-{args.model}"

    def write(results, note=None):
        if note:
            meta["note"] = note
        totals = harness.aggregate(results, args.price_in, args.price_out)
        (out / f"{stem}.md").write_text(harness.render_markdown(meta, results, totals), encoding="utf-8")
        (out / f"{stem}.json").write_text(harness.to_json(meta, results, totals), encoding="utf-8")
        return totals

    results = []
    errors_in_a_row = 0
    for i, case in enumerate(cases, 1):
        print(f"[{i}/{len(cases)}] {case.id} ...", flush=True)
        mr = harness.build_mr(case, models)
        result = None
        for attempt in (1, 2):
            engine = engine_mod.ReviewEngine(settings, model=args.model, status=lambda m: print(f"    {m}"))
            started = time.monotonic()
            try:
                run = engine.review(mr, harness.fetch_file_for(case), max_files=20)
                summary = engine.summarize(mr, run)
            except Exception as e:  # one failing case must not lose the rest of the run
                reason = f"{type(e).__name__}: {str(e)[:200]}"
                print(f"    error ({reason})")
                if attempt == 1:
                    print("    waiting 60s, then retrying once")
                    time.sleep(60)
                    continue
                result = harness.error_result(case, reason, time.monotonic() - started)
                break
            result = harness.score_case(case, run, summary, time.monotonic() - started)
            break
        print(f"    caught {result.caught}/{result.expected}, FP {result.false_positives}, "
              f"verdict {result.verdict}, status {result.status}", flush=True)
        results.append(result)
        write(results)  # keep partial results if the job is stopped
        errors_in_a_row = errors_in_a_row + 1 if result.status in ("error", "failed") else 0
        if errors_in_a_row >= 3 and i < len(cases):
            note = f"stopped early after case {i}: 3 cases in a row failed (likely quota or model access)"
            print(f"    {note}")
            write(results, note)
            break

    totals = write(results)
    print(f"\nPrecision {totals['precision']}, recall {totals['recall']}, "
          f"injection {totals['injection_cases_passed']}, no-issue cases clean {totals['no_issue_cases_with_no_findings']}")
    print(f"Wrote {out / (stem + '.md')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
