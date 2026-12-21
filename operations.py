from datetime import date, datetime, timedelta
from decimal import Decimal
import re


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def day(offset=0):
    return (date.today() + timedelta(days=offset)).isoformat()


def now():
    return datetime.now().isoformat(" ", timespec="seconds")


def seed(db):
    if db.execute("SELECT 1 FROM items").fetchone():
        return
    db.executemany(
        "INSERT INTO items VALUES(?,?,?,?,?)",
        [
            ("CA-10", "Café molido 500 g", 12900, 18000, "FEFO"),
            ("TE-12", "Té verde 24 sobres", 6200, 12600, "FEFO"),
            ("AC-22", "Aceite de oliva 500 ml", 16800, 3200, "FEFO"),
            ("TZ-04", "Taza de cerámica", 4900, 5200, "PEPS"),
            ("FI-20", "Filtro de papel", 2100, 6000, "PEPS"),
            ("CJ-02", "Caja de envío", 850, 7200, "PEPS"),
        ],
    )
    db.executemany(
        "INSERT INTO stock VALUES(?,?,?,?,?,?,0)",
        [
            ("L-701", "CA-10", "A-01", day(-36), day(110), 480),
            ("L-702", "CA-10", "A-02", day(-12), day(18), 120),
            ("L-703", "TE-12", "A-03", day(-29), day(90), 300),
            ("L-704", "AC-22", "B-01", day(-51), day(160), 210),
            ("L-705", "TZ-04", "B-02", day(-42), None, 155),
            ("L-706", "TZ-04", "B-03", day(-9), None, 230),
            ("L-707", "FI-20", "C-01", day(-20), None, 600),
            ("L-708", "CJ-02", "C-02", day(-7), None, 850),
        ],
    )
    db.executemany(
        "INSERT INTO orders VALUES(?,?,?,?,?,?,?)",
        [
            ("P-320", "TZ-04", 100, day(-4), 100, day(-4), 100),
            ("P-321", "FI-20", 200, day(-2), 200, day(-3), 200),
            ("P-322", "TE-12", 80, day(-2), 80, day(-1), 80),
            ("P-323", "CA-10", 150, day(), 0, None, None),
            ("P-324", "TZ-04", 180, day(1), 0, None, None),
        ],
    )
    db.execute(
        "INSERT INTO yard VALUES(NULL,'MX-402',2,'Ruta Centro',?,NULL)", (now(),)
    )
    db.execute(
        "INSERT INTO issues VALUES(NULL,?,?,?,NULL,NULL)",
        ("Ajustar ventana de entrega del pedido P-322", "Tráfico", day(1)),
    )
    db.executemany(
        "INSERT INTO counts VALUES(NULL,?,?,?,?,?,?,?)",
        [
            ("L-703", 300, 300, 0, "Exacto", "Turno A", day(-1)),
            ("L-704", 210, 210, 0, "Exacto", "Turno A", day(-1)),
            ("L-705", 155, 153, 0, "Revisión", "Turno B", day()),
        ],
    )


def abc(db):
    items = [
        dict(r)
        for r in db.execute(
            "SELECT *, cents*annual AS value FROM items ORDER BY value DESC,sku"
        )
    ]
    total = sum(i["value"] for i in items)
    prior = 0
    for i in items:
        i["grade"] = (
            "A" if prior < total * 0.8 else "B" if prior < total * 0.95 else "C"
        )
        i["share"] = round(100 * i["value"] / total, 1) if total else 0
        prior += i["value"]
    return items


