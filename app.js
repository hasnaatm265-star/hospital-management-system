"use strict";
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (n) => "$" + Number(n || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const today = () => new Date().toISOString().slice(0, 10);
const addDays = (n) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10);
const badge = (v) => `<span class="badge ${esc(String(v).replace(/\s+/g, "-"))}">${esc(v)}</span>`;

let token = sessionStorage.getItem("token");
let cache = {};

async function api(method, path, body) {
  const res = await fetch("/api" + path, {
    method,
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: "Bearer " + token } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && path !== "/login") { logout(true); throw new Error("Session expired"); }
  if (!res.ok) throw new Error(data.error || "Request failed");
  return data;
}

function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.classList.remove("hidden");
  clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.add("hidden"), 3200);
}

// ------------------------------------------------------------- auth
$("#loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  try {
    const r = await api("POST", "/login", { username: f.get("username"), password: f.get("password") });
    token = r.token; sessionStorage.setItem("token", token); sessionStorage.setItem("user", r.username);
    start();
  } catch (err) { $("#loginErr").textContent = err.message; }
});
function logout(silent) {
  if (!silent && token) api("POST", "/logout").catch(() => {});
  token = null; sessionStorage.clear();
  $("#app").classList.add("hidden"); $("#login").classList.remove("hidden");
}
$("#logout").onclick = () => logout();
$("#chpw").onclick = () => formModal("Change password", [
  { k: "old_password", l: "Current password", type: "password", req: true },
  { k: "new_password", l: "New password (min 6 chars)", type: "password", req: true }], null,
  async (body) => { await api("POST", "/change-password", body); toast("Password changed"); });

function start() {
  $("#login").classList.add("hidden"); $("#app").classList.remove("hidden");
  $("#who").textContent = "👤 " + (sessionStorage.getItem("user") || "");
  route();
}

// ------------------------------------------------------------- module config
const opts = (arr) => arr.map((x) => ({ v: x, t: x }));
const byId = (list, label) => list.map((x) => ({ v: x.id, t: label(x) }));
const L = {
  patients: () => byId(cache.patients, (p) => p.name),
  doctors: () => byId(cache.doctors, (d) => `${d.name} (${d.specialization})`),
  departments: () => byId(cache.departments, (d) => d.name),
  medicines: () => byId(cache.medicines, (m) => `${m.name} (stock ${m.stock})`),
  rooms: () => byId(cache.rooms, (r) => `${r.room_number} - ${r.type} (${r.occupied}/${r.capacity})`),
};

