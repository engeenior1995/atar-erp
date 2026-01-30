# app.py — FULL Atar ERP with Footer & Social Links
import streamlit as st
import sqlite3
import pandas as pd
import hashlib
import json
import os
from datetime import date
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

# -------------------------------
# DATABASE SETUP
# -------------------------------
DB_FILE = "atar.db"
if not os.path.exists("exports"):
    os.mkdir("exports")

def get_conn():
    conn = sqlite3.connect(DB_FILE, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = 1")
    return conn

def init_db():
    conn = get_conn()
    cur = conn.cursor()
    # USERS
    cur.execute("""CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE,
        password TEXT,
        role TEXT
    )""")
    # VENDORS
    cur.execute("""CREATE TABLE IF NOT EXISTS vendors (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT,
        type TEXT,
        payable REAL DEFAULT 0
    )""")
    # PURCHASES
    cur.execute("""CREATE TABLE IF NOT EXISTS purchases (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vendor_id INTEGER,
        item TEXT,
        quantity REAL,
        cost REAL,
        date TEXT,
        FOREIGN KEY(vendor_id) REFERENCES vendors(id)
    )""")
    # FINISHED PRODUCTS
    cur.execute("""CREATE TABLE IF NOT EXISTS finished_products (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT,
        batch_size INTEGER,
        cost_per_unit REAL DEFAULT 0,
        total_qty INTEGER DEFAULT 0
    )""")
    # MANUFACTURING
    cur.execute("""CREATE TABLE IF NOT EXISTS manufacturing (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_id INTEGER,
        date TEXT,
        batch_qty INTEGER,
        raw_used TEXT,
        total_cost REAL,
        FOREIGN KEY(product_id) REFERENCES finished_products(id)
    )""")
    # SALES
    cur.execute("""CREATE TABLE IF NOT EXISTS sales (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_id INTEGER,
        qty INTEGER,
        sale_price REAL,
        tax REAL DEFAULT 0,
        courier_cost REAL DEFAULT 0,
        source TEXT DEFAULT 'Manual',
        date TEXT,
        user_id INTEGER,
        shopify_order_id TEXT,
        courier_tracking_id TEXT,
        FOREIGN KEY(product_id) REFERENCES finished_products(id),
        FOREIGN KEY(user_id) REFERENCES users(id)
    )""")
    # EXPENSES
    cur.execute("""CREATE TABLE IF NOT EXISTS expenses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        type TEXT,
        amount REAL,
        date TEXT,
        user_id INTEGER,
        FOREIGN KEY(user_id) REFERENCES users(id)
    )""")
    conn.commit()
    conn.close()

init_db()

# -------------------------------
# SECURITY & AUTH
# -------------------------------
def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def login_user(username, password):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT id, role FROM users WHERE username=? AND password=?",
                (username, hash_password(password)))
    user = cur.fetchone()
    conn.close()
    return user

def create_user(username, password, role):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("INSERT INTO users (username, password, role) VALUES (?, ?, ?)",
                (username, hash_password(password), role))
    conn.commit()
    conn.close()

# -------------------------------
# AUTO-CREATE ADMIN
# -------------------------------
conn = get_conn()
cur = conn.cursor()
cur.execute("SELECT * FROM users WHERE username='admin'")
if not cur.fetchone():
    create_user("admin", "admin123", "Admin")
conn.close()

# -------------------------------
# VENDOR FUNCTIONS
# -------------------------------
def add_vendor(name, vtype):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("INSERT INTO vendors (name, type) VALUES (?, ?)", (name, vtype))
    conn.commit()
    conn.close()

def get_vendors():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM vendors")
    data = cur.fetchall()
    conn.close()
    return data

# -------------------------------
# PURCHASE FUNCTIONS
# -------------------------------
def add_purchase(vendor_id, item, qty, cost):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("INSERT INTO purchases (vendor_id, item, quantity, cost, date) VALUES (?, ?, ?, ?, ?)",
                (vendor_id, item, qty, cost, str(date.today())))
    cur.execute("UPDATE vendors SET payable = payable + ? WHERE id=?", (cost, vendor_id))
    conn.commit()
    conn.close()