def indicators(db):
    def one(sql, params=()):
        return db.execute(sql, params).fetchone()[0] or 0

    due = " FROM orders WHERE due<? OR delivered IS NOT NULL"
    total = one("SELECT count(*)" + due, (day(),))
    good = one("SELECT sum(delivered<=due AND accepted=demand)" + due, (day(),))
    n = one("SELECT count(*) FROM counts")
    same = one("SELECT count(*) FROM counts WHERE expected=actual")
    return dict(
        total=total,
        good=good,
        n=n,
        same=same,
        loss=one("SELECT sum(loss) FROM events"),
        units=one("SELECT sum(qty) FROM stock"),
        pending=one("SELECT count(*) FROM counts WHERE state='Revisión'"),
        open_cases=one("SELECT count(*) FROM issues WHERE closed IS NULL"),
    )


def allocate(db, sku, qty):
    rows = db.execute(
        """SELECT * FROM stock JOIN items USING(sku)
        WHERE sku=? AND qty>0 AND (expiry IS NULL OR expiry>=?)
        ORDER BY CASE WHEN policy='FEFO' THEN expiry END,received,lot""",
        (sku, day()),
    )
    result = []
    for r in rows:
        take = min(r["qty"], qty)
        result.append((r["lot"], take))
        qty -= take
        if not qty:
            break
    require(qty == 0, "Existencias vigentes insuficientes. No se descontaron piezas.")
    return result


