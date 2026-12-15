"""Evaluate development predictions; never use the sealed test answer key during tuning."""
from pathlib import Path
import sys
import pandas as pd
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix

sys.path.insert(0, str(Path(__file__).resolve().parent))
from src.decision_rules import evaluate_claim

def evaluate_dev():
    root = Path(__file__).resolve().parents[1]
    df = pd.read_csv(root / "data/development/dev_claims_labelled.csv")
    preds = df.apply(lambda r: evaluate_claim(r), axis=1, result_type="expand")
    decision_acc = accuracy_score(df["decision"], preds["decision"])
    rule_acc = accuracy_score(df["rule_id"], preds["rule_id"])
    print(f"Development decision accuracy: {decision_acc:.3f}")
    print(f"Development rule accuracy: {rule_acc:.3f}")
    print("\\nDecision report:")
    print(classification_report(df["decision"], preds["decision"], zero_division=0))
    print("Confusion matrix:")
    print(confusion_matrix(df["decision"], preds["decision"], labels=["APPROVE","REJECT","NEEDS_MORE_INFO"]))
    out = df[["claim_id", "decision", "rule_id"]].copy()
    out["predicted_decision"] = preds["decision"]
    out["predicted_rule_id"] = preds["rule_id"]
    out["decision_error"] = out["decision"] != out["predicted_decision"]
    out["rule_error"] = out["rule_id"] != out["predicted_rule_id"]
    out.to_csv(root / "results/dev_error_analysis.csv", index=False)
    print(f"Error analysis saved to {root / 'results/dev_error_analysis.csv'}")

if __name__ == "__main__":
    evaluate_dev()
