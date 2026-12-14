"""Інформаційна система діяльності автомобільного салону.
Backend: FastAPI + SQLite. Запуск: uvicorn main:app --reload
"""
import hashlib
import secrets
import sqlite3
from datetime import date
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

DB_PATH = "salon.db"
app = FastAPI(title="Автосалон IS", version="1.0")
SESSIONS: dict[str, dict] = {}  # token -> {id, role, name}


# ---------- База даних ----------
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def hash_pw(pw: str) -> str:
    return hashlib.sha256(pw.encode()).hexdigest()


SCHEMA = """
CREATE TABLE IF NOT EXISTS employees(
    id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT NOT NULL,
    login TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('admin','manager')));
CREATE TABLE IF NOT EXISTS cars(
    id INTEGER PRIMARY KEY AUTOINCREMENT, vin TEXT UNIQUE NOT NULL,
    brand TEXT NOT NULL, model TEXT NOT NULL, year INTEGER NOT NULL,
    color TEXT, mileage INTEGER DEFAULT 0, price REAL NOT NULL CHECK(price>0),
    status TEXT NOT NULL DEFAULT 'available'
        CHECK(status IN ('available','reserved','sold')));
CREATE TABLE IF NOT EXISTS clients(
    id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT NOT NULL,
    phone TEXT NOT NULL, email TEXT);
CREATE TABLE IF NOT EXISTS sales(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    car_id INTEGER NOT NULL REFERENCES cars(id),
    client_id INTEGER NOT NULL REFERENCES clients(id),
    employee_id INTEGER NOT NULL REFERENCES employees(id),
    sale_date TEXT NOT NULL, final_price REAL NOT NULL);
CREATE TABLE IF NOT EXISTS test_drives(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    car_id INTEGER NOT NULL REFERENCES cars(id),
    client_id INTEGER NOT NULL REFERENCES clients(id),
    drive_date TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'planned'
        CHECK(status IN ('planned','done','cancelled')));
"""


@app.on_event("startup")
def init():
    conn = db()
    conn.executescript(SCHEMA)
    if not conn.execute("SELECT 1 FROM employees").fetchone():
        conn.executemany(
            "INSERT INTO employees(full_name,login,password_hash,role) VALUES(?,?,?,?)",
            [("Адміністратор", "admin", hash_pw("admin"), "admin"),
             ("Петренко Іван", "manager", hash_pw("manager"), "manager")])
        conn.executemany(
            "INSERT INTO cars(vin,brand,model,year,color,mileage,price) VALUES(?,?,?,?,?,?,?)",
            [("WVWZZZ1KZ6W000001", "Volkswagen", "Golf", 2022, "Сірий", 15000, 21500),
             ("JTDKB20U093000002", "Toyota", "Camry", 2023, "Чорний", 0, 34900),
             ("WBA3A5C50CF000003", "BMW", "320i", 2021, "Білий", 32000, 29900),
             ("TMBJJ7NE3J0000004", "Skoda", "Octavia", 2020, "Синій", 61000, 16800)])
        conn.execute("INSERT INTO clients(full_name,phone,email) VALUES('Коваль Олег','+380501112233','oleg@mail.ua')")
        conn.commit()
    conn.close()


# ---------- Автентифікація ----------
class Login(BaseModel):
    login: str
    password: str


@app.post("/api/login")
def login(data: Login):
    conn = db()
    row = conn.execute("SELECT * FROM employees WHERE login=? AND password_hash=?",
                       (data.login, hash_pw(data.password))).fetchone()
    conn.close()
    if not row:
        raise HTTPException(401, "Невірний логін або пароль")
    token = secrets.token_hex(16)
    SESSIONS[token] = {"id": row["id"], "role": row["role"], "name": row["full_name"]}
    return {"token": token, "role": row["role"], "name": row["full_name"]}


def user(authorization: Optional[str] = Header(None)):
    if not authorization or authorization not in SESSIONS:
        raise HTTPException(401, "Потрібна автентифікація")
    return SESSIONS[authorization]


