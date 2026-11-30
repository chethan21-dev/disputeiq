"""Run:  python tests.py   (checks every agent against the six demo scenarios)"""
import agents
from app import SAMPLES
EXPECTED = ["Approve refund", "Reject dispute", "Escalate to fraud team", "Refer for AML review", "Reject dispute", "Approve refund"]
ok = True
for (name, text, _), want in zip(SAMPLES, EXPECTED):
    got = agents.run_pipeline(text)["suggested"]
    ok &= got == want
    print(("PASS" if got == want else "FAIL"), f"{name:32s} -> {got}")
print("\nAll tests passed." if ok else "\nSome tests failed.")
raise SystemExit(0 if ok else 1)
