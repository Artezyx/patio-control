from pathlib import Path
from datetime import timedelta
import csv
import io
import os
import secrets
import sqlite3
import barcode
from flask import (
    Flask,
    request,
    session,
    redirect,
    render_template,
    g,
    abort,
    flash,
    Response,
)
from werkzeug.security import generate_password_hash, check_password_hash
from operations import execute, day, now, abc, indicators, require, allocate

ROOT = Path(__file__).resolve().parent
PAGES = [
    "Resumen",
    "Inventario",
    "Conteos",
    "Pedidos",
    "Patio",
    "Incidencias",
    "Bitácora",
    "Usuarios",
]


def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def create_app(path=None):
    app = Flask(__name__)
    folder = ROOT / "instance"
    folder.mkdir(exist_ok=True)
    path = path or folder / "patio.sqlite"
    app.config.update(
        SECRET_KEY=secrets.token_bytes(32),
        SESSION_COOKIE_SAMESITE="Strict",
        SESSION_COOKIE_HTTPONLY=True,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_CONTENT_LENGTH=32768,
    )
    app.jinja_env.filters["money"] = lambda cents: f"${cents/100:,.2f}"
    db = connect(path)
    db.executescript((ROOT / "schema.sql").read_text("utf8"))
    db.close()

    @app.before_request
    def before():
        if request.endpoint == "static":
            return
        g.db = connect(path)
        if "token" not in session:
            session["token"] = secrets.token_hex(24)
        if request.method == "POST" and not secrets.compare_digest(
            request.form.get("token", "").encode(), session["token"].encode()
        ):
            abort(400)
        g.user = g.db.execute(
            "SELECT name,role FROM users WHERE name=?", (session.get("user"),)
        ).fetchone()
        g.boss = bool(g.user and g.user["role"] == "Jefatura")
        if not g.user and request.endpoint != "login":
            return redirect("/login")

    @app.teardown_request
    def finish(err):
        if "db" in g:
            g.db.close()

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def add_user(name, password, role):
        require(
            2 <= len(name) <= 32 and 12 <= len(password) <= 128,
            "Usa un usuario de 2 a 32 caracteres y contraseña de 12 a 128.",
        )
        require(role in ("Jefatura", "Operación"), "Selecciona un perfil.")
        g.db.execute(
            "INSERT INTO users VALUES(?,?,?)",
            (name, generate_password_hash(password), role),
        )

    @app.route("/login", methods=["GET", "POST"])
    def login():
        from operations import seed

        if g.user:
            return redirect("/")
        if request.method == "POST":
            g.db.execute("BEGIN IMMEDIATE")
        first = not g.db.execute("SELECT 1 FROM users").fetchone()
        if request.method == "POST":
            name = request.form["name"].strip().lower()
            password = request.form["password"]
            try:
                if first:
                    add_user(name, password, "Jefatura")
                    if request.form.get("load"):
                        seed(g.db)
                else:
                    row = g.db.execute(
                        "SELECT password FROM users WHERE name=?", (name,)
                    ).fetchone()
                    require(
                        row and check_password_hash(row[0], password),
                        "Credenciales incorrectas.",
                    )
                g.db.commit()
                session.clear()
                session.permanent = True
                session["user"] = name
                return redirect("/")
            except ValueError as e:
                g.db.rollback()
                flash(str(e), "error")
        return render_template("login.html", first=first)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect("/login")

    @app.get("/")
    @app.get("/<int:page>")
    def index(page=0):
        if page >= len(PAGES) or (page == 7 and not g.boss):
            abort(403)
        db = g.db
        db.execute("BEGIN")

        def rows(sql):
            return db.execute(sql).fetchall()

        orders = [
            dict(r)
            for r in rows(
                "SELECT * FROM orders ORDER BY delivered IS NOT NULL,due,folio"
            )
        ]
        for r in orders:
            if not r["sent"]:
                try:
                    r["pick"] = " · ".join(
                        f"{lot} × {qty}"
                        for lot, qty in allocate(db, r["sku"], r["demand"])
                    )
                except ValueError:
                    r["pick"] = "Saldo insuficiente"
        return render_template(
            "main.html",
            page=page,
            pages=PAGES,
            day=day(),
            soon=day(30),
            stats=indicators(db),
            items=abc(db),
            orders=orders,
            stock=rows(
                "SELECT * FROM stock JOIN items USING(sku) ORDER BY sku,received,lot"
            ),
            counts=rows("SELECT * FROM counts ORDER BY id DESC"),
            yard=rows("SELECT * FROM yard ORDER BY departure IS NOT NULL,id DESC"),
            issues=rows("SELECT * FROM issues ORDER BY closed IS NOT NULL,due,id DESC"),
            events=rows("SELECT * FROM events ORDER BY id DESC LIMIT 150"),
            users=rows("SELECT name,role FROM users") if g.boss else [],
        )

    @app.post("/do/<action>")
    def post(action):
        page = request.form.get("page", "0")
        if page not in map(str, range(len(PAGES))):
            abort(400)
        try:
            with g.db:
                g.db.execute("BEGIN IMMEDIATE")
                if action == "user":
                    if not g.boss:
                        abort(403)
                    name = request.form["name"].strip().lower()
                    add_user(name, request.form["password"], request.form["role"])
                    g.db.execute(
                        "INSERT INTO events(stamp,operator,kind,detail) VALUES(?,?,?,?)",
                        (now(), g.user["name"], "Alta de cuenta", name),
                    )
                else:
                    execute(g.db, g.user["name"], g.user["role"], action, request.form)
            flash("Registro guardado.", "ok")
        except ValueError as e:
            flash(str(e), "error")
        except sqlite3.IntegrityError:
            flash(
                "Revisa el identificador, la placa o el andén. Puede haber un registro duplicado.",
                "error",
            )
        return redirect("/" + page)

    @app.get("/barcode/<lot>.svg")
    def label(lot):
        if not g.db.execute("SELECT 1 FROM stock WHERE lot=?", (lot,)).fetchone():
            abort(404)
        return Response(
            barcode.get("code128", lot).render(
                {"write_text": False, "module_height": 16, "module_width": 0.53}
            ),
            mimetype="image/svg+xml",
        )

    @app.get("/events.csv")
    def export():
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "ID",
                "Fecha",
                "Responsable",
                "Movimiento",
                "Detalle",
                "Piezas",
                "Merma MXN",
            ]
        )
        for row in g.db.execute("SELECT * FROM events ORDER BY id DESC"):
            values = list(row)
            values[-1] = f'{row["loss"]/100:.2f}'
            writer.writerow(
                [
                    (
                        "'" + v
                        if isinstance(v, str)
                        and v.strip().startswith(("=", "+", "-", "@"))
                        else v
                    )
                    for v in values
                ]
            )
        return Response(
            "\ufeff" + buf.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=movimientos.csv"},
        )

    return app


if __name__ == "__main__":
    from waitress import serve
    from threading import Timer
    import webbrowser

    port = int(os.environ.get("PATIO_PORT", 8765))
    app = create_app()
    url = f"http://127.0.0.1:{port}"
    print("Patio Control ·", url, flush=True)
    Timer(1, lambda: webbrowser.open(url)).start()
    serve(app, host="127.0.0.1", port=port)
