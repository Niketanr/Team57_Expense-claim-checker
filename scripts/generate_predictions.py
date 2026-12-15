"""Generate predictions for the sealed test set using Member 1 baseline."""

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.decision_rules import evaluate_claim

INPUT_FILE = ROOT / "data" / "sealed_test" / "sealed_test_claims.csv"
OUTPUT_FILE = ROOT / "predictions.csv"


def main():
    df = pd.read_csv(INPUT_FILE)
    predictions = []

    for _, row in df.iterrows():
        result = evaluate_claim(row)

        predictions.append({
            "claim_id": row["claim_id"],
            "predicted_decision": result["decision"],
            "predicted_rule_number": result["rule_id"],
        })

    output = pd.DataFrame(predictions)
    output.to_csv(OUTPUT_FILE, index=False)

    print(f"Total predictions: {len(output)}")
    print(f"Saved to: {OUTPUT_FILE}")
    print("\nDecision distribution:")
    print(output["predicted_decision"].value_counts())
    print("\nFirst five predictions:")
    print(output.head().to_string(index=False))


if __name__ == "__main__":
    main()