import tempfile
import unittest
from pathlib import Path
from app import create_app, connect
from operations import allocate, abc, indicators, execute, seed, day


class Operations(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.db.executescript(Path("schema.sql").read_text(encoding="utf-8"))
        seed(self.db)
        self.db.commit()
        self.addCleanup(self.db.close)

    def act(self, action, **params):
        with self.db:
            execute(self.db, "test", "Jefatura", action, params)

    def test_fefo(self):
        self.assertEqual(
            allocate(self.db, "CA-10", 150), [("L-702", 120), ("L-701", 30)]
        )

    def test_peps(self):
        self.assertEqual(
            allocate(self.db, "TZ-04", 180), [("L-705", 155), ("L-706", 25)]
        )

    def test_expired(self):
        self.db.execute("UPDATE stock SET expiry=? WHERE lot='L-702'", (day(-1),))
        self.assertEqual(allocate(self.db, "CA-10", 20), [("L-701", 20)])

    def test_abc(self):
        self.assertEqual([i["grade"] for i in abc(self.db)], list("AAABCC"))

    def test_old_count(self):
        self.act("ship", folio="P-324")
        with self.assertRaises(ValueError):
            self.act("approve", id="3", reason="Revisión")

    def test_adjust(self):
        start = indicators(self.db)["units"]
        self.act("approve", id="3", reason="Diferencia verificada")
        self.assertEqual(indicators(self.db)["units"], start - 2)
        with self.assertRaises(ValueError):
            self.act("approve", id="3", reason="Duplicado")

    def test_loss(self):
        self.act("loss", lot="L-701", qty="3", reason="Rotura")
        self.assertEqual(indicators(self.db)["loss"], 38700)
        with self.assertRaises(ValueError):
            self.act("loss", lot="L-701", qty="900", reason="Rotura")

    def test_otif(self):
        self.act("ship", folio="P-323")
        self.act("deliver", folio="P-323", qty="150")
        m = indicators(self.db)
        self.assertEqual((m["good"], m["total"]), (3, 4))

    def test_incomplete(self):
        self.act("ship", folio="P-323")
        self.act("deliver", folio="P-323", qty="140")
        self.assertEqual(indicators(self.db)["open_cases"], 2)
        self.assertEqual(indicators(self.db)["good"], 2)

    def test_overdue(self):
        self.act("order", sku="CA-10", folio="OLD", qty="30", due=day(-1))
        self.assertEqual(indicators(self.db)["total"], 4)

    def test_no_partial_shipment(self):
        self.act("order", sku="CA-10", folio="BIG", qty="9999", due=day())
        before = indicators(self.db)
        with self.assertRaises(ValueError):
            self.act("ship", folio="BIG")
        self.assertEqual(before, indicators(self.db))

    def test_count(self):
        self.act("count", lot="L-701", qty="480", rev="0")
        m = indicators(self.db)
        self.assertEqual((m["same"], m["n"]), (3, 4))

    def test_close(self):
        self.act("close", id="1", correction="Se confirmó cita con el cliente")
        self.assertEqual(indicators(self.db)["open_cases"], 0)


class Web(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = create_app(Path(tmp.name) / "test.sqlite")
        self.app.testing = True
        self.c = self.app.test_client()
        self.c.get("/login")
        self.post("/login", name="admin", password="x" * 16, load="on")
        self.c.get("/")

    def post(self, url, **data):
        with self.c.session_transaction() as session:
            data["token"] = session["token"]
        return self.c.post(url, data=data, follow_redirects=True)

    def test_csrf(self):
        self.assertEqual(self.c.post("/do/out", data={"id": "1"}).status_code, 400)

    def test_dock(self):
        r = self.post("/do/in", plate="MX-5", dock="2", carrier="Sur")
        self.assertIn(b"duplicado", r.data)
        self.post("/do/out", id="1")
        self.assertNotIn(
            b"duplicado",
            self.post("/do/in", plate="MX-5", dock="2", carrier="Sur").data,
        )

    def test_role(self):
        self.post("/do/user", name="op", password="y" * 16, role="Operación")
        self.post("/logout")
        self.assertEqual(self.c.get("/1").status_code, 302)
        self.post("/login", name="op", password="y" * 16)
        self.assertEqual(self.c.get("/7").status_code, 403)
        self.assertIn(
            b"Solo jefatura",
            self.post("/do/loss", lot="L-701", qty="1", reason="Daño").data,
        )

    def test_barcode(self):
        self.assertIn(b"<svg", self.c.get("/barcode/L-701.svg").data)
        self.assertEqual(self.c.get("/barcode/UNKNOWN.svg").status_code, 404)

    def test_pages(self):
        for i in range(8):
            self.assertEqual(self.c.get("/" + str(i)).status_code, 200)