def admin_only(u=Depends(user)):
    if u["role"] != "admin":
        raise HTTPException(403, "Недостатньо прав")
    return u


# ---------- Автомобілі ----------
class CarIn(BaseModel):
    vin: str
    brand: str
    model: str
    year: int
    color: str = ""
    mileage: int = 0
    price: float


@app.get("/api/cars")
def list_cars(brand: str = "", status: str = "", max_price: float = 0, u=Depends(user)):
    q, p = "SELECT * FROM cars WHERE 1=1", []
    if brand:
        q += " AND brand LIKE ?"; p.append(f"%{brand}%")
    if status:
        q += " AND status=?"; p.append(status)
    if max_price:
        q += " AND price<=?"; p.append(max_price)
    conn = db()
    rows = [dict(r) for r in conn.execute(q + " ORDER BY id DESC", p)]
    conn.close()
    return rows


@app.post("/api/cars", status_code=201)
def add_car(c: CarIn, u=Depends(admin_only)):
    if c.price <= 0 or c.year < 1990:
        raise HTTPException(422, "Некоректна ціна або рік випуску")
    conn = db()
    try:
        cur = conn.execute(
            "INSERT INTO cars(vin,brand,model,year,color,mileage,price) VALUES(?,?,?,?,?,?,?)",
            (c.vin, c.brand, c.model, c.year, c.color, c.mileage, c.price))
        conn.commit()
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Авто з таким VIN уже існує")
    finally:
        conn.close()
    return {"id": cur.lastrowid}


@app.put("/api/cars/{car_id}")
def update_car(car_id: int, c: CarIn, u=Depends(admin_only)):
    conn = db()
    cur = conn.execute(
        "UPDATE cars SET vin=?,brand=?,model=?,year=?,color=?,mileage=?,price=? WHERE id=?",
        (c.vin, c.brand, c.model, c.year, c.color, c.mileage, c.price, car_id))
    conn.commit(); conn.close()
    if cur.rowcount == 0:
        raise HTTPException(404, "Авто не знайдено")
    return {"ok": True}


@app.delete("/api/cars/{car_id}")
def delete_car(car_id: int, u=Depends(admin_only)):
    conn = db()
    try:
        conn.execute("DELETE FROM cars WHERE id=?", (car_id,)); conn.commit()
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Авто має пов'язані продажі або тест-драйви")
    finally:
        conn.close()
    return {"ok": True}


# ---------- Клієнти ----------
class ClientIn(BaseModel):
    full_name: str
    phone: str
    email: str = ""


@app.get("/api/clients")
def list_clients(u=Depends(user)):
    conn = db()
    rows = [dict(r) for r in conn.execute("SELECT * FROM clients ORDER BY id DESC")]
    conn.close()
    return rows


@app.post("/api/clients", status_code=201)
def add_client(c: ClientIn, u=Depends(user)):
    if not c.full_name.strip() or len(c.phone) < 10:
        raise HTTPException(422, "Вкажіть ПІБ і коректний телефон")
    conn = db()
    cur = conn.execute("INSERT INTO clients(full_name,phone,email) VALUES(?,?,?)",
                       (c.full_name, c.phone, c.email))
    conn.commit(); conn.close()
    return {"id": cur.lastrowid}


# ---------- Продажі ----------
class SaleIn(BaseModel):
    car_id: int
    client_id: int
    final_price: float


