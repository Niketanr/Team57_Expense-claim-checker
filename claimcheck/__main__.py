"""Try one bill: python -m claimcheck bill.txt --purpose "Client visit" --note "..." """

import argparse
import logging
from pathlib import Path

from claimcheck.llm import LLMClient
from claimcheck.models import ClaimForm
from claimcheck.pipeline import analyse_claim

parser = argparse.ArgumentParser(prog="claimcheck", description="Analyse one bill")
parser.add_argument("bill", type=Path, help="text file holding the bill")
parser.add_argument("--purpose", default="", help="trip purpose from the claim form")
parser.add_argument("--note", default="", help="manager note from the claim form")
args = parser.parse_args()
if not args.bill.is_file():
    parser.error(f"no such file: {args.bill}")

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
claim = ClaimForm(claim_id="CLI", employee_id="CLI", trip_purpose=args.purpose, manager_note=args.note)
text = args.bill.read_text(encoding="utf-8", errors="replace")
print(analyse_claim(claim, text, LLMClient.from_env()).model_dump_json(indent=2))