# -------------------------------
# FINISHED PRODUCTS
# -------------------------------
def add_finished_product(name, batch_size):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("INSERT INTO finished_products (name, batch_size) VALUES (?, ?)", (name, batch_size))
    conn.commit()
    conn.close()

def get_finished_products():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM finished_products")
    data = cur.fetchall()
    conn.close()
    return data

def update_finished_qty(product_id, qty_change):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT total_qty FROM finished_products WHERE id=?", (product_id,))
    old_qty = cur.fetchone()[0]
    new_qty = old_qty + qty_change
    cur.execute("UPDATE finished_products SET total_qty=? WHERE id=?", (new_qty, product_id))
    conn.commit()
    conn.close()

# -------------------------------
# MANUFACTURING ENGINE
# -------------------------------
def manufacture_product(product_id, batch_qty, recipe):
    conn = get_conn()
    cur = conn.cursor()
    # Check raw material availability
    for item, qty_per_unit in recipe.items():
        required = qty_per_unit * batch_qty
        cur.execute("SELECT SUM(quantity) FROM purchases WHERE item=?", (item,))
        available = cur.fetchone()[0] or 0
        if available < required:
            conn.close()
            return f"Not enough {item}. Available: {available}, Required: {required}"

    raw_used = {}
    total_cost = 0
    for item, qty_per_unit in recipe.items():
        required = qty_per_unit * batch_qty
        cur.execute("SELECT id, quantity, cost FROM purchases WHERE item=? ORDER BY date", (item,))
        rows = cur.fetchall()
        remaining = required
        for r in rows:
            pid, qty, cost = r
            if remaining <= 0:
                break
            used = min(qty, remaining)
            remaining -= used
            new_qty = qty - used
            cur.execute("UPDATE purchases SET quantity=? WHERE id=?", (new_qty, pid))
            total_cost += (cost/qty)*used if qty !=0 else 0
            raw_used[item] = raw_used.get(item, 0) + used

    cur.execute("SELECT total_qty, cost_per_unit FROM finished_products WHERE id=?", (product_id,))
    row = cur.fetchone()
    old_qty = row[0]
    new_total_qty = old_qty + batch_qty
    new_cost_per_unit = total_cost / batch_qty

    cur.execute("UPDATE finished_products SET total_qty=?, cost_per_unit=? WHERE id=?",
                (new_total_qty, new_cost_per_unit, product_id))

    cur.execute("INSERT INTO manufacturing (product_id, date, batch_qty, raw_used, total_cost) VALUES (?, ?, ?, ?, ?)",
                (product_id, str(date.today()), batch_qty, json.dumps(raw_used), total_cost))

    conn.commit()
    conn.close()
    return f"Batch manufactured successfully. Total cost: {total_cost:.2f}, Cost per unit: {new_cost_per_unit:.2f}"