const CONFIG = {
  patients: {
    title: "Patients", single: "Patient",
    cols: [["id", "ID"], ["name", "Name"], ["age", "Age"], ["gender", "Gender"], ["phone", "Phone"], ["blood_group", "Blood"], ["medical_history", "History"]],
    fields: () => [{ k: "name", l: "Full name", req: true }, { k: "age", l: "Age", type: "number" },
      { k: "gender", l: "Gender", opts: opts(["Male", "Female", "Other"]) }, { k: "phone", l: "Phone" }, { k: "address", l: "Address" },
      { k: "blood_group", l: "Blood group", opts: opts(["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]) },
      { k: "medical_history", l: "Medical history", type: "textarea" }],
    extra: (r) => `<button class="btn small" data-act="history">📋 History</button>`,
  },
  doctors: {
    title: "Doctors", single: "Doctor",
    cols: [["name", "Name"], ["specialization", "Specialization"], ["department_name", "Department"], ["phone", "Phone"], ["email", "Email"], ["available_days", "Available"]],
    fields: () => [{ k: "name", l: "Name", req: true }, { k: "specialization", l: "Specialization", req: true },
      { k: "department_id", l: "Department", opts: L.departments() }, { k: "phone", l: "Phone" },
      { k: "email", l: "Email", type: "email" }, { k: "available_days", l: "Available days (e.g. Mon,Wed)" }],
  },
  staff: {
    title: "Staff", single: "Staff member",
    cols: [["name", "Name"], ["role", "Role"], ["department_name", "Department"], ["shift", "Shift"], ["phone", "Phone"], ["salary", "Salary", "money"], ["status", "Status", "badge"]],
    fields: () => [{ k: "name", l: "Full name", req: true },
      { k: "role", l: "Role", req: true, opts: opts(["Nurse", "Receptionist", "Pharmacist", "Lab Technician", "Admin Staff", "Security", "Cleaner", "Ambulance Driver"]) },
      { k: "department_id", l: "Department", opts: L.departments() }, { k: "shift", l: "Shift", opts: opts(["Morning", "Evening", "Night"]) },
      { k: "phone", l: "Phone" }, { k: "email", l: "Email", type: "email" }, { k: "salary", l: "Salary ($)", type: "number", step: "0.01" },
      { k: "join_date", l: "Join date", type: "date" }, { k: "status", l: "Status", req: true, opts: opts(["Active", "Inactive"]) }],
  },
  departments: {
    title: "Departments", single: "Department",
    cols: [["name", "Name"], ["head", "Head"], ["location", "Location"], ["phone", "Phone"]],
    fields: () => [{ k: "name", l: "Department name", req: true }, { k: "head", l: "Head of department" },
      { k: "location", l: "Location" }, { k: "phone", l: "Phone" }],
  },
  appointments: {
    title: "Appointments", single: "Appointment",
    cols: [["date", "Date"], ["time", "Time"], ["patient_name", "Patient"], ["doctor_name", "Doctor"], ["reason", "Reason"], ["status", "Status", "badge"]],
    fields: () => [{ k: "patient_id", l: "Patient", req: true, opts: L.patients() }, { k: "doctor_id", l: "Doctor", req: true, opts: L.doctors() },
      { k: "date", l: "Date", type: "date", req: true, def: today }, { k: "time", l: "Time", type: "time", req: true }, { k: "reason", l: "Reason" },
      { k: "status", l: "Status", req: true, opts: opts(["Scheduled", "Completed", "Cancelled"]) }],
  },
  admissions: {
    title: "Admissions", single: "Admission",
    cols: [["id", "#"], ["patient_name", "Patient"], ["room_number", "Room"], ["doctor_name", "Doctor"], ["admit_date", "Admitted"], ["discharge_date", "Discharged"], ["reason", "Reason"], ["status", "Status", "badge"]],
    fields: () => [{ k: "patient_id", l: "Patient", req: true, opts: L.patients() }, { k: "room_id", l: "Room", req: true, opts: L.rooms() },
      { k: "doctor_id", l: "Doctor in charge", opts: L.doctors() }, { k: "admit_date", l: "Admit date", type: "date", req: true, def: today },
      { k: "reason", l: "Reason for admission" }, { k: "status", l: "Status", req: true, opts: opts(["Admitted", "Discharged"]) }],
    extra: (r) => r.status === "Admitted" ? `<button class="btn small good" data-act="discharge">🚪 Discharge</button>` : "",
  },
  prescriptions: {
    title: "Prescriptions", single: "Prescription",
    cols: [["date", "Date"], ["patient_name", "Patient"], ["doctor_name", "Doctor"], ["medicine_name", "Medicine"], ["quantity", "Qty"], ["dosage", "Dosage"], ["duration", "Duration"], ["dispensed", "Dispensed", "dispensed"]],
    fields: () => [{ k: "patient_id", l: "Patient", req: true, opts: L.patients() }, { k: "doctor_id", l: "Doctor", req: true, opts: L.doctors() },
      { k: "medicine_id", l: "Medicine", req: true, opts: L.medicines() }, { k: "dosage", l: "Dosage (e.g. 1 tablet twice daily)" },
      { k: "quantity", l: "Quantity", type: "number", min: 1, req: true, def: 1 }, { k: "duration", l: "Duration (e.g. 7 days)" },
      { k: "notes", l: "Notes", type: "textarea" }, { k: "date", l: "Date", type: "date", def: today }],
    extra: (r) => r.dispensed ? "" : `<button class="btn small good" data-act="dispense">💊 Dispense</button>`,
  },
  lab_tests: {
    title: "Lab Tests", single: "Lab test",
    cols: [["date", "Date"], ["patient_name", "Patient"], ["test_name", "Test"], ["doctor_name", "Ordered by"], ["result", "Result"], ["cost", "Cost", "money"], ["status", "Status", "badge"]],
    fields: () => [{ k: "patient_id", l: "Patient", req: true, opts: L.patients() }, { k: "doctor_id", l: "Ordered by", opts: L.doctors() },
      { k: "test_name", l: "Test name (e.g. Blood count)", req: true }, { k: "date", l: "Date", type: "date", def: today },
      { k: "status", l: "Status", req: true, opts: opts(["Ordered", "In Progress", "Completed"]) },
      { k: "result", l: "Result", type: "textarea" }, { k: "cost", l: "Cost ($)", type: "number", step: "0.01" }],
  },
  rooms: {
    title: "Rooms & Beds", single: "Room",
    cols: [["room_number", "Room"], ["type", "Type"], ["occupied", "Occupancy", "occ"], ["daily_rate", "Rate / day", "money"]],
    fields: () => [{ k: "room_number", l: "Room number", req: true }, { k: "type", l: "Type", req: true, opts: opts(["General", "Private", "ICU", "Operation Theatre"]) },
      { k: "capacity", l: "Number of beds", type: "number", min: 1, req: true, def: 1 }, { k: "daily_rate", l: "Rate per day ($)", type: "number", step: "0.01" }],
  },
  medicines: {
    title: "Medicines (Pharmacy)", single: "Medicine",
    cols: [["name", "Name"], ["category", "Category"], ["manufacturer", "Manufacturer"], ["price", "Price", "money"], ["stock", "Stock", "stock"], ["expiry_date", "Expiry", "expiry"]],
    fields: () => [{ k: "name", l: "Medicine name", req: true }, { k: "category", l: "Category" }, { k: "manufacturer", l: "Manufacturer" },
      { k: "price", l: "Unit price ($)", type: "number", step: "0.01", req: true, def: 0 }, { k: "stock", l: "Stock quantity", type: "number", req: true, def: 0 },
      { k: "reorder_level", l: "Reorder level (low-stock alert)", type: "number", req: true, def: 10 }, { k: "expiry_date", l: "Expiry date", type: "date" }],
  },
  invoices: {
    title: "Billing", single: "Invoice",
    cols: [["id", "#"], ["issued_on", "Issued"], ["patient_name", "Patient"], ["description", "Description"], ["amount", "Amount", "money"], ["status", "Status", "badge"]],
    fields: () => [{ k: "patient_id", l: "Patient", req: true, opts: L.patients() }, { k: "description", l: "Description" },
      { k: "amount", l: "Amount ($)", type: "number", step: "0.01", req: true }, { k: "status", l: "Status", req: true, opts: opts(["Pending", "Paid"]) }],
    extra: (r) => r.status === "Pending" ? `<button class="btn small good" data-act="pay">✔ Mark paid</button>` : "",
  },
};

const FUNCTIONS = [
  ["Secure login / logout", "Token-based sign-in with PBKDF2-hashed passwords and 8-hour sessions."],
  ["Change password", "Admin can change their own password (🔑 button, bottom-left)."],
  ["Dashboard", "Live counts of patients, doctors, staff, beds, revenue and upcoming appointments."],
  ["Patient registration", "Add, edit, delete and search patient records with blood group and medical history."],
  ["Patient history", "One-click full record of a patient: appointments, prescriptions, labs, admissions and bills."],
  ["Doctor management", "Doctors with specialization, department and available days."],
  ["Staff management", "Nurses, receptionists, pharmacists, technicians etc. with shift, salary and active status."],
  ["Department management", "Departments with head, location and contact number."],
  ["Appointment booking", "Schedule, reschedule, complete or cancel appointments."],
  ["Double-booking prevention", "A doctor cannot be booked twice at the same date and time."],
  ["Medicine inventory", "Medicines with price, stock, reorder level, manufacturer and expiry."],
  ["Low-stock & expiry alerts", "Dashboard warns about low stock, medicines expiring in 60 days and expired ones."],
  ["Prescriptions", "Doctors prescribe medicine with dosage, quantity, duration and notes."],
  ["Pharmacy dispensing", "Dispense a prescription: stock is reduced, expired or insufficient stock is blocked, bill is created."],
  ["Room & bed management", "Rooms by type (General, Private, ICU, OT) with bed capacity, rate and live occupancy."],
  ["Patient admission", "Admit a patient to a room; prevents double admission and over-filling a room."],
  ["Patient discharge", "Discharge frees the bed and auto-generates a room-charge bill (days x rate)."],
  ["Laboratory tests", "Order tests, track Ordered / In Progress / Completed and record results and cost."],
  ["Billing & payments", "Invoices with Pending / Paid status and one-click 'Mark paid'."],
  ["Search & CSV export", "Search every module and download any module as a CSV file for Excel."],
];

// ------------------------------------------------------------- routing
async function refreshLookups() {
  const names = ["patients", "doctors", "departments", "medicines", "rooms"];
  const data = await Promise.all(names.map((n) => api("GET", "/" + n)));
  names.forEach((n, i) => (cache[n] = data[i]));
}

async function route() {
  const page = (location.hash || "#dashboard").slice(1);
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.hash === "#" + page));
  $("#actions").innerHTML = "";
  try {
    if (page === "dashboard") await dashboard();
    else if (page === "functions") functionsPage();
    else if (CONFIG[page]) await listView(page);
    else location.hash = "#dashboard";
  } catch (e) { $("#view").innerHTML = `<div class="card error">${esc(e.message)}</div>`; }
}
window.addEventListener("hashchange", () => token && route());

function functionsPage() {
  $("#title").textContent = "Hospital functions (20)";
  $("#view").innerHTML = `<div class="fn-grid">${FUNCTIONS.map(([t, d], i) =>
    `<div class="card"><b><span class="num">${i + 1}</span>${esc(t)}</b><p>${esc(d)}</p></div>`).join("")}</div>`;
}

async function dashboard() {
  $("#title").textContent = "Dashboard";
  const [s, al] = await Promise.all([api("GET", "/stats"), api("GET", "/alerts")]);
  const tiles = [["Patients", s.patients], ["Doctors", s.doctors], ["Active staff", s.staff], ["Departments", s.departments],
    ["Today's appointments", s.appointments_today], ["Admitted now", s.admitted_now], ["Free beds", `${s.beds_free} / ${s.beds_total}`],
    ["Pending lab tests", s.pending_lab_tests], ["Medicines", s.medicines], ["Low stock", s.low_stock, s.low_stock > 0],
    ["Revenue collected", money(s.revenue_paid)], ["Pending payments", money(s.revenue_pending)]];
  const list = (arr, f) => arr.length ? `<ul>${arr.map(f).join("")}</ul>` : `<span class="muted">None 🎉</span>`;
  $("#view").innerHTML = `<div class="stats">${tiles.map(([l, n, a]) => `<div class="card stat ${a ? "alert" : ""}"><div class="n">${esc(n)}</div><div class="l">${l}</div></div>`).join("")}</div>
  <div class="alerts">
    <div class="card"><h4>⚠️ Low stock</h4>${list(al.low_stock, (m) => `<li>${esc(m.name)} - ${m.stock} left (reorder at ${m.reorder_level})</li>`)}</div>
    <div class="card"><h4>⏳ Expiring within 60 days</h4>${list(al.expiring_soon, (m) => `<li>${esc(m.name)} - ${esc(m.expiry_date)}</li>`)}</div>
    <div class="card"><h4>⛔ Expired</h4>${list(al.expired, (m) => `<li>${esc(m.name)} - ${esc(m.expiry_date)} (${m.stock} in stock)</li>`)}</div>
  </div>
  <h3>Upcoming appointments</h3>
  ${s.upcoming.length ? `<div class="tablewrap"><table><tr><th>Date</th><th>Time</th><th>Patient</th><th>Doctor</th><th>Reason</th></tr>
  ${s.upcoming.map((a) => `<tr><td>${esc(a.date)}</td><td>${esc(a.time)}</td><td>${esc(a.patient_name)}</td><td>${esc(a.doctor_name)}</td><td>${esc(a.reason)}</td></tr>`).join("")}</table></div>`
      : `<div class="card empty">No upcoming appointments</div>`}`;
}

// ------------------------------------------------------------- generic list view
async function listView(res) {
  const c = CONFIG[res];
  $("#title").textContent = c.title;
  await refreshLookups();
  $("#actions").innerHTML = `<div class="toolbar"><input id="q" placeholder="Search…"><button class="btn" id="exp">⬇ Export CSV</button><button class="btn primary" id="add">+ Add ${esc(c.single)}</button></div>`;
  $("#add").onclick = () => openForm(res);
  $("#exp").onclick = () => exportCsv(res);
  $("#q").oninput = debounce((e) => renderTable(res, e.target.value), 250);
  await renderTable(res, "");
}

function cell(r, [k, , kind]) {
  const v = r[k];
  if (kind === "badge") return badge(v);
  if (kind === "money") return money(v);
  if (kind === "occ") return `${r.occupied}/${r.capacity}`;
  if (kind === "dispensed") return v ? badge("Dispensed") : badge("Pending");
  if (kind === "stock") return esc(v) + (v <= r.reorder_level ? " " + badge("Low") : "");
  if (kind === "expiry") {
    if (!v) return "";
    return esc(v) + (v < today() ? " " + badge("Expired") : v <= addDays(60) ? " " + badge("Soon") : "");
  }
  return esc(v);
}

async function renderTable(res, q) {
  const c = CONFIG[res];
  const rows = await api("GET", `/${res}?q=${encodeURIComponent(q)}`);
  $("#view").innerHTML = rows.length
    ? `<div class="tablewrap"><table><tr>${c.cols.map((x) => `<th>${x[1]}</th>`).join("")}<th></th></tr>
       ${rows.map((r) => `<tr data-id="${r.id}">${c.cols.map((x) => `<td>${cell(r, x)}</td>`).join("")}
       <td class="act">${c.extra ? c.extra(r) : ""} <button class="btn small" data-act="edit">Edit</button> <button class="btn small danger" data-act="del">Delete</button></td></tr>`).join("")}</table></div>`
    : `<div class="card empty">Nothing here yet.</div>`;
  $("#view").querySelectorAll("button[data-act]").forEach((b) => b.onclick = () => {
    const row = rows.find((r) => r.id == b.closest("tr").dataset.id);
    rowAction(res, b.dataset.act, row, q);
  });
}

async function rowAction(res, act, row, q) {
  const c = CONFIG[res];
  const run = async (fn, msg) => { try { const r = await fn(); toast(typeof msg === "function" ? msg(r) : msg); await refreshLookups(); renderTable(res, q); } catch (e) { toast(e.message); } };
  if (act === "edit") return openForm(res, row);
  if (act === "del") {
    if (!confirm(`Delete this ${c.single.toLowerCase()}? Related records may be removed too.`)) return;
    return run(() => api("DELETE", `/${res}/${row.id}`), "Deleted");
  }
  if (act === "history") return showHistory(row.id);
  if (act === "pay") return run(() => api("POST", `/invoices/${row.id}/pay`), "Invoice marked as paid");
  if (act === "dispense") {
    if (!confirm(`Dispense ${row.quantity} x ${row.medicine_name}? Stock will be reduced and a bill created.`)) return;
    return run(() => api("POST", `/prescriptions/${row.id}/dispense`), (r) => `Dispensed. Invoice #${r.invoice_id} created.`);
  }
  if (act === "discharge") {
    if (!confirm(`Discharge ${row.patient_name}? The bed will be freed and a room bill created.`)) return;
    return run(() => api("POST", `/admissions/${row.id}/discharge`), (r) => `Discharged after ${r.days} day(s). Invoice #${r.invoice_id} created.`);
  }
}

// ------------------------------------------------------------- forms
function formModal(title, fields, row, submit) {
  $("#modalTitle").textContent = title;
  $("#modalErr").textContent = "";
  $("#modalFields").innerHTML = fields.map((f) => {
    let val = row ? row[f.k] ?? "" : f.def !== undefined ? (typeof f.def === "function" ? f.def() : f.def) : "";
    if (!row && f.opts && f.req && f.def === undefined && /status/.test(f.k)) val = f.opts[0].v;
    const attrs = `name="${f.k}" ${f.req ? "required" : ""}`;
    let input;
    if (f.opts) input = `<select ${attrs}>${f.req && val !== "" ? "" : '<option value=""></option>'}${f.opts.map((o) => `<option value="${esc(o.v)}" ${String(o.v) === String(val) ? "selected" : ""}>${esc(o.t)}</option>`).join("")}</select>`;
    else if (f.type === "textarea") input = `<textarea ${attrs} rows="3">${esc(val)}</textarea>`;
    else input = `<input ${attrs} type="${f.type || "text"}" ${f.step ? `step="${f.step}"` : ""} ${f.type === "number" ? `min="${f.min ?? 0}"` : ""} value="${esc(val)}">`;
    return `<label>${esc(f.l)}${input}</label>`;
  }).join("");
  const dlg = $("#modal");
  $("#modalCancel").onclick = () => dlg.close();
  $("#modalForm").onsubmit = async (e) => {
    e.preventDefault();
    try { await submit(Object.fromEntries(new FormData(e.target))); dlg.close(); }
    catch (err) { $("#modalErr").textContent = err.message; }
  };
  dlg.showModal();
}

function openForm(res, row) {
  const c = CONFIG[res];
  formModal((row ? "Edit " : "New ") + c.single, c.fields(), row, async (body) => {
    await api(row ? "PUT" : "POST", `/${res}${row ? "/" + row.id : ""}`, body);
    toast("Saved"); route();
  });
}

// ------------------------------------------------------------- history + export
async function showHistory(pid) {
  const h = await api("GET", `/patients/${pid}/history`);
  const p = h.patient;
  const tbl = (rows, cols) => rows.length
    ? `<div class="tablewrap"><table><tr>${cols.map((c) => `<th>${c[1]}</th>`).join("")}</tr>${rows.map((r) => `<tr>${cols.map((c) => `<td>${cell(r, c)}</td>`).join("")}</tr>`).join("")}</table></div>`
    : `<span class="muted">No records</span>`;
  $("#histBody").innerHTML = `<h3>📋 ${esc(p.name)} <small class="muted">#${p.id} · ${esc(p.age ?? "?")} yrs · ${esc(p.gender ?? "")} · ${esc(p.blood_group ?? "")}</small></h3>
    <p class="muted">${esc(p.phone ?? "")} ${esc(p.address ?? "")}<br>Medical history: ${esc(p.medical_history || "-")}</p>
    <h4>Appointments</h4>${tbl(h.appointments, [["date", "Date"], ["time", "Time"], ["doctor_name", "Doctor"], ["reason", "Reason"], ["status", "Status", "badge"]])}
    <h4>Prescriptions</h4>${tbl(h.prescriptions, [["date", "Date"], ["medicine_name", "Medicine"], ["quantity", "Qty"], ["dosage", "Dosage"], ["dispensed", "Dispensed", "dispensed"]])}
    <h4>Lab tests</h4>${tbl(h.lab_tests, [["date", "Date"], ["test_name", "Test"], ["result", "Result"], ["status", "Status", "badge"]])}
    <h4>Admissions</h4>${tbl(h.admissions, [["room_number", "Room"], ["admit_date", "Admitted"], ["discharge_date", "Discharged"], ["status", "Status", "badge"]])}
    <h4>Bills</h4>${tbl(h.invoices, [["id", "#"], ["description", "Description"], ["amount", "Amount", "money"], ["status", "Status", "badge"]])}`;
  $("#histClose").onclick = () => $("#hist").close();
  $("#hist").showModal();
}

async function exportCsv(res) {
  const r = await fetch(`/api/${res}/export`, { headers: { Authorization: "Bearer " + token } });
  if (!r.ok) return toast("Export failed");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await r.blob()); a.download = res + ".csv"; a.click();
  URL.revokeObjectURL(a.href);
}

function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

// ------------------------------------------------------------- boot
(async () => {
  if (token) { try { await api("GET", "/me"); return start(); } catch { /* fall through */ } }
  $("#login").classList.remove("hidden");
})();
