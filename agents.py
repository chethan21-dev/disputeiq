"""The five DisputeIQ agents. Each reads the case file so far, appends its findings, and hands it on.
Agents only READ and FLAG. They never refund, block or report anything (human-in-the-loop)."""
import csv, re, statistics
from datetime import datetime
from data_gen import DEBIT

DB = []
OUTCOMES = ["Approve refund", "Reject dispute", "Escalate to fraud team", "Refer for AML review"]
MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}


def load_data(path):
    DB.clear()
    with open(path) as f:
        for r in csv.DictReader(f):
            r["amount"], r["old_balance"], r["new_balance"] = float(r["amount"]), float(r["old_balance"]), float(r["new_balance"])
            r["dt"] = datetime.strptime(r["timestamp"], "%Y-%m-%d %H:%M")
            DB.append(r)


# ---------------------------------------------------------------- Agent 1
KEYWORDS = {  # order = tie-break priority
    "Fraud / unrecognised": ["hack", "stolen", "recognise", "recognize", "authoris", "authoriz", "fraud", "scam"],
    "Duplicate charge": ["twice", "double", "duplicate", "charged again"],
    "Cheque bounce": ["cheque", "check ", "bounce", "returned"],
    "Failed withdrawal": ["atm", "dispens", "no cash", "did not give", "didn't give", "not received"],
    "Low-balance fee": ["fee", "overdraft", "charged a"],
}


def agent1(text, account_hint=""):
    t = text.lower()
    scores = {k: sum(w in t for w in ws) for k, ws in KEYWORDS.items()}
    best = max(scores.values())
    dtype = next((k for k, v in scores.items() if v == best), None) if best else "Unrecognised transaction"
    m = re.search(r"[£$]\s?([\d,]+(?:\.\d{1,2})?)|([\d,]+(?:\.\d\d)?)\s?(?:pounds|gbp)", text, re.I)
    amount = float((m.group(1) or m.group(2)).replace(",", "")) if m else None
    date = None
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if m: date = m.group(0)
    else:
        m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s*(\d{4})?", t)
        if m: date = f"{m.group(3) or 2026}-{MONTHS[m.group(2)]:02d}-{int(m.group(1)):02d}"
    ch = next((c for c, w in [("ATM", "atm"), ("Cheque", "cheque"), ("Branch", "branch"), ("Online", "online"), ("Online", "app")] if w in t), "Unknown")
    m = re.search(r"ACC\d{4}", text, re.I)
    account = m.group(0).upper() if m else account_hint.strip().upper()
    urgent = any(w in t for w in ["hack", "stolen", "urgent", "immediately", "scam"]) or (amount or 0) >= 5000
    urgency = "High" if urgent else ("Medium" if (amount or 0) >= 1000 or dtype == "Cheque bounce" else "Low")
    return dict(dispute_type=dtype, urgency=urgency, amount=amount, date=date, channel=ch, account=account,
                keyword_hits={k: v for k, v in scores.items() if v})


# ---------------------------------------------------------------- Agent 2
def agent2(a1):
    rows = sorted((r for r in DB if r["account"] == a1["account"]), key=lambda r: r["dt"])
    if not rows:
        return dict(found=False, flags=[("risk", "Account not found in bank records")])
    c = [r for r in rows if r["type"] in DEBIT]
    if a1["amount"]: c = [r for r in c if abs(r["amount"] - a1["amount"]) < 0.5]
    day = datetime.strptime(a1["date"], "%Y-%m-%d").date() if a1["date"] else None
    if day: c = [r for r in c if abs((r["dt"].date() - day).days) <= 1]
    if not c:
        return dict(found=False, flags=[("risk", "No matching debit found for the stated amount and date")])
    t = min(c, key=lambda r: (abs((r["dt"].date() - day).days) if day else 0, r["dt"]))
    flags = []
    dups = [r for r in rows if r is not t and r["type"] == t["type"] and r["amount"] == t["amount"]
            and r["counterparty"] == t["counterparty"] and abs((r["dt"] - t["dt"]).total_seconds()) <= 600]
    if dups: flags.append(("risk", f"Duplicate: {len(dups)} identical debit within 10 minutes ({dups[0]['txn_id']})"))
    exp = t["old_balance"] if t["status"] == "RETURNED_UNPAID" else (t["old_balance"] - t["amount"] if t["type"] in DEBIT else t["old_balance"] + t["amount"])
    if abs(exp - t["new_balance"]) > 0.01: flags.append(("risk", "Balance mismatch between old and new balance"))
    if t["status"] not in ("OK", "RETURNED_UNPAID"): flags.append(("risk", f"Bank status exception: {t['status']}"))
    if t["dt"].hour < 6: flags.append(("warn", f"Unusual hour ({t['dt'].strftime('%H:%M')})"))
    if not flags: flags.append(("ok", "Transaction found, balances consistent, no duplicates"))
    i = rows.index(t)
    return dict(found=True, txn={k: v for k, v in t.items() if k != "dt"}, duplicates=[d["txn_id"] for d in dups],
                flags=flags, history=[{k: v for k, v in r.items() if k != "dt"} for r in rows[max(0, i - 3): i + 4]])


