#!/usr/bin/env python3
"""Hospital Management System - backend (stdlib only: http.server + sqlite3).

Run:  python3 server.py [--port 8000]
Login: admin / admin123
"""
import argparse
import csv
import hashlib
import hmac
import io
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import time
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(BASE, "static")
DB_PATH = os.path.join(BASE, "hospital.db")
TOKEN_TTL = 8 * 3600
TOKENS = {}  # token -> (username, role, expiry)

# ---------------------------------------------------------------- schema
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'admin');

CREATE TABLE IF NOT EXISTS departments(
  id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, head TEXT, location TEXT, phone TEXT);

CREATE TABLE IF NOT EXISTS patients(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INTEGER, gender TEXT,
  phone TEXT, address TEXT, blood_group TEXT, medical_history TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP);

CREATE TABLE IF NOT EXISTS doctors(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, specialization TEXT,
  phone TEXT, email TEXT, available_days TEXT,
  department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL);

CREATE TABLE IF NOT EXISTS staff(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL,
  department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
  phone TEXT, email TEXT, salary REAL, shift TEXT, join_date TEXT,
  status TEXT NOT NULL DEFAULT 'Active');

CREATE TABLE IF NOT EXISTS medicines(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT, manufacturer TEXT,
  price REAL NOT NULL DEFAULT 0, stock INTEGER NOT NULL DEFAULT 0,
  reorder_level INTEGER NOT NULL DEFAULT 10, expiry_date TEXT);

CREATE TABLE IF NOT EXISTS appointments(
  id INTEGER PRIMARY KEY,
  patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
  doctor_id INTEGER NOT NULL REFERENCES doctors(id) ON DELETE CASCADE,
  date TEXT NOT NULL, time TEXT NOT NULL, reason TEXT,
  status TEXT NOT NULL DEFAULT 'Scheduled');

CREATE TABLE IF NOT EXISTS prescriptions(
  id INTEGER PRIMARY KEY,
  patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
  doctor_id INTEGER NOT NULL REFERENCES doctors(id) ON DELETE CASCADE,
  medicine_id INTEGER NOT NULL REFERENCES medicines(id) ON DELETE RESTRICT,
  dosage TEXT, quantity INTEGER NOT NULL DEFAULT 1, duration TEXT, notes TEXT,
  date TEXT, dispensed INTEGER NOT NULL DEFAULT 0);

CREATE TABLE IF NOT EXISTS rooms(
  id INTEGER PRIMARY KEY, room_number TEXT UNIQUE NOT NULL, type TEXT NOT NULL DEFAULT 'General',
  capacity INTEGER NOT NULL DEFAULT 1, daily_rate REAL NOT NULL DEFAULT 0);

CREATE TABLE IF NOT EXISTS admissions(
  id INTEGER PRIMARY KEY,
  patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
  room_id INTEGER NOT NULL REFERENCES rooms(id) ON DELETE RESTRICT,
  doctor_id INTEGER REFERENCES doctors(id) ON DELETE SET NULL,
  admit_date TEXT NOT NULL, discharge_date TEXT, reason TEXT,
  status TEXT NOT NULL DEFAULT 'Admitted');

CREATE TABLE IF NOT EXISTS lab_tests(
  id INTEGER PRIMARY KEY,
  patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
  doctor_id INTEGER REFERENCES doctors(id) ON DELETE SET NULL,
  test_name TEXT NOT NULL, date TEXT, status TEXT NOT NULL DEFAULT 'Ordered',
  result TEXT, cost REAL NOT NULL DEFAULT 0);

CREATE TABLE IF NOT EXISTS invoices(
  id INTEGER PRIMARY KEY,
  patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
  description TEXT, amount REAL NOT NULL, status TEXT NOT NULL DEFAULT 'Pending',
  issued_on TEXT DEFAULT CURRENT_DATE);
