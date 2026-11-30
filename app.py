"""DisputeIQ web app. Run:  python app.py   then open http://127.0.0.1:5000"""
import json, os, sqlite3
from datetime import datetime
from flask import Flask, g, redirect, render_template, request, url_for, abort
import agents
from data_gen import generate

BASE = os.path.dirname(os.path.abspath(__file__))
CSV, DBFILE = os.path.join(BASE, "data", "transactions.csv"), os.path.join(BASE, "disputeiq.db")
app = Flask(__name__)

SAMPLES = [
    ("Duplicate ATM debit", "I was charged twice for withdrawing £200 at the ATM on 2026-10-14. Account ACC1001.", ""),
    ("Bounced cheque", "My cheque for £1500 bounced on 2026-10-15 and I was charged a fee. ACC1002", ""),
    ("Unrecognised transfer", "I don't recognise an online transfer of £4800 on 2026-10-16. I think my account was hacked! Urgent. ACC1003", ""),
    ("Transfer I did not authorise", "I did not authorise a £9500 transfer on 13 Oct 2026, please refund me. ACC1004", ""),
    ("Fee dispute", "I was charged a £35 fee on 2026-10-17 but I had enough money in my account. ACC1005", ""),
    ("ATM gave no cash", "The ATM did not give me my cash but my account was debited £300 on 2026-10-18. ACC1006", ""),
]


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DBFILE); g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_):
    d = g.pop("db", None)
    if d: d.close()


def init():
    if not os.path.exists(CSV): generate(CSV)
    agents.load_data(CSV)
    con = sqlite3.connect(DBFILE)
    con.executescript("""CREATE TABLE IF NOT EXISTS cases(id INTEGER PRIMARY KEY, created TEXT, customer TEXT, ticket TEXT,
        data TEXT, status TEXT DEFAULT 'Open', final TEXT, officer TEXT, note TEXT, decided TEXT);
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, ts TEXT, case_id INT, actor TEXT, action TEXT, detail TEXT);""")
    if not con.execute("SELECT COUNT(*) FROM cases").fetchone()[0]:
        for i, (_, text, _h) in enumerate(SAMPLES):
            create_case(con, f"Demo customer {i + 1}", text, "")
    con.commit(); con.close()


def now(): return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def create_case(con, customer, text, hint):
    data = agents.run_pipeline(text, hint)
    cur = con.execute("INSERT INTO cases(created,customer,ticket,data) VALUES(?,?,?,?)", (now(), customer, text, json.dumps(data)))
    con.execute("INSERT INTO audit(ts,case_id,actor,action,detail) VALUES(?,?,?,?,?)",
                (now(), cur.lastrowid, "System", "Case file built", f"5 agents ran; suggested: {data['suggested']}"))
    return cur.lastrowid


@app.template_filter("money")
def money(v): return f"£{v:,.2f}" if v is not None else "n/a"


@app.route("/")
def dashboard():
    flt = request.args.get("status", "all")
    rows = db().execute("SELECT * FROM cases ORDER BY id DESC").fetchall()
    cases = [dict(r, d=json.loads(r["data"])) for r in rows]
    decided = [c for c in cases if c["final"]]
    agree = round(100 * sum(c["final"] == c["d"]["suggested"] for c in decided) / len(decided)) if decided else None
    types = {}
    for c in cases: types[c["d"]["a1"]["dispute_type"]] = types.get(c["d"]["a1"]["dispute_type"], 0) + 1
    shown = [c for c in cases if flt == "all" or c["status"].lower() == flt]
    return render_template("dashboard.html", cases=shown, flt=flt, total=len(cases), open_n=len(cases) - len(decided),
                           decided_n=len(decided), agree=agree, types=sorted(types.items(), key=lambda x: -x[1]),
                           high=sum(c["d"]["a1"]["urgency"] == "High" and not c["final"] for c in cases))


@app.route("/new", methods=["GET", "POST"])
def new():
    if request.method == "POST":
        text = request.form.get("ticket", "").strip()
        if len(text) < 15:
            return render_template("new.html", samples=SAMPLES, error="Describe the problem in at least a sentence so the agents can read it.", text=text)
        con = sqlite3.connect(DBFILE)
        cid = create_case(con, request.form.get("customer", "").strip() or "Walk-in customer", text, request.form.get("account", ""))
        con.commit(); con.close()
        return redirect(url_for("case", cid=cid))
    return render_template("new.html", samples=SAMPLES, error=None, text="")


@app.route("/case/<int:cid>")
def case(cid):
    r = db().execute("SELECT * FROM cases WHERE id=?", (cid,)).fetchone() or abort(404)
    logs = db().execute("SELECT * FROM audit WHERE case_id=? ORDER BY id", (cid,)).fetchall()
    return render_template("case.html", c=dict(r), d=json.loads(r["data"]), logs=logs, outcomes=agents.OUTCOMES)


@app.post("/case/<int:cid>/decide")
def decide(cid):
    r = db().execute("SELECT * FROM cases WHERE id=?", (cid,)).fetchone() or abort(404)
    final, officer = request.form.get("final"), request.form.get("officer", "").strip() or "Officer"
    if r["final"] or final not in agents.OUTCOMES: abort(400)
    d = json.loads(r["data"]); note = request.form.get("note", "").strip()
    db().execute("UPDATE cases SET status='Decided', final=?, officer=?, note=?, decided=? WHERE id=?", (final, officer, note, now(), cid))
    tag = "accepted the agents' suggestion" if final == d["suggested"] else f"overrode suggestion ({d['suggested']})"
    db().execute("INSERT INTO audit(ts,case_id,actor,action,detail) VALUES(?,?,?,?,?)", (now(), cid, officer, f"Decision: {final}", f"{tag}. Note: {note or 'none'}"))
    db().commit()
    return redirect(url_for("case", cid=cid))


@app.route("/audit")
def audit():
    logs = db().execute("SELECT * FROM audit ORDER BY id DESC").fetchall()
    return render_template("audit.html", logs=logs)


init()
if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)), debug=False)