# ---------------------------------------------------------------- Agent 3
def agent3(a2):
    if not a2["found"]:
        return dict(bounce=False, low_balance=False, fee_consistent=False, cheque=None, level="warn", headline="Skipped: no verified transaction")
    t = a2["txn"]
    bounce = t["status"] == "RETURNED_UNPAID" or (t["type"] == "CHEQUE" and t["amount"] > t["old_balance"])
    fee_ok = t["type"] == "FEE" and t["old_balance"] < 50
    out = dict(bounce=bounce, low_balance=t["old_balance"] < 50, fee_consistent=fee_ok, cheque=None)
    if t["type"] == "CHEQUE":
        out["cheque"] = dict(cheque_no=t["cheque_no"], payee=t["payee"], bank=t["bank"], amount=t["amount"], source="simulated OCR (Amazon Textract in production)")
    if bounce:
        out.update(level="risk", headline=f"Probable bounce: £{t['amount']:,.2f} exceeded available balance £{t['old_balance']:,.2f}")
    elif fee_ok:
        out.update(level="warn", headline=f"Fee applied when balance was only £{t['old_balance']:,.2f} (policy: under £50)")
    else:
        out.update(level="ok", headline="Balance was sufficient; no bounce or low-balance condition")
    return out


# ---------------------------------------------------------------- Agent 4
def agent4(a1, a2):
    if not a2["found"]:
        return dict(score=0, level="warn", factors=[], headline="Skipped: no verified transaction")
    t = a2["txn"]
    prior = [r for r in DB if r["account"] == t["account"] and r["dt"] < datetime.strptime(t["timestamp"], "%Y-%m-%d %H:%M") and r["type"] in DEBIT]
    med = statistics.median([r["amount"] for r in prior]) if prior else 0
    known = {r["counterparty"] for r in prior}
    txt = " ".join(a1.get("keyword_hits", {}).keys()).lower()
    f = []
    if med and t["amount"] >= 5 * med: f.append((f"Amount is {t['amount'] / med:.0f}x the account's median debit (£{med:,.0f})", 25))
    if int(t["timestamp"][11:13]) < 6: f.append(("Made between 00:00 and 06:00", 20))
    if t["counterparty"] and t["counterparty"] not in known and t["type"] in ("TRANSFER", "CHEQUE"): f.append(("First payment to this payee", 20))
    if t["channel"] == "Online": f.append(("Online channel", 10))
    if t["old_balance"] and t["amount"] >= 0.9 * t["old_balance"] and t["status"] != "RETURNED_UNPAID": f.append(("Drained over 90% of the balance", 15))
    if "fraud" in txt: f.append(("Customer reports unauthorised activity", 10))
    s = min(100, sum(p for _, p in f))
    lvl = "risk" if s >= 65 else "warn" if s >= 35 else "ok"
    return dict(score=s, level=lvl, factors=f, headline=f"Fraud score {s}/100 ({'high' if lvl == 'risk' else 'medium' if lvl == 'warn' else 'low'})")


# ---------------------------------------------------------------- Agent 5
def agent5(a2):
    if not a2["found"]:
        return dict(score=0, level="warn", signals=[], headline="Skipped: no verified transaction")
    t = a2["txn"]; t0 = datetime.strptime(t["timestamp"], "%Y-%m-%d %H:%M")
    near = [r for r in DB if r["account"] == t["account"] and abs((r["dt"] - t0).days) <= 7]
    sig, s = [], 0
    st = [r for r in near if r["type"] == "TRANSFER" and 8000 <= r["amount"] < 10000]
    if len(st) >= 3: sig.append(f"Structuring: {len(st)} transfers of £8,000-£9,999 within 7 days"); s += 50
    fan = {r["counterparty"] for r in near if r["type"] == "TRANSFER" and r["amount"] >= 5000}
    if len(fan) >= 4: sig.append(f"Fan-out: large transfers to {len(fan)} different recipients"); s += 30
    cr = [r for r in near if r["type"] in ("DEPOSIT", "CASH_IN") and r["amount"] >= 5000 and 0 <= (t0 - r["dt"]).total_seconds() <= 172800]
    if cr and t["amount"] >= 0.9 * max(r["amount"] for r in cr): sig.append("Rapid in-and-out: large credit moved on within 48 hours"); s += 25
    lvl = "risk" if s >= 50 else "warn" if s >= 25 else "ok"
    return dict(score=s, level=lvl, signals=sig or ["No suspicious pattern detected"],
                headline="AML flag raised for compliance review" if lvl == "risk" else "Possible pattern, monitor" if lvl == "warn" else "No AML concern")


# ---------------------------------------------------------------- Recommendation (advice only)
def recommend(c):
    a2, a3, a4, a5 = c["a2"], c["a3"], c["a4"], c["a5"]
    if a5["level"] == "risk": return "Refer for AML review", ["; ".join(a5["signals"])]
    if a4["level"] == "risk": return "Escalate to fraud team", [a4["headline"]] + [f"{n} (+{p})" for n, p in a4["factors"][:3]]
    if not a2["found"]: return "Reject dispute", ["No matching transaction in bank records, ask customer for more detail"]
    if a3["bounce"] or a3["fee_consistent"]: return "Reject dispute", [a3["headline"], "Bank action matches records and policy"]
    if a2["duplicates"] or any(l == "risk" for l, _ in a2["flags"]): return "Approve refund", [x for l, x in a2["flags"] if l == "risk"]
    if a4["level"] == "warn": return "Escalate to fraud team", [a4["headline"]]
    return "Reject dispute", ["No discrepancy found between ticket and bank records"]


def run_pipeline(text, account_hint=""):
    c = {"a1": agent1(text, account_hint)}
    c["a2"] = agent2(c["a1"]); c["a3"] = agent3(c["a2"])
    c["a4"] = agent4(c["a1"], c["a2"]); c["a5"] = agent5(c["a2"])
    c["suggested"], c["reasons"] = recommend(c)
    return c