@app.post("/api/sales", status_code=201)
def make_sale(s: SaleIn, u=Depends(user)):
    conn = db()
    car = conn.execute("SELECT * FROM cars WHERE id=?", (s.car_id,)).fetchone()
    if not car:
        conn.close(); raise HTTPException(404, "Авто не знайдено")
    if car["status"] == "sold":
        conn.close(); raise HTTPException(409, "Авто вже продано")
    if not conn.execute("SELECT 1 FROM clients WHERE id=?", (s.client_id,)).fetchone():
        conn.close(); raise HTTPException(404, "Клієнта не знайдено")
    if s.final_price <= 0:
        conn.close(); raise HTTPException(422, "Некоректна ціна")
    cur = conn.execute(
        "INSERT INTO sales(car_id,client_id,employee_id,sale_date,final_price) VALUES(?,?,?,?,?)",
        (s.car_id, s.client_id, u["id"], date.today().isoformat(), s.final_price))
    conn.execute("UPDATE cars SET status='sold' WHERE id=?", (s.car_id,))
    conn.commit(); conn.close()
    return {"id": cur.lastrowid}


@app.get("/api/sales")
def list_sales(u=Depends(user)):
    conn = db()
    rows = [dict(r) for r in conn.execute("""
        SELECT s.id, s.sale_date, s.final_price, c.brand||' '||c.model AS car,
               cl.full_name AS client, e.full_name AS manager
        FROM sales s JOIN cars c ON c.id=s.car_id
        JOIN clients cl ON cl.id=s.client_id JOIN employees e ON e.id=s.employee_id
        ORDER BY s.id DESC""")]
    conn.close()
    return rows


# ---------- Тест-драйви ----------
class DriveIn(BaseModel):
    car_id: int
    client_id: int
    drive_date: str


@app.post("/api/test-drives", status_code=201)
def book_drive(d: DriveIn, u=Depends(user)):
    conn = db()
    car = conn.execute("SELECT status FROM cars WHERE id=?", (d.car_id,)).fetchone()
    if not car or car["status"] == "sold":
        conn.close(); raise HTTPException(409, "Авто недоступне для тест-драйву")
    busy = conn.execute(
        "SELECT 1 FROM test_drives WHERE car_id=? AND drive_date=? AND status='planned'",
        (d.car_id, d.drive_date)).fetchone()
    if busy:
        conn.close(); raise HTTPException(409, "На цей час авто вже заброньоване")
    cur = conn.execute("INSERT INTO test_drives(car_id,client_id,drive_date) VALUES(?,?,?)",
                       (d.car_id, d.client_id, d.drive_date))
    conn.commit(); conn.close()
    return {"id": cur.lastrowid}


@app.get("/api/test-drives")
def list_drives(u=Depends(user)):
    conn = db()
    rows = [dict(r) for r in conn.execute("""
        SELECT t.id, t.drive_date, t.status, c.brand||' '||c.model AS car, cl.full_name AS client
        FROM test_drives t JOIN cars c ON c.id=t.car_id JOIN clients cl ON cl.id=t.client_id
        ORDER BY t.drive_date DESC""")]
    conn.close()
    return rows


@app.patch("/api/test-drives/{drive_id}/{status}")
def set_drive_status(drive_id: int, status: str, u=Depends(user)):
    if status not in ("done", "cancelled"):
        raise HTTPException(422, "Невірний статус")
    conn = db()
    conn.execute("UPDATE test_drives SET status=? WHERE id=?", (status, drive_id))
    conn.commit(); conn.close()
    return {"ok": True}


# ---------- Звіти ----------
@app.get("/api/reports/summary")
def summary(u=Depends(admin_only)):
    conn = db()
    total = conn.execute("SELECT COUNT(*) n, COALESCE(SUM(final_price),0) s FROM sales").fetchone()
    stock = conn.execute("SELECT status, COUNT(*) n FROM cars GROUP BY status").fetchall()
    top = conn.execute("""SELECT e.full_name, COUNT(*) n, SUM(s.final_price) s FROM sales s
        JOIN employees e ON e.id=s.employee_id GROUP BY e.id ORDER BY s DESC""").fetchall()
    conn.close()
    return {"sales_count": total["n"], "revenue": total["s"],
            "stock": {r["status"]: r["n"] for r in stock},
            "by_manager": [dict(r) for r in top]}


@app.get("/")
def index():
    return FileResponse("static/index.html")


app.mount("/static", StaticFiles(directory="static"), name="static")
