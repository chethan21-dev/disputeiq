"""Generates a small synthetic bank dataset (PaySim / Berka style columns).
Swap in real PaySim or Berka rows later by writing a CSV with the same columns."""
import csv, os, random
from datetime import datetime, timedelta

DEBIT = {"CASH_OUT", "TRANSFER", "PAYMENT", "CHEQUE", "FEE"}
FIELDS = ["txn_id", "timestamp", "account", "type", "amount", "old_balance", "new_balance",
          "counterparty", "channel", "status", "cheque_no", "payee", "bank"]


def generate(path):
    rnd = random.Random(7)
    rows, bal, n = [], {}, [0]

    def add(acc, ts, typ, amt, cp="", ch="Online", st="OK", chq="", payee="", bank=""):
        old = bal.get(acc, 0.0)
        new = old if st == "RETURNED_UNPAID" else (old - amt if typ in DEBIT else old + amt)
        bal[acc] = new
        n[0] += 1
        rows.append(dict(txn_id=f"T{n[0]:05d}", timestamp=ts.strftime("%Y-%m-%d %H:%M"), account=acc,
                         type=typ, amount=round(amt, 2), old_balance=round(old, 2), new_balance=round(new, 2),
                         counterparty=cp, channel=ch, status=st, cheque_no=chq, payee=payee, bank=bank))

    def setbal(acc, target, ts):
        d = target - bal[acc]
        if d > 0:
            add(acc, ts, "DEPOSIT", d, "PAYROLL", "Branch")
        elif d < 0:
            add(acc, ts, "PAYMENT", -d, "MERCHANT_BULK", "Online")

    D = lambda s: datetime.strptime(s, "%Y-%m-%d %H:%M")
    start = D("2026-08-20 09:00")
    for i in range(1, 31):                                   # baseline history
        acc = f"ACC{1000 + i}"
        add(acc, start, "DEPOSIT", rnd.randint(6000, 20000), "PAYROLL", "Branch")
        payees = [f"PAYEE_{rnd.randint(100, 999)}" for _ in range(3)]
        times = sorted(start + timedelta(days=rnd.randint(1, 48), hours=rnd.randint(0, 11), minutes=rnd.randint(0, 59))
                       for _ in range(28))
        for ts in times:
            k = rnd.random()
            if k < .3: add(acc, ts, "CASH_OUT", rnd.randint(20, 200), "ATM", "ATM")
            elif k < .6: add(acc, ts, "PAYMENT", rnd.randint(10, 180), f"MERCHANT_{rnd.randint(1, 20)}", "Online")
            elif k < .8: add(acc, ts, "TRANSFER", rnd.randint(40, 250), rnd.choice(payees), "Online")
            else: add(acc, ts, "DEPOSIT", rnd.randint(300, 1500), "PAYROLL", "Branch")

    # ---- demo scenarios (each matches one sample ticket) ----
    setbal("ACC1001", 3000, D("2026-10-13 09:00"))                                    # duplicate ATM debit
    add("ACC1001", D("2026-10-14 10:02"), "CASH_OUT", 200, "ATM", "ATM")
    add("ACC1001", D("2026-10-14 10:03"), "CASH_OUT", 200, "ATM", "ATM")
    setbal("ACC1002", 420, D("2026-10-14 09:00"))                                     # cheque bounce
    add("ACC1002", D("2026-10-15 11:30"), "CHEQUE", 1500, "A. Patel Builders", "Cheque", "RETURNED_UNPAID",
        "004471", "A. Patel Builders", "Barclays")
    add("ACC1002", D("2026-10-15 11:31"), "FEE", 25, "RETURNED_CHEQUE_FEE", "Branch")
    setbal("ACC1003", 5000, D("2026-10-15 12:00"))                                    # account takeover
    add("ACC1003", D("2026-10-16 03:12"), "TRANSFER", 4800, "NEWPAYEE_8841", "Online")
    setbal("ACC1004", 60000, D("2026-10-09 10:00"))                                   # structuring
    for d in range(10, 15):
        add("ACC1004", D(f"2026-10-{d} 14:00"), "TRANSFER", 9500, f"DEST_{chr(64 + d - 9)}", "Online")
    setbal("ACC1005", 12, D("2026-10-16 09:00"))                                      # low-balance fee
    add("ACC1005", D("2026-10-17 08:00"), "FEE", 35, "LOW_BAL_FEE", "Branch")
    setbal("ACC1006", 1500, D("2026-10-17 10:00"))                                    # ATM did not dispense
    add("ACC1006", D("2026-10-18 16:45"), "CASH_OUT", 300, "ATM", "ATM", "DEBITED_NOT_DISPENSED")

    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(rows)
    return len(rows)


if __name__ == "__main__":
    print(generate("data/transactions.csv"), "rows written")