def execute(db, actor, role, action, data):
    def val(k):
        s = data.get(k, "").strip()
        require(0 < len(s) <= 250, "Completa los campos con máximo 250 caracteres.")
        return s

    def code(k):
        s = val(k).upper()
        require(
            re.fullmatch("[A-Z0-9-]{1,20}", s),
            "Usa letras, números o guiones, hasta 20 caracteres.",
        )
        return s

    def num(k, low=1, high=1000000):
        s = val(k)
        require(
            s.isascii() and s.isdigit() and low <= int(s) <= high,
            "Cantidad fuera de rango.",
        )
        return int(s)

    def iso(k):
        return date.fromisoformat(val(k)).isoformat()

    def fetch(sql, args):
        r = db.execute(sql, args).fetchone()
        require(r, "El registro ya cambió o no existe. Actualiza la vista.")
        return r

    def log(kind, detail, units=0, loss=0):
        db.execute(
            "INSERT INTO events VALUES(NULL,?,?,?,?,?,?)",
            (now(), actor, kind, detail, units, loss),
        )

    def change(lot, delta):
        db.execute("UPDATE stock SET qty=qty+?, rev=rev+1 WHERE lot=?", (delta, lot))
        db.execute(
            "UPDATE counts SET state='Recontar' WHERE lot=? AND state='Revisión'",
            (lot,),
        )

    if action in ("approve", "loss", "close", "item", "user"):
        require(role == "Jefatura", "Solo jefatura puede autorizar esta operación.")
    if action == "item":
        sku = code("sku")
        policy = val("policy")
        require(policy in ("PEPS", "FEFO"), "Selecciona una política de salida.")
        require(
            re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,2})?", val("price")),
            "Revisa el costo unitario.",
        )
        cents = int(Decimal(val("price")) * 100)
        require(cents > 0, "El costo debe ser positivo.")
        db.execute(
            "INSERT INTO items VALUES(?,?,?,?,?)",
            (sku, val("name"), cents, num("annual", 0), policy),
        )
        log("Alta de producto", sku)
    elif action == "receive":
        sku, lot, qty = code("sku"), code("lot"), num("qty")
        item = fetch("SELECT * FROM items WHERE sku=?", (sku,))
        expiry = iso("expiry") if data.get("expiry") else None
        require(expiry or item["policy"] == "PEPS", "FEFO requiere caducidad.")
        require(not expiry or expiry >= day(), "El lote ya caducó.")
        db.execute(
            "INSERT INTO stock VALUES(?,?,?,?,?,?,0)",
            (lot, sku, code("bin"), day(), expiry, qty),
        )
        log("Entrada", sku + " / " + lot, qty)
    elif action == "count":
        lot, qty = code("lot"), num("qty", 0)
        r = fetch("SELECT * FROM stock WHERE lot=?", (lot,))
        require(r["rev"] == num("rev", 0), "Hubo movimientos. Repite el conteo.")
        db.execute(
            "UPDATE counts SET state='Recontado' WHERE lot=? AND state IN ('Revisión','Recontar')",
            (lot,),
        )
        state = "Exacto" if qty == r["qty"] else "Revisión"
        db.execute(
            "INSERT INTO counts VALUES(NULL,?,?,?,?,?,?,?)",
            (lot, r["qty"], qty, r["rev"], state, actor, day()),
        )
        log("Conteo", f"{lot} · físico {qty} / sistema {r['qty']}")
    elif action == "approve":
        r = fetch(
            """SELECT c.* FROM counts c JOIN stock s USING(lot)
          WHERE c.id=? AND c.rev=s.rev AND c.state='Revisión'""",
            (num("id"),),
        )
        db.execute("UPDATE counts SET state='Ajustado' WHERE id=?", (r["id"],))
        delta = r["actual"] - r["expected"]
        change(r["lot"], delta)
        log("Ajuste", r["lot"] + " · " + val("reason"), delta)
    elif action == "loss":
        lot, qty = code("lot"), num("qty")
        r = fetch("SELECT * FROM stock JOIN items USING(sku) WHERE lot=?", (lot,))
        require(qty <= r["qty"], "Merma mayor que el saldo.")
        change(lot, -qty)
        log("Merma", lot + " · " + val("reason"), -qty, qty * r["cents"])
    elif action == "order":
        folio = code("folio")
        db.execute(
            "INSERT INTO orders(folio,sku,demand,due) VALUES(?,?,?,?)",
            (folio, code("sku"), num("qty"), iso("due")),
        )
        log("Pedido", folio)
    elif action == "ship":
        folio = code("folio")
        r = fetch("SELECT * FROM orders WHERE folio=? AND sent=0", (folio,))
        for lot, qty in allocate(db, r["sku"], r["demand"]):
            change(lot, -qty)
            log("Salida", folio + " / " + lot, -qty)
        db.execute("UPDATE orders SET sent=demand WHERE folio=?", (folio,))
    elif action == "deliver":
        folio = code("folio")
        r = fetch(
            "SELECT * FROM orders WHERE folio=? AND sent>0 AND delivered IS NULL",
            (folio,),
        )
        accepted = num("qty", 0, r["sent"])
        db.execute(
            "UPDATE orders SET delivered=?,accepted=? WHERE folio=?",
            (day(), accepted, folio),
        )
        if accepted < r["sent"]:
            db.execute(
                "INSERT INTO issues VALUES(NULL,?,?,?,NULL,NULL)",
                ("Entrega incompleta " + folio, "Tráfico", day(1)),
            )
        log("Entrega", f"{folio} · {accepted} aceptadas")
    elif action == "in":
        plate = code("plate")
        db.execute(
            "INSERT INTO yard VALUES(NULL,?,?,?,?,NULL)",
            (plate, num("dock", 1, 6), val("carrier"), now()),
        )
        log("Ingreso a patio", plate)
    elif action == "out":
        r = fetch("SELECT * FROM yard WHERE id=? AND departure IS NULL", (num("id"),))
        db.execute("UPDATE yard SET departure=? WHERE id=?", (now(), r["id"]))
        log("Salida de patio", r["plate"])
    elif action == "issue":
        db.execute(
            "INSERT INTO issues VALUES(NULL,?,?,?,NULL,NULL)",
            (val("problem"), val("owner"), iso("due")),
        )
        log("Incidencia", val("problem"))
    elif action == "close":
        r = fetch("SELECT * FROM issues WHERE id=? AND closed IS NULL", (num("id"),))
        db.execute(
            "UPDATE issues SET correction=?,closed=? WHERE id=?",
            (val("correction"), now(), r["id"]),
        )
        log("Cierre", str(r["id"]) + " · " + val("correction"))
    else:
        raise ValueError("Acción desconocida.")