# -------------------------------
# SALES & EXPENSES
# -------------------------------
def add_sale(product_id, qty, sale_price, tax=0, courier_cost=0, user_id=1):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT total_qty FROM finished_products WHERE id=?", (product_id,))
    available = cur.fetchone()[0]
    if available < qty:
        conn.close()
        return f"Not enough inventory. Available: {available}, Requested: {qty}"

    update_finished_qty(product_id, -qty)
    cur.execute("INSERT INTO sales (product_id, qty, sale_price, tax, courier_cost, date, user_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (product_id, qty, sale_price, tax, courier_cost, str(date.today()), user_id))
    conn.commit()
    cur.execute("SELECT MAX(id) FROM sales")
    last_id = cur.fetchone()[0]
    conn.close()
    return last_id

def add_expense(exp_type, amount, user_id=1):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("INSERT INTO expenses (type, amount, date, user_id) VALUES (?, ?, ?, ?)",
                (exp_type, amount, str(date.today()), user_id))
    conn.commit()
    conn.close()

# -------------------------------
# PDF INVOICE
# -------------------------------
def generate_invoice(sale_id):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""SELECT s.id, s.date, s.qty, s.sale_price, s.tax, s.courier_cost, u.username, f.name
                   FROM sales s
                   JOIN users u ON s.user_id = u.id
                   JOIN finished_products f ON s.product_id = f.id
                   WHERE s.id=?""", (sale_id,))
    sale = cur.fetchone()
    if not sale:
        return None

    filename = f"exports/invoice_{sale_id}.pdf"
    c = canvas.Canvas(filename, pagesize=A4)
    width, height = A4
    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, height-50, "Atar Business ERP Invoice")
    c.setFont("Helvetica", 12)
    c.drawString(50, height-80, f"Invoice ID: {sale[0]}")
    c.drawString(50, height-100, f"Date: {sale[1]}")
    c.drawString(50, height-120, f"User: {sale[6]}")
    c.drawString(50, height-160, f"Product: {sale[7]}")
    c.drawString(50, height-180, f"Quantity: {sale[2]}")
    c.drawString(50, height-200, f"Sale Price: {sale[3]:.2f}")
    c.drawString(50, height-220, f"Tax: {sale[4]:.2f}")
    c.drawString(50, height-240, f"Courier Cost: {sale[5]:.2f}")
    total_amount = sale[3] + sale[4] + sale[5]
    c.setFont("Helvetica-Bold", 14)
    c.drawString(50, height-280, f"Total Amount: {total_amount:.2f}")
    c.save()
    return filename

# -------------------------------
# STREAMLIT UI
# -------------------------------
st.set_page_config(page_title="Atar ERP", layout="wide")

# ---------------- Login using session_state ----------------
if "user_logged_in" not in st.session_state:
    st.session_state["user_logged_in"] = False
    st.session_state["user_id"] = None
    st.session_state["role"] = None

if not st.session_state["user_logged_in"]:
    st.title("🔐 Login")
    username = st.text_input("Username")
    password = st.text_input("Password", type="password")
    if st.button("Login"):
        user = login_user(username, password)
        if user:
            st.session_state["user_logged_in"] = True
            st.session_state["user_id"] = user[0]
            st.session_state["role"] = user[1]
            st.success(f"Welcome {username}!")
        else:
            st.error("Invalid credentials")
else:
    # ---------------- Sidebar & Menu ----------------
    st.sidebar.success(f"Logged in as {st.session_state['role']}")
    menu = st.sidebar.selectbox("Menu", ["Dashboard", "Vendors", "Purchases", "Manufacturing", "Sales", "Expenses", "Reports"])
    user_id = st.session_state["user_id"]

    # ---------------- Dashboard ----------------
    if menu == "Dashboard":
        st.header("📊 Dashboard")
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("SELECT SUM(sale_price) FROM sales")
        total_sales = cur.fetchone()[0] or 0
        cur.execute("SELECT SUM(amount) FROM expenses")
        total_expenses = cur.fetchone()[0] or 0
        cur.execute("SELECT SUM(total_cost) FROM manufacturing")
        raw_cost = cur.fetchone()[0] or 0
        net_profit = total_sales - (raw_cost + total_expenses)
        st.metric("Total Sales", f"{total_sales:,.2f}")
        st.metric("Raw Material Cost", f"{raw_cost:,.2f}")
        st.metric("Expenses", f"{total_expenses:,.2f}")
        st.metric("Net Profit", f"{net_profit:,.2f}")

    # ---------------- Vendors ----------------
    elif menu == "Vendors":
        st.header("🏢 Vendors")
        name = st.text_input("Vendor Name")
        vtype = st.text_input("Vendor Type")
        if st.button("Add Vendor"):
            add_vendor(name, vtype)
            st.success("Vendor added")
        vendors = get_vendors()
        st.table(vendors)

    # ---------------- Purchases ----------------
    elif menu == "Purchases":
        st.header("📦 Add Raw Material Purchase")
        vendors = get_vendors()
        vendor_dict = {f"{v[1]} ({v[2]})": v[0] for v in vendors}
        if vendors:
            selected_vendor = st.selectbox("Select Vendor", list(vendor_dict.keys()))
        item = st.text_input("Item Name")
        qty = st.number_input("Quantity", min_value=1)
        cost = st.number_input("Cost", min_value=0.0)
        if st.button("Add Purchase"):
            if vendors:
                add_purchase(vendor_dict[selected_vendor], item, qty, cost)
                st.success("Purchase added")
            else:
                st.warning("Please add a vendor first!")

    # ---------------- Manufacturing ----------------
    elif menu == "Manufacturing":
        st.header("🏭 Manufacturing")
        products = get_finished_products()
        prod_dict = {f"{p[1]} (Qty: {p[4]})": p[0] for p in products}
        if products:
            selected = st.selectbox("Select Product", list(prod_dict.keys()))
        batch_qty = st.number_input("Batch Quantity", min_value=1)
        recipe = {"Oil":50, "Bottle":1, "Inner Box":1, "Outer Box":1}
        if st.button("Manufacture"):
            if products:
                result = manufacture_product(prod_dict[selected], batch_qty, recipe)
                st.success(result)
            else:
                st.warning("Please add a finished product first!")

    # ---------------- Sales ----------------
    elif menu == "Sales":
        st.header("🛒 Record Sale")
        products = get_finished_products()
        prod_dict = {f"{p[1]} (Qty: {p[4]})": p[0] for p in products}
        if products:
            selected = st.selectbox("Select Product", list(prod_dict.keys()))
        qty = st.number_input("Quantity Sold", min_value=1)
        price = st.number_input("Sale Price", min_value=0.0)
        tax = st.number_input("Tax", min_value=0.0)
        courier_cost = st.number_input("Courier Cost", min_value=0.0)
        if st.button("Add Sale"):
            if products:
                sale_id = add_sale(prod_dict[selected], qty, price, tax, courier_cost, user_id)
                st.success("Sale recorded")
                invoice_file = generate_invoice(sale_id)
                if invoice_file:
                    st.download_button("📄 Download Invoice PDF", invoice_file)
            else:
                st.warning("No products available!")

    # ---------------- Expenses ----------------
    elif menu == "Expenses":
        st.header("💸 Record Expense")
        etype = st.selectbox("Expense Type", ["Courier", "Ads", "Overheads", "Tax"])
        amount = st.number_input("Amount", min_value=0.0)
        if st.button("Add Expense"):
            add_expense(etype, amount, user_id)
            st.success("Expense recorded")

    # ---------------- Reports ----------------
    elif menu == "Reports":
        st.header("📑 Reports")
        if st.button("Export Sales CSV"):
            df = pd.read_sql_query("SELECT * FROM sales", get_conn())
            file = "exports/sales_report.csv"
            df.to_csv(file, index=False)
            st.success(f"Sales report saved: {file}")
        if st.button("Export Inventory CSV"):
            df = pd.read_sql_query("SELECT * FROM finished_products", get_conn())
            file = "exports/inventory_report.csv"
            df.to_csv(file, index=False)
            st.success(f"Inventory report saved: {file}")
        if st.button("Export Profit CSV"):
            conn = get_conn()
            sales = pd.read_sql_query("SELECT SUM(sale_price) as total_sales FROM sales", conn)["total_sales"][0] or 0
            expenses = pd.read_sql_query("SELECT SUM(amount) as total_expenses FROM expenses", conn)["total_expenses"][0] or 0
            raw_cost = pd.read_sql_query("SELECT SUM(total_cost) as raw_cost FROM manufacturing", conn)["raw_cost"][0] or 0
            net_profit = sales - (raw_cost + expenses)
            df = pd.DataFrame([{"Total Sales": sales, "Raw Cost": raw_cost, "Expenses": expenses, "Net Profit": net_profit}])
            file = "exports/profit_report.csv"
            df.to_csv(file, index=False)
            st.success(f"Profit report saved: {file}")

# ---------------- Footer ----------------
st.markdown("---")
st.markdown("Developed by **Muhammad Zarq Ali**")
st.markdown("[LinkedIn](https://www.linkedin.com/in/muhammad-zarq-ali/) | [GitHub](https://github.com/muhammad-zarq-ali)")
st.markdown("© 2024 Atar Business ERP")

