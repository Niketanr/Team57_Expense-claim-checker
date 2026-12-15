"""Shared deterministic policy interpretation for labels and baseline."""
import pandas as pd

def evaluate_claim(claim):
    """Return decision, rule_id, reason and approved_amount for one claim."""
    c = claim if isinstance(claim, dict) else claim.to_dict()
    amount = float(c.get("amount") or 0)
    category = str(c.get("category", "")).upper()

    # Clear violations take precedence over missing information.
    if bool(c.get("is_duplicate", False)):
        return result("REJECT", "R005", "Confirmed duplicate bill.", 0)
    if bool(c.get("is_alcohol", False)):
        return result("REJECT", "R001", "Alcohol is not reimbursable.", 0)
    if bool(c.get("is_personal", False)) or not bool(c.get("business_purpose", True)):
        return result("REJECT", "R008", "Expense is personal or lacks an official business purpose.", 0)

    # Essential evidence and travel context.
    if not bool(c.get("receipt_present", True)):
        return result("NEEDS_MORE_INFO", "R006", "Receipt is missing.", None)
    if not bool(c.get("receipt_readable", True)):
        return result("NEEDS_MORE_INFO", "R006", "Receipt is unclear or unreadable.", None)
    for field, rule in [("vendor", "R006"), ("bill_number", "R006"), ("expense_date", "R006")]:
        if not str(c.get(field, "")).strip():
            return result("NEEDS_MORE_INFO", rule, f"Required field '{field}' is missing.", None)

    if c.get("expense_date") < c.get("travel_start_date") or c.get("expense_date") > c.get("travel_end_date"):
        return result("NEEDS_MORE_INFO", "R009", "Expense date falls outside the declared travel period.", None)

    if category == "MEAL" and amount > 800 and not bool(c.get("manager_approval", False)):
        return result("NEEDS_MORE_INFO", "R001", "Meal expense exceeds ₹800/day and approval evidence is missing.", None)
    if category == "HOTEL" and amount > 4000 and not bool(c.get("manager_approval", False)):
        return result("NEEDS_MORE_INFO", "R003", "Hotel expense exceeds ₹4,000/night and prior approval is missing.", None)
    if category == "CAB":
        late = str(c.get("trip_time", "")) >= "21:00"
        airport = bool(c.get("is_airport_trip", False))
        if not (late or airport):
            return result("REJECT", "R002", "Cab is neither after 9 PM nor an airport trip.", 0)

    return result("APPROVE", rule_for(category), "Claim satisfies the prototype policy checks.", amount)

def rule_for(category):
    return {"MEAL":"R001", "CAB":"R002", "HOTEL":"R003", "TRAIN":"R004"}.get(category, "R008")

def result(decision, rule_id, reason, approved_amount):
    return {
        "decision": decision,
        "rule_id": rule_id,
        "reason": reason,
        "approved_amount": approved_amount
    }

def label_dataframe(df):
    evaluated = df.apply(lambda row: evaluate_claim(row), axis=1, result_type="expand")
    return pd.concat([df.reset_index(drop=True), evaluated], axis=1)
