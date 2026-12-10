# Hospital Management System

Full-stack app with zero dependencies: needs only Python 3.8+ and a web browser.

- Backend: Python `http.server` REST API + SQLite (`hospital.db` is created and seeded on first run)
- Frontend: vanilla HTML/CSS/JS single-page app in `static/`, served by the backend

## Run
    python3 server.py              # http://127.0.0.1:8000
    python3 server.py --port 9000  # custom port

Login: `admin` / `admin123` (change it with the key button, bottom-left).
To reset all data, stop the server and delete `hospital.db`.

## CRUD modules (11) - each has Add / Edit / Delete / Search / CSV export
Patients, Doctors, Staff, Departments, Appointments, Admissions, Prescriptions,
Lab Tests, Rooms & Beds, Medicines, Billing.

## The 20 hospital functions
1.  Secure login / logout (PBKDF2 hashed passwords, token sessions)
2.  Change password
3.  Dashboard (counts, beds, revenue, upcoming appointments)
4.  Patient registration (CRUD + search)
5.  Patient history (appointments, prescriptions, labs, admissions, bills in one view)
6.  Doctor management
7.  Staff management (nurses, receptionists, pharmacists, technicians, security...)
8.  Department management
9.  Appointment booking (CRUD)
10. Double-booking prevention for doctors
11. Medicine inventory (price, stock, reorder level, expiry)
12. Low-stock and expiry alerts
13. Prescriptions (dosage, quantity, duration)
14. Pharmacy dispensing (reduces stock, blocks expired/insufficient stock, creates bill)
15. Room & bed management (live occupancy)
16. Patient admission (no double admission, no over-filling a room)
17. Patient discharge (frees bed, auto room-charge bill)
18. Laboratory tests (Ordered / In Progress / Completed + results)
19. Billing & payments (Pending / Paid, one-click Mark paid)
20. Search in every module + CSV export

## API (Bearer token from POST /api/login)
    GET/POST  /api/<module>            list (?q=search) / create
    GET/PUT/DELETE /api/<module>/<id>
    GET  /api/<module>/export          CSV download
    GET  /api/patients/<id>/history
    POST /api/prescriptions/<id>/dispense
    POST /api/admissions/<id>/discharge
    POST /api/invoices/<id>/pay
    GET  /api/stats   GET /api/alerts   POST /api/change-password
<module> = patients doctors staff departments appointments admissions prescriptions lab_tests rooms medicines invoices
