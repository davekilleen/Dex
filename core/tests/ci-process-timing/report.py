"""Summarize hosted short-bound subprocess timings without printing command lines."""

import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median


def main(paths: list[Path]) -> None:
    groups = defaultdict(list)
    per_test = defaultdict(list)
    release_tree = []
    tests = set()
    for path in paths:
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                sample = json.loads(line)
                phase, operation, test = sample["phase"], sample["operation"], sample["test"]
                groups[phase, operation].append(sample)
                per_test[test, phase, operation].append(sample)
                tests.add(test)
                if operation == "git ls-tree" and test.endswith(
                    "::test_release_branch_strips_dev_files_and_untracks_v1_local_only_files"
                ):
                    release_tree.append(sample)
    print(f"Short-bound subprocess timing covered {len(tests)} test functions.")
    for (phase, operation), samples in sorted(groups.items()):
        summarize(f"{phase}: {operation}", samples)
    if release_tree:
        summarize("release smoke startup: git ls-tree", release_tree)
    for (test, phase, operation), samples in sorted(per_test.items()):
        summarize(f"{test} ({phase}): {operation}", samples)


def summarize(label, samples):
    completed = [sample["seconds"] for sample in samples if not sample["timed_out"]]
    observed = max(sample["seconds"] for sample in samples)
    completed_stats = f"{median(completed):.3f}s / {max(completed):.3f}s" if completed else "n/a"
    print(
        f"{label}, {len(completed)}/{len(samples)} completed, "
        f"completed median / worst {completed_stats}, "
        f"maximum elapsed including timeouts {observed:.3f}s"
    )


if __name__ == "__main__":
    main([Path(filename) for filename in sys.argv[1:]])
