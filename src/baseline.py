"""Simple policy baseline for local testing and API use."""
from pathlib import Path
import sys
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from src.decision_rules import evaluate_claim

def predict_claim(claim):
    return evaluate_claim(claim)

def run_baseline(input_csv=None, output_csv=None):
    root = Path(__file__).resolve().parents[1]
    input_csv = Path(input_csv) if input_csv else root / "data/development/dev_claims_labelled.csv"
    output_csv = Path(output_csv) if output_csv else root / "results/dev_predictions.csv"
    df = pd.read_csv(input_csv)
    predictions = df.apply(lambda r: evaluate_claim(r), axis=1, result_type="expand")
    out = pd.concat([df[["claim_id", "decision", "rule_id"]].rename(
        columns={"decision":"actual_decision", "rule_id":"actual_rule_id"}).reset_index(drop=True),
        predictions.add_prefix("predicted_")], axis=1)
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(output_csv, index=False)
    print(f"Saved baseline predictions to {output_csv}")
    return out

if __name__ == "__main__":
    run_baseline()
