"""Create an 80-row development set and 40-row sealed test set."""
from pathlib import Path
import pandas as pd
from src.data_generator import generate_claims
from src.decision_rules import label_dataframe

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw/all_claims_with_labels.csv"

def split_data():
    if RAW.exists():
        all_df = pd.read_csv(RAW)
    else:
        all_df = generate_claims()
    labelled = label_dataframe(all_df)

    dev = labelled.iloc[:80].copy()
    test = labelled.iloc[80:].copy()

    dev.to_csv(ROOT / "data/development/dev_claims_labelled.csv", index=False)
    # Keep test inputs and answer key separate. Share only sealed_test_claims.csv with teammates.
    test.drop(columns=["decision", "rule_id", "reason", "approved_amount"]).to_csv(
        ROOT / "data/sealed_test/sealed_test_claims.csv", index=False
    )
    test[["claim_id", "decision", "rule_id", "reason", "approved_amount"]].to_csv(
        ROOT / "data/sealed_test/ground_truth_PRIVATE_DO_NOT_SHARE.csv", index=False
    )
    print(f"Development rows: {len(dev)}")
    print(f"Sealed test rows: {len(test)}")
    print("Do not share ground_truth_PRIVATE_DO_NOT_SHARE.csv or tune against it.")
    return dev, test

if __name__ == "__main__":
    split_data()
