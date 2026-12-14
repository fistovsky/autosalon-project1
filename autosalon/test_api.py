import os
os.environ["X"] = "1"
import main
main.DB_PATH = "test.db"
if os.path.exists("test.db"): os.remove("test.db")
from fastapi.testclient import TestClient

def client():
    c = TestClient(main.app)
    c.__enter__()
    return c

def auth(c, login, pw):
    r = c.post("/api/login", json={"login": login, "password": pw})
    return {"Authorization": r.json()["token"]}

def test_login_wrong_password():
    c = client()
    assert c.post("/api/login", json={"login": "admin", "password": "x"}).status_code == 401

def test_manager_cannot_add_car():
    c = client(); h = auth(c, "manager", "manager")
    r = c.post("/api/cars", headers=h, json={"vin": "V1", "brand": "A", "model": "B", "year": 2020, "price": 1000})
    assert r.status_code == 403

def test_admin_adds_car_and_duplicate_vin_rejected():
    c = client(); h = auth(c, "admin", "admin")
    car = {"vin": "NEWVIN1", "brand": "Audi", "model": "A4", "year": 2021, "price": 25000}
    assert c.post("/api/cars", headers=h, json=car).status_code == 201
    assert c.post("/api/cars", headers=h, json=car).status_code == 409

def test_sale_flow_and_double_sale():
    c = client(); h = auth(c, "manager", "manager")
    cars = c.get("/api/cars?status=available", headers=h).json()
    cid = cars[0]["id"]
    s = {"car_id": cid, "client_id": 1, "final_price": 20000}
    assert c.post("/api/sales", headers=h, json=s).status_code == 201
    assert c.post("/api/sales", headers=h, json=s).status_code == 409
    sold = [x for x in c.get("/api/cars", headers=h).json() if x["id"] == cid][0]
    assert sold["status"] == "sold"

def test_test_drive_conflict():
    c = client(); h = auth(c, "manager", "manager")
    cid = c.get("/api/cars?status=available", headers=h).json()[0]["id"]
    d = {"car_id": cid, "client_id": 1, "drive_date": "2027-01-10T10:00"}
    assert c.post("/api/test-drives", headers=h, json=d).status_code == 201
    assert c.post("/api/test-drives", headers=h, json=d).status_code == 409

def test_report_admin_only():
    c = client()
    assert c.get("/api/reports/summary", headers=auth(c, "manager", "manager")).status_code == 403
    assert c.get("/api/reports/summary", headers=auth(c, "admin", "admin")).status_code == 200