"""

# ---------------------------------------------------------------- resource config
INT_F = {"age", "patient_id", "doctor_id", "department_id", "medicine_id", "room_id",
         "stock", "reorder_level", "capacity", "quantity"}
FLOAT_F = {"amount", "price", "salary", "daily_rate", "cost"}
DATE_F = {"date", "expiry_date", "join_date", "admit_date", "discharge_date"}
TABLE_OF = {"patient_id": "patients", "doctor_id": "doctors", "department_id": "departments",
            "medicine_id": "medicines", "room_id": "rooms"}
ENUMS = {
    "patients": {"gender": {"Male", "Female", "Other"}},
    "appointments": {"status": {"Scheduled", "Completed", "Cancelled"}},
    "invoices": {"status": {"Pending", "Paid"}},
    "staff": {"role": {"Nurse", "Receptionist", "Pharmacist", "Lab Technician", "Admin Staff",
                       "Security", "Cleaner", "Ambulance Driver"},
              "shift": {"Morning", "Evening", "Night"}, "status": {"Active", "Inactive"}},
    "rooms": {"type": {"General", "Private", "ICU", "Operation Theatre"}},
    "admissions": {"status": {"Admitted", "Discharged"}},
    "lab_tests": {"status": {"Ordered", "In Progress", "Completed"}},
}
TODAY = lambda: date.today().isoformat()

RES = {
    "patients": dict(
        table="patients", alias="p", select="SELECT p.* FROM patients p", order="p.id DESC",
        fields=["name", "age", "gender", "phone", "address", "blood_group", "medical_history"],
        required=["name"], search=["name", "phone"], filters=["gender", "blood_group"]),
    "doctors": dict(
        table="doctors", alias="d", order="d.name",
        select="SELECT d.*, dp.name AS department_name FROM doctors d "
               "LEFT JOIN departments dp ON dp.id=d.department_id",
        fields=["name", "specialization", "phone", "email", "available_days", "department_id"],
        required=["name", "specialization"], search=["name", "specialization"],
        filters=["department_id"]),
    "staff": dict(
        table="staff", alias="s", order="s.name",
        select="SELECT s.*, dp.name AS department_name FROM staff s "
               "LEFT JOIN departments dp ON dp.id=s.department_id",
        fields=["name", "role", "department_id", "phone", "email", "salary", "shift", "join_date", "status"],
        required=["name", "role"], search=["name", "role", "phone"],
        filters=["role", "status", "shift", "department_id"], defaults={"status": "Active"}),
    "departments": dict(
        table="departments", alias="dp", select="SELECT dp.* FROM departments dp", order="dp.name",
        fields=["name", "head", "location", "phone"], required=["name"], search=["name", "head"],
        filters=[]),
    "appointments": dict(
        table="appointments", alias="a", order="a.date DESC, a.time DESC",
        select="SELECT a.*, p.name AS patient_name, d.name AS doctor_name FROM appointments a "
               "JOIN patients p ON p.id=a.patient_id JOIN doctors d ON d.id=a.doctor_id",
        fields=["patient_id", "doctor_id", "date", "time", "reason", "status"],
        required=["patient_id", "doctor_id", "date", "time"],
        search=["p.name", "d.name", "a.reason"],
        filters=["status", "date", "doctor_id", "patient_id"], defaults={"status": "Scheduled"}),
    "medicines": dict(
        table="medicines", alias="m", select="SELECT m.* FROM medicines m", order="m.name",
        fields=["name", "category", "manufacturer", "price", "stock", "reorder_level", "expiry_date"],
        required=["name"], search=["name", "category", "manufacturer"], filters=["category"]),
    "prescriptions": dict(
        table="prescriptions", alias="pr", order="pr.id DESC",
        select="SELECT pr.*, p.name AS patient_name, d.name AS doctor_name, m.name AS medicine_name, "
               "m.price AS medicine_price FROM prescriptions pr "
               "JOIN patients p ON p.id=pr.patient_id JOIN doctors d ON d.id=pr.doctor_id "
               "JOIN medicines m ON m.id=pr.medicine_id",
        fields=["patient_id", "doctor_id", "medicine_id", "dosage", "quantity", "duration", "notes", "date"],
        required=["patient_id", "doctor_id", "medicine_id"],
        search=["p.name", "m.name", "d.name"], filters=["patient_id", "doctor_id", "dispensed"],
        defaults={"quantity": 1, "date": TODAY}),
    "rooms": dict(
        table="rooms", alias="r", order="r.room_number",
        select="SELECT r.*, (SELECT COUNT(*) FROM admissions x WHERE x.room_id=r.id AND x.status='Admitted') "
               "AS occupied FROM rooms r",
        fields=["room_number", "type", "capacity", "daily_rate"], required=["room_number"],
        search=["room_number", "type"], filters=["type"], defaults={"type": "General", "capacity": 1}),
    "admissions": dict(
        table="admissions", alias="ad", order="ad.id DESC",
        select="SELECT ad.*, p.name AS patient_name, r.room_number AS room_number, d.name AS doctor_name "
               "FROM admissions ad JOIN patients p ON p.id=ad.patient_id JOIN rooms r ON r.id=ad.room_id "
               "LEFT JOIN doctors d ON d.id=ad.doctor_id",
        fields=["patient_id", "room_id", "doctor_id", "admit_date", "discharge_date", "reason", "status"],
        required=["patient_id", "room_id", "admit_date"],
        search=["p.name", "r.room_number", "ad.reason"], filters=["status", "patient_id", "room_id"],
        defaults={"admit_date": TODAY, "status": "Admitted"}),
    "lab_tests": dict(
        table="lab_tests", alias="lt", order="lt.id DESC",
        select="SELECT lt.*, p.name AS patient_name, d.name AS doctor_name FROM lab_tests lt "
               "JOIN patients p ON p.id=lt.patient_id LEFT JOIN doctors d ON d.id=lt.doctor_id",
        fields=["patient_id", "doctor_id", "test_name", "date", "status", "result", "cost"],
        required=["patient_id", "test_name"], search=["p.name", "lt.test_name"],
        filters=["status", "patient_id"], defaults={"date": TODAY, "status": "Ordered"}),
    "invoices": dict(
        table="invoices", alias="i", order="i.id DESC",
        select="SELECT i.*, p.name AS patient_name FROM invoices i JOIN patients p ON p.id=i.patient_id",
        fields=["patient_id", "description", "amount", "status"], required=["patient_id", "amount"],
        search=["p.name", "i.description"], filters=["status", "patient_id"],
        defaults={"status": "Pending"}),
}

# ---------------------------------------------------------------- helpers
def hash_pw(pw, salt=None):
    salt = salt or secrets.token_hex(8)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 100_000).hex()
    return f"{salt}${h}"


def check_pw(pw, stored):
    salt, _ = stored.split("$", 1)
    return hmac.compare_digest(hash_pw(pw, salt), stored)


def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


class ApiError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def ins(con, table, **kw):
    cur = con.execute(f"INSERT INTO {table}({','.join(kw)}) VALUES({','.join('?' * len(kw))})",
                      list(kw.values()))
    return cur.lastrowid


def init_db():
    con = db()
    con.executescript(SCHEMA)
    # migration for databases created by the first version
    if "department_id" not in [r[1] for r in con.execute("PRAGMA table_info(doctors)")]:
        con.execute("ALTER TABLE doctors ADD COLUMN department_id INTEGER "
                    "REFERENCES departments(id) ON DELETE SET NULL")
    if not con.execute("SELECT 1 FROM users").fetchone():
        ins(con, "users", username="admin", password_hash=hash_pw("admin123"), role="admin")
        seed(con)
    con.commit()
    con.close()


def seed(con):
    t = date.today()
    d = lambda n: (t + timedelta(days=n)).isoformat()
    depts = [("Cardiology", "Dr. Emily Carter", "Block A, Floor 2", "555-0301"),
             ("General Medicine", "Dr. Raj Patel", "Block B, Floor 1", "555-0302"),
             ("Pediatrics", "Dr. Sofia Rossi", "Block C, Floor 1", "555-0303"),
             ("Emergency", "Dr. Omar Hassan", "Ground Floor", "555-0304"),
             ("Radiology", "Dr. Anna Kim", "Block A, Basement", "555-0305")]
    for n, h, l, p in depts:
        ins(con, "departments", name=n, head=h, location=l, phone=p)
    for row in [("Aarav Sharma", 34, "Male", "555-0101", "12 Maple St", "O+", "Hypertension"),
                ("Maria Garcia", 28, "Female", "555-0102", "48 Oak Ave", "A+", "Asthma"),
                ("John Smith", 61, "Male", "555-0103", "7 Pine Rd", "B-", "Type 2 diabetes"),
                ("Li Wei", 45, "Female", "555-0104", "90 Cedar Ln", "AB+", "None")]:
        ins(con, "patients", **dict(zip(RES["patients"]["fields"], row)))
    for n, s, ph, em, days, dep in [
            ("Dr. Emily Carter", "Cardiology", "555-0201", "e.carter@hospital.org", "Mon,Wed,Fri", 1),
            ("Dr. Raj Patel", "General Medicine", "555-0202", "r.patel@hospital.org", "Mon,Tue,Thu", 2),
            ("Dr. Sofia Rossi", "Pediatrics", "555-0203", "s.rossi@hospital.org", "Tue,Thu,Sat", 3)]:
        ins(con, "doctors", name=n, specialization=s, phone=ph, email=em, available_days=days, department_id=dep)
    for n, r, dep, ph, sal, sh, jd in [
            ("Grace Lee", "Nurse", 1, "555-0401", 4200, "Morning", "2022-03-01"),
            ("Tom Nguyen", "Nurse", 4, "555-0402", 4300, "Night", "2021-07-15"),
            ("Priya Das", "Receptionist", 2, "555-0403", 3000, "Morning", "2023-01-10"),
            ("Carlos Diaz", "Pharmacist", 2, "555-0404", 5200, "Evening", "2020-09-20"),
            ("Hana Ito", "Lab Technician", 5, "555-0405", 4600, "Morning", "2022-11-05"),
            ("Mike Brown", "Security", None, "555-0406", 2800, "Night", "2019-05-02")]:
        ins(con, "staff", name=n, role=r, department_id=dep, phone=ph, salary=sal, shift=sh,
            join_date=jd, status="Active")
    for n, c, m, pr, st, rl, ex in [
            ("Paracetamol 500mg", "Painkiller", "Cipla", 0.5, 500, 100, d(400)),
            ("Amoxicillin 250mg", "Antibiotic", "Pfizer", 1.2, 8, 50, d(200)),
            ("Metformin 500mg", "Antidiabetic", "Sun Pharma", 0.8, 300, 80, d(300)),
            ("Amlodipine 5mg", "Cardiac", "Novartis", 1.0, 150, 60, d(25)),
            ("Salbutamol Inhaler", "Respiratory", "GSK", 6.5, 40, 20, d(120)),
            ("Ibuprofen 200mg", "Painkiller", "Bayer", 0.4, 200, 50, d(-10))]:
        ins(con, "medicines", name=n, category=c, manufacturer=m, price=pr, stock=st,
            reorder_level=rl, expiry_date=ex)
    for pid, did, dt, tm, rs, st in [(1, 1, d(0), "09:00", "Blood pressure review", "Scheduled"),
                                     (2, 3, d(0), "10:30", "Asthma check-up", "Scheduled"),
                                     (3, 2, d(1), "11:00", "Diabetes follow-up", "Scheduled"),
                                     (4, 2, d(-2), "14:00", "Routine check", "Completed")]:
        ins(con, "appointments", patient_id=pid, doctor_id=did, date=dt, time=tm, reason=rs, status=st)
    for rn, ty, cap, rate in [("101", "General", 4, 60), ("102", "General", 4, 60), ("201", "Private", 1, 150),
                              ("202", "Private", 1, 150), ("ICU-1", "ICU", 2, 400), ("OT-1", "Operation Theatre", 1, 800)]:
        ins(con, "rooms", room_number=rn, type=ty, capacity=cap, daily_rate=rate)
    ins(con, "admissions", patient_id=3, room_id=1, doctor_id=2, admit_date=d(-3),
        reason="Blood sugar control", status="Admitted")
    ins(con, "prescriptions", patient_id=1, doctor_id=1, medicine_id=4, dosage="1 tablet daily",
        quantity=30, duration="30 days", notes="After breakfast", date=d(0))
    ins(con, "prescriptions", patient_id=3, doctor_id=2, medicine_id=3, dosage="1 tablet twice daily",
        quantity=60, duration="30 days", notes="With meals", date=d(-1))
    for pid, did, tn, dt, st, rs, c in [(1, 1, "ECG", d(0), "Ordered", None, 40),
                                        (3, 2, "HbA1c", d(-2), "Completed", "7.8%", 45.5),
                                        (2, 3, "Spirometry", d(-1), "In Progress", None, 60)]:
        ins(con, "lab_tests", patient_id=pid, doctor_id=did, test_name=tn, date=dt, status=st, result=rs, cost=c)
    for pid, ds, am, st in [(1, "Cardiology consultation", 150.0, "Pending"),
                            (4, "General check-up", 80.0, "Paid"),
                            (3, "Lab tests (HbA1c)", 45.5, "Pending")]:
        ins(con, "invoices", patient_id=pid, description=ds, amount=am, status=st)


# ---------------------------------------------------------------- validation
def clean(res, data, partial=False):
    cfg = RES[res]
    if not isinstance(data, dict):
        raise ApiError(400, "JSON object expected")
    out = {}
    for f in cfg["fields"]:
        if f in data:
            v = data[f]
            v = v.strip() if isinstance(v, str) else v
            if f in INT_F | FLOAT_F | DATE_F and v == "":
                v = None
            out[f] = v
    if not partial:
        for f, dv in cfg.get("defaults", {}).items():
            if out.get(f) in (None, ""):
                out[f] = dv() if callable(dv) else dv
        for r in cfg["required"]:
            if out.get(r) in (None, ""):
                raise ApiError(400, f"'{r}' is required")
    for k, v in list(out.items()):
        if v is None:
            continue
        if k in INT_F:
            try:
                out[k] = int(v)
            except (TypeError, ValueError):
                raise ApiError(400, f"'{k}' must be a whole number")
            if out[k] < 0:
                raise ApiError(400, f"'{k}' must be >= 0")
        elif k in FLOAT_F:
            try:
                out[k] = float(v)
            except (TypeError, ValueError):
                raise ApiError(400, f"'{k}' must be a number")
            if out[k] < 0:
                raise ApiError(400, f"'{k}' must be >= 0")
        elif k in DATE_F:
            try:
                datetime.strptime(str(v), "%Y-%m-%d")
            except ValueError:
                raise ApiError(400, f"'{k}' must be a valid date YYYY-MM-DD")
        elif k == "time" and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(v)):
            raise ApiError(400, "'time' must be HH:MM")
        enum = ENUMS.get(res, {}).get(k)
        if enum and v not in ("", None) and v not in enum:
            raise ApiError(400, f"'{k}' must be one of {sorted(enum)}")
    if out.get("age") is not None and out["age"] > 130:
        raise ApiError(400, "'age' out of range")
    for k in ("capacity", "quantity"):
        if k in out and out[k] is not None and out[k] < 1:
            raise ApiError(400, f"'{k}' must be at least 1")
    return out


# ---------------------------------------------------------------- queries
def list_rows(con, res, qs):
    cfg, a = RES[res], RES[res]["alias"]
    where, args = [], []
    q = (qs.get("q") or [""])[0].strip()
    if q and cfg["search"]:
        cols = [f if "." in f else f"{a}.{f}" for f in cfg["search"]]
        where.append("(" + " OR ".join(f"{c} LIKE ?" for c in cols) + ")")
        args += [f"%{q}%"] * len(cols)
    for f in cfg["filters"]:
        if f in qs and qs[f][0] != "":
            where.append(f"{a}.{f}=?")
            args.append(qs[f][0])
    sql = cfg["select"] + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY " + cfg["order"]
    return [dict(r) for r in con.execute(sql, args)]


def get_row(con, res, rid):
    r = con.execute(RES[res]["select"] + f" WHERE {RES[res]['alias']}.id=?", (rid,)).fetchone()
    return dict(r) if r else None


def check_refs(con, data):
    for k, tbl in TABLE_OF.items():
        if data.get(k) is not None and not con.execute(f"SELECT 1 FROM {tbl} WHERE id=?", (data[k],)).fetchone():
            raise ApiError(400, f"{k[:-3]} not found")


def check_conflict(con, d, exclude_id=None):
    if d.get("status") == "Cancelled":
        return
    if con.execute("SELECT 1 FROM appointments WHERE doctor_id=? AND date=? AND time=? "
                   "AND status!='Cancelled' AND id IS NOT ?",
                   (d["doctor_id"], d["date"], d["time"], exclude_id)).fetchone():
        raise ApiError(409, "Doctor already has an appointment at that date/time")


def check_admission(con, d, exclude_id=None):
    if d.get("status", "Admitted") != "Admitted":
        return
    if con.execute("SELECT 1 FROM admissions WHERE patient_id=? AND status='Admitted' AND id IS NOT ?",
                   (d["patient_id"], exclude_id)).fetchone():
        raise ApiError(409, "Patient is already admitted")
    cap = con.execute("SELECT capacity FROM rooms WHERE id=?", (d["room_id"],)).fetchone()[0]
    occ = con.execute("SELECT COUNT(*) FROM admissions WHERE room_id=? AND status='Admitted' AND id IS NOT ?",
                      (d["room_id"], exclude_id)).fetchone()[0]
    if occ >= cap:
        raise ApiError(409, "Room is full - choose another room or bed")


def stats(con):
    one = lambda s, a=(): con.execute(s, a).fetchone()[0]
    return {
        "patients": one("SELECT COUNT(*) FROM patients"),
        "doctors": one("SELECT COUNT(*) FROM doctors"),
        "staff": one("SELECT COUNT(*) FROM staff WHERE status='Active'"),
        "departments": one("SELECT COUNT(*) FROM departments"),
        "medicines": one("SELECT COUNT(*) FROM medicines"),
        "appointments_today": one("SELECT COUNT(*) FROM appointments WHERE date=? AND status!='Cancelled'", (TODAY(),)),
        "appointments_scheduled": one("SELECT COUNT(*) FROM appointments WHERE status='Scheduled'"),
        "admitted_now": one("SELECT COUNT(*) FROM admissions WHERE status='Admitted'"),
        "beds_total": one("SELECT COALESCE(SUM(capacity),0) FROM rooms"),
        "pending_lab_tests": one("SELECT COUNT(*) FROM lab_tests WHERE status!='Completed'"),
        "revenue_paid": one("SELECT COALESCE(SUM(amount),0) FROM invoices WHERE status='Paid'"),
        "revenue_pending": one("SELECT COALESCE(SUM(amount),0) FROM invoices WHERE status='Pending'"),
        "upcoming": [dict(r) for r in con.execute(
            "SELECT a.id,a.date,a.time,a.reason,p.name patient_name,d.name doctor_name FROM appointments a "
            "JOIN patients p ON p.id=a.patient_id JOIN doctors d ON d.id=a.doctor_id "
            "WHERE a.status='Scheduled' AND a.date>=? ORDER BY a.date,a.time LIMIT 8", (TODAY(),))],
    }


def alerts(con):
    soon = (date.today() + timedelta(days=60)).isoformat()
    q = lambda s, a=(): [dict(r) for r in con.execute(s, a)]
    return {
        "low_stock": q("SELECT id,name,stock,reorder_level FROM medicines WHERE stock<=reorder_level ORDER BY stock"),
        "expiring_soon": q("SELECT id,name,stock,expiry_date FROM medicines WHERE expiry_date>=? AND expiry_date<=? "
                           "ORDER BY expiry_date", (TODAY(), soon)),
        "expired": q("SELECT id,name,stock,expiry_date FROM medicines WHERE expiry_date<? ORDER BY expiry_date", (TODAY(),)),
    }


def patient_history(con, pid):
    p = get_row(con, "patients", pid)
    if not p:
        raise ApiError(404, "patient not found")
    out = {"patient": p}
    for k in ("appointments", "prescriptions", "lab_tests", "admissions", "invoices"):
        out[k] = list_rows(con, k, {"patient_id": [str(pid)]})
    return out


# ---------------------------------------------------------------- workflows
def dispense(con, rid):
    pr = get_row(con, "prescriptions", rid)
    if not pr:
        raise ApiError(404, "prescription not found")
    if pr["dispensed"]:
        raise ApiError(409, "Prescription already dispensed")
    med = dict(con.execute("SELECT * FROM medicines WHERE id=?", (pr["medicine_id"],)).fetchone())
    if med["expiry_date"] and med["expiry_date"] < TODAY():
        raise ApiError(409, f"{med['name']} is expired - cannot dispense")
    if med["stock"] < pr["quantity"]:
        raise ApiError(409, f"Insufficient stock: {med['stock']} available, {pr['quantity']} needed")
    con.execute("UPDATE medicines SET stock=stock-? WHERE id=?", (pr["quantity"], med["id"]))
    con.execute("UPDATE prescriptions SET dispensed=1 WHERE id=?", (rid,))
    inv = ins(con, "invoices", patient_id=pr["patient_id"],
              description=f"Medicine: {med['name']} x{pr['quantity']}",
              amount=round(med["price"] * pr["quantity"], 2), status="Pending")
    con.commit()
    return {"prescription": get_row(con, "prescriptions", rid), "invoice_id": inv}


def discharge(con, rid):
    ad = get_row(con, "admissions", rid)
    if not ad:
        raise ApiError(404, "admission not found")
    if ad["status"] != "Admitted":
        raise ApiError(409, "Patient already discharged")
    rate = con.execute("SELECT daily_rate FROM rooms WHERE id=?", (ad["room_id"],)).fetchone()[0]
    days = max(1, (date.today() - datetime.strptime(ad["admit_date"], "%Y-%m-%d").date()).days)
    con.execute("UPDATE admissions SET status='Discharged', discharge_date=? WHERE id=?", (TODAY(), rid))
    inv = ins(con, "invoices", patient_id=ad["patient_id"],
              description=f"Room {ad['room_number']} - {days} day(s) @ {rate:g}",
              amount=round(days * rate, 2), status="Pending")
    con.commit()
    return {"admission": get_row(con, "admissions", rid), "invoice_id": inv, "days": days}


def export_csv(con, res):
    rows = list_rows(con, res, {})
    out = io.StringIO()
    w = csv.writer(out)
    safe = lambda v: "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v
    if rows:
        keys = list(rows[0])
        w.writerow(keys)
        for r in rows:
            w.writerow([safe(r[k]) for k in keys])
    else:
        w.writerow(["id"] + RES[res]["fields"])
    return out.getvalue().encode("utf-8-sig")


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "HospitalMS/2.0"

    def log_message(self, fmt, *args):
        print(f"[{time.strftime('%H:%M:%S')}] {self.address_string()} {fmt % args}")

    def send_bytes(self, status, ctype, body, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, obj):
        self.send_bytes(status, "application/json", json.dumps(obj).encode())

    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1_000_000:
            raise ApiError(413, "Body too large")
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            raise ApiError(400, "Invalid JSON")

    def auth(self):
        h = self.headers.get("Authorization", "")
        tok = h[7:] if h.startswith("Bearer ") else ""
        entry = TOKENS.get(tok)
        if not entry or entry[2] < time.time():
            TOKENS.pop(tok, None)
            raise ApiError(401, "Authentication required")
        return entry

    def serve_static(self, path):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        full = os.path.realpath(os.path.join(STATIC, rel))
        if not full.startswith(os.path.realpath(STATIC) + os.sep) or not os.path.isfile(full):
            return self.send_bytes(404, "text/plain", b"Not found")
        with open(full, "rb") as f:
            self.send_bytes(200, mimetypes.guess_type(full)[0] or "application/octet-stream", f.read())

    def dispatch(self, method):
        url = urlparse(self.path)
        if not url.path.startswith("/api/"):
            if method == "GET":
                return self.serve_static(url.path)
            raise ApiError(405, "Method not allowed")
        parts = [p for p in url.path[5:].split("/") if p]
        qs = parse_qs(url.query)

        if parts == ["login"] and method == "POST":
            data = self.read_json()
            con = db()
            row = con.execute("SELECT * FROM users WHERE username=?", (str(data.get("username", "")),)).fetchone()
            con.close()
            if not row or not check_pw(str(data.get("password", "")), row["password_hash"]):
                raise ApiError(401, "Invalid username or password")
            tok = secrets.token_urlsafe(32)
            TOKENS[tok] = (row["username"], row["role"], time.time() + TOKEN_TTL)
            return self.send_json(200, {"token": tok, "username": row["username"], "role": row["role"]})

        user = self.auth()
        if parts == ["logout"] and method == "POST":
            TOKENS.pop(self.headers.get("Authorization", "")[7:], None)
            return self.send_json(200, {"ok": True})
        if parts == ["me"] and method == "GET":
            return self.send_json(200, {"username": user[0], "role": user[1]})

        con = db()
        try:
            if parts == ["change-password"] and method == "POST":
                data = self.read_json()
                row = con.execute("SELECT * FROM users WHERE username=?", (user[0],)).fetchone()
                if not row or not check_pw(str(data.get("old_password", "")), row["password_hash"]):
                    raise ApiError(400, "Current password is incorrect")
                new = str(data.get("new_password", ""))
                if len(new) < 6:
                    raise ApiError(400, "New password must be at least 6 characters")
                con.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_pw(new), row["id"]))
                con.commit()
                return self.send_json(200, {"ok": True})
            if parts == ["stats"] and method == "GET":
                s = stats(con)
                s["low_stock"] = len(alerts(con)["low_stock"])
                s["beds_free"] = s["beds_total"] - s["admitted_now"]
                return self.send_json(200, s)
            if parts == ["alerts"] and method == "GET":
                return self.send_json(200, alerts(con))

            if not parts or parts[0] not in RES:
                raise ApiError(404, "Not found")
            res, n = parts[0], len(parts)
            table = RES[res]["table"]
            label = res.rstrip("s").replace("_", " ")

            if n == 1 and method == "GET":
                return self.send_json(200, list_rows(con, res, qs))
            if n == 1 and method == "POST":
                data = clean(res, self.read_json())
                check_refs(con, data)
                if res == "appointments":
                    check_conflict(con, data)
                if res == "admissions":
                    check_admission(con, data)
                rid = ins(con, table, **data)
                con.commit()
                return self.send_json(201, get_row(con, res, rid))
            if n == 2 and parts[1] == "export" and method == "GET":
                return self.send_bytes(200, "text/csv; charset=utf-8", export_csv(con, res),
                                       {"Content-Disposition": f'attachment; filename="{res}.csv"'})
            if n >= 2 and parts[1].isdigit() and n <= 3:
                rid = int(parts[1])
                if n == 3:  # actions
                    act = parts[2]
                    if (res, act, method) == ("patients", "history", "GET"):
                        return self.send_json(200, patient_history(con, rid))
                    if (res, act, method) == ("prescriptions", "dispense", "POST"):
                        return self.send_json(200, dispense(con, rid))
                    if (res, act, method) == ("admissions", "discharge", "POST"):
                        return self.send_json(200, discharge(con, rid))
                    if (res, act, method) == ("invoices", "pay", "POST"):
                        if not get_row(con, res, rid):
                            raise ApiError(404, "invoice not found")
                        con.execute("UPDATE invoices SET status='Paid' WHERE id=?", (rid,))
                        con.commit()
                        return self.send_json(200, get_row(con, res, rid))
                    raise ApiError(404, "Not found")
                if method == "GET":
                    row = get_row(con, res, rid)
                    if not row:
                        raise ApiError(404, f"{label} not found")
                    return self.send_json(200, row)
                if method == "PUT":
                    existing = get_row(con, res, rid)
                    if not existing:
                        raise ApiError(404, f"{label} not found")
                    data = clean(res, self.read_json(), partial=True)
                    if not data:
                        raise ApiError(400, "No fields to update")
                    merged = {**existing, **data}
                    for r in RES[res]["required"]:
                        if merged.get(r) in (None, ""):
                            raise ApiError(400, f"'{r}' is required")
                    check_refs(con, data)
                    if res == "appointments":
                        check_conflict(con, merged, rid)
                    if res == "admissions":
                        if merged["status"] == "Discharged" and not merged.get("discharge_date"):
                            data["discharge_date"] = TODAY()
                        check_admission(con, merged, rid)
                    con.execute(f"UPDATE {table} SET {','.join(f'{k}=?' for k in data)} WHERE id=?",
                                [*data.values(), rid])
                    con.commit()
                    return self.send_json(200, get_row(con, res, rid))
                if method == "DELETE":
                    if user[1] != "admin":
                        raise ApiError(403, "Admin only")
                    cur = con.execute(f"DELETE FROM {table} WHERE id=?", (rid,))
                    con.commit()
                    if not cur.rowcount:
                        raise ApiError(404, f"{label} not found")
                    return self.send_json(200, {"deleted": rid})
            raise ApiError(405 if n <= 3 else 404, "Method not allowed" if n <= 3 else "Not found")
        finally:
            con.close()

    def handle_any(self, method):
        try:
            self.dispatch(method)
        except ApiError as e:
            self.send_json(e.status, {"error": e.message})
        except sqlite3.IntegrityError as e:
            msg = "Duplicate value: that name/number already exists" if "UNIQUE" in str(e) \
                else "Cannot complete: this record is linked to other records (e.g. admissions or prescriptions)"
            self.send_json(409, {"error": msg})
        except Exception as e:  # noqa
            print("ERROR:", repr(e))
            self.send_json(500, {"error": "Internal server error"})

    def do_GET(self): self.handle_any("GET")
    def do_POST(self): self.handle_any("POST")
    def do_PUT(self): self.handle_any("PUT")
    def do_DELETE(self): self.handle_any("DELETE")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    init_db()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"Hospital Management System running at http://{a.host}:{a.port}")
    print("Login: admin / admin123   (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
