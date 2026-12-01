"""Цифровая система управления складскими запасами (Flask + SQLite)."""
import csv
import io
import os
import sqlite3
from datetime import datetime, timedelta
from functools import wraps

from flask import (Flask, Response, flash, g, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'storekeeper'))
);
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sku TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'Без категории',
    unit TEXT NOT NULL DEFAULT 'шт',
    price REAL NOT NULL CHECK (price >= 0),
    quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    min_stock INTEGER NOT NULL DEFAULT 0 CHECK (min_stock >= 0)
);
CREATE TABLE IF NOT EXISTS movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id),
    type TEXT NOT NULL CHECK (type IN ('in', 'out')),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    comment TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
"""

DEMO_PRODUCTS = [
    ("A-001", "Ноутбук Lenovo IdeaPad", "Электроника", "шт", 285000, 12, 5),
    ("A-002", "Мышь беспроводная", "Электроника", "шт", 6500, 40, 15),
    ("A-003", "Монитор 24\"", "Электроника", "шт", 78000, 4, 6),
    ("B-001", "Бумага А4 (пачка 500 л.)", "Канцелярия", "пач", 2300, 120, 50),
    ("B-002", "Ручка шариковая", "Канцелярия", "шт", 120, 300, 100),
    ("C-001", "Стул офисный", "Мебель", "шт", 32000, 8, 3),
    ("C-002", "Стол письменный", "Мебель", "шт", 54000, 2, 3),
]


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-change-me"),
        DATABASE=os.path.join(BASE_DIR, "warehouse.db"),
    )
    if test_config:
        app.config.update(test_config)

    # ---------- работа с БД ----------
    def get_db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def init_db():
        db = sqlite3.connect(app.config["DATABASE"])
        db.executescript(SCHEMA)
        if db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            db.executemany(
                "INSERT INTO users (username, password_hash, role) VALUES (?,?,?)",
                [("admin", generate_password_hash("admin123"), "admin"),
                 ("store", generate_password_hash("store123"), "storekeeper")])
            db.executemany(
                "INSERT INTO products (sku,name,category,unit,price,quantity,min_stock) "
                "VALUES (?,?,?,?,?,?,?)", DEMO_PRODUCTS)
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            db.executemany(
                "INSERT INTO movements (product_id,user_id,type,quantity,comment,created_at) "
                "VALUES (?,?,?,?,?,?)",
                [(i + 1, 1, "in", p[5], "Начальный остаток", now)
                 for i, p in enumerate(DEMO_PRODUCTS)])
        db.commit()
        db.close()

    init_db()

    # ---------- авторизация ----------
    def login_required(view):
        @wraps(view)
        def wrapped(*a, **kw):
            if "user_id" not in session:
                return redirect(url_for("login"))
            return view(*a, **kw)
        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*a, **kw):
            if session.get("role") != "admin":
                flash("Недостаточно прав: действие доступно только администратору.", "error")
                return redirect(url_for("products"))
            return view(*a, **kw)
        return login_required(wrapped)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            user = get_db().execute(
                "SELECT * FROM users WHERE username = ?",
                (request.form.get("username", "").strip(),)).fetchone()
            if user and check_password_hash(user["password_hash"],
                                            request.form.get("password", "")):
                session.clear()
                session.update(user_id=user["id"], username=user["username"],
                               role=user["role"])
                return redirect(url_for("products"))
            flash("Неверный логин или пароль.", "error")
        return render_template("login.html")

    @app.route("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    # ---------- товары ----------
    @app.route("/")
    @login_required
    def index():
        return redirect(url_for("products"))

    @app.route("/products")
    @login_required
    def products():
        q = request.args.get("q", "").strip()
        category = request.args.get("category", "")
        low = request.args.get("low") == "1"
        sql, params = "SELECT * FROM products WHERE 1=1", []
        if q:
            sql += " AND (name LIKE ? OR sku LIKE ?)"
            params += [f"%{q}%", f"%{q}%"]
        if category:
            sql += " AND category = ?"
            params.append(category)
        if low:
            sql += " AND quantity <= min_stock"
        sql += " ORDER BY name"
        db = get_db()
        rows = db.execute(sql, params).fetchall()
        cats = [r[0] for r in db.execute(
            "SELECT DISTINCT category FROM products ORDER BY category")]
        return render_template("products.html", products=rows, categories=cats,
                               q=q, category=category, low=low)

    def parse_product_form(form):
        errors = []
        data = {
            "sku": form.get("sku", "").strip(),
            "name": form.get("name", "").strip(),
            "category": form.get("category", "").strip() or "Без категории",
            "unit": form.get("unit", "").strip() or "шт",
        }
        if not data["sku"]:
            errors.append("Укажите артикул.")
        if not data["name"]:
            errors.append("Укажите название.")
        try:
            data["price"] = float(form.get("price", "").replace(",", "."))
            if data["price"] < 0:
                raise ValueError
        except ValueError:
            errors.append("Цена должна быть неотрицательным числом.")
        try:
            data["min_stock"] = int(form.get("min_stock", "0") or 0)
            if data["min_stock"] < 0:
                raise ValueError
        except ValueError:
            errors.append("Минимальный остаток — целое число ≥ 0.")
        return data, errors

    @app.route("/products/new", methods=["GET", "POST"])
    @admin_required
    def product_new():
        if request.method == "POST":
            data, errors = parse_product_form(request.form)
            if not errors:
                try:
                    get_db().execute(
                        "INSERT INTO products (sku,name,category,unit,price,min_stock) "
                        "VALUES (:sku,:name,:category,:unit,:price,:min_stock)", data)
                    get_db().commit()
                    flash("Товар добавлен.", "ok")
                    return redirect(url_for("products"))
                except sqlite3.IntegrityError:
                    errors.append("Товар с таким артикулом уже существует.")
            for e in errors:
                flash(e, "error")
            return render_template("product_form.html", p=request.form, title="Новый товар")
        return render_template("product_form.html", p={}, title="Новый товар")

    @app.route("/products/<int:pid>/edit", methods=["GET", "POST"])
    @admin_required
    def product_edit(pid):
        db = get_db()
        product = db.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
        if not product:
            return "Товар не найден", 404
        if request.method == "POST":
            data, errors = parse_product_form(request.form)
            if not errors:
                try:
                    data["id"] = pid
                    db.execute(
                        "UPDATE products SET sku=:sku,name=:name,category=:category,"
                        "unit=:unit,price=:price,min_stock=:min_stock WHERE id=:id", data)
                    db.commit()
                    flash("Изменения сохранены.", "ok")
                    return redirect(url_for("products"))
                except sqlite3.IntegrityError:
                    errors.append("Товар с таким артикулом уже существует.")
            for e in errors:
                flash(e, "error")
            return render_template("product_form.html", p=request.form,
                                   title="Редактирование товара")
        return render_template("product_form.html", p=product, title="Редактирование товара")

    @app.route("/products/<int:pid>/delete", methods=["POST"])
    @admin_required
    def product_delete(pid):
        db = get_db()
        db.execute("DELETE FROM products WHERE id=?", (pid,))
        db.commit()
        flash("Товар удалён вместе с историей движений.", "ok")
        return redirect(url_for("products"))

    # ---------- движения (приход / списание) ----------
    @app.route("/movements")
    @login_required
    def movements():
        mtype = request.args.get("type", "")
        sql = ("SELECT m.*, p.name, p.sku, p.unit, u.username FROM movements m "
               "JOIN products p ON p.id=m.product_id "
               "LEFT JOIN users u ON u.id=m.user_id WHERE 1=1")
        params = []
        if mtype in ("in", "out"):
            sql += " AND m.type = ?"
            params.append(mtype)
        sql += " ORDER BY m.id DESC LIMIT 200"
        rows = get_db().execute(sql, params).fetchall()
        return render_template("movements.html", rows=rows, mtype=mtype)

    @app.route("/movements/new", methods=["GET", "POST"])
    @login_required
    def movement_new():
        db = get_db()
        products_list = db.execute(
            "SELECT id, sku, name, unit, quantity FROM products ORDER BY name").fetchall()
        if request.method == "POST":
            errors = []
            try:
                pid = int(request.form.get("product_id", ""))
            except ValueError:
                pid = None
            mtype = request.form.get("type")
            try:
                qty = int(request.form.get("quantity", ""))
                if qty <= 0:
                    raise ValueError
            except ValueError:
                qty = None
                errors.append("Количество должно быть целым числом больше нуля.")
            product = db.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone() if pid else None
            if not product:
                errors.append("Выберите товар.")
            if mtype not in ("in", "out"):
                errors.append("Выберите тип операции.")
            if not errors and mtype == "out" and qty > product["quantity"]:
                errors.append(
                    f"Недостаточно товара на складе: доступно {product['quantity']} {product['unit']}.")
            if errors:
                for e in errors:
                    flash(e, "error")
                return render_template("movement_form.html", products=products_list,
                                       f=request.form)
            delta = qty if mtype == "in" else -qty
            db.execute("UPDATE products SET quantity = quantity + ? WHERE id=?", (delta, pid))
            db.execute(
                "INSERT INTO movements (product_id,user_id,type,quantity,comment,created_at) "
                "VALUES (?,?,?,?,?,?)",
                (pid, session["user_id"], mtype, qty,
                 request.form.get("comment", "").strip(),
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
            db.commit()
            flash("Операция проведена.", "ok")
            return redirect(url_for("movements"))
        return render_template("movement_form.html", products=products_list,
                               f={"product_id": request.args.get("product_id", ""),
                                  "type": request.args.get("type", "in")})

    # ---------- отчёты ----------
    def build_report(days):
        db = get_db()
        since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        totals = db.execute(
            "SELECT COUNT(*) n, COALESCE(SUM(quantity),0) qty, "
            "COALESCE(SUM(quantity*price),0) value FROM products").fetchone()
        low = db.execute(
            "SELECT * FROM products WHERE quantity <= min_stock ORDER BY quantity").fetchall()
        by_cat = db.execute(
            "SELECT category, COUNT(*) n, SUM(quantity) qty, SUM(quantity*price) value "
            "FROM products GROUP BY category ORDER BY value DESC").fetchall()
        flow = db.execute(
            "SELECT p.sku, p.name, "
            "COALESCE(SUM(CASE WHEN m.type='in' THEN m.quantity END),0) incoming, "
            "COALESCE(SUM(CASE WHEN m.type='out' THEN m.quantity END),0) outgoing "
            "FROM products p LEFT JOIN movements m ON m.product_id=p.id AND m.created_at>=? "
            "GROUP BY p.id ORDER BY outgoing DESC, p.name", (since,)).fetchall()
        return totals, low, by_cat, flow

    @app.route("/reports")
    @login_required
    def reports():
        days = request.args.get("days", 30, type=int)
        totals, low, by_cat, flow = build_report(days)
        max_val = max([c["value"] or 0 for c in by_cat] + [1])
        return render_template("reports.html", totals=totals, low=low, by_cat=by_cat,
                               flow=flow, days=days, max_val=max_val)

    @app.route("/reports/export.csv")
    @login_required
    def export_csv():
        rows = get_db().execute(
            "SELECT sku, name, category, unit, price, quantity, min_stock, "
            "quantity*price AS value FROM products ORDER BY sku").fetchall()
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["Артикул", "Название", "Категория", "Ед.", "Цена",
                    "Остаток", "Мин. остаток", "Стоимость"])
        for r in rows:
            w.writerow(list(r))
        return Response("﻿" + buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=stock.csv"})

    @app.template_filter("money")
    def money(v):
        return f"{v or 0:,.0f}".replace(",", " ") + " ₸"

    return app


if __name__ == "__main__":
    create_app().run(debug=True)
