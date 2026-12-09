import streamlit as st
import sqlite3
import pandas as pd
from datetime import datetime
import os
import uuid
import json
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

# ---------- CONFIG & BRANDING ----------
st.set_page_config(page_title="SGA Excess Inventory", page_icon="📦", layout="wide")

try:
    st.image("SGA New Logo resized 9 13 24.jpg", width=250)
except:
    st.title("SGA Excess Inventory")

st.markdown("""
<style>
    .stApp { background-color: #f4f6f9; }
    h1, h2, h3 { color: #0a2540; }
    .stButton>button { background-color: #0a2540; color: white; border-radius: 6px; }
    .stButton>button:hover { background-color: #1a365d; }
</style>
""", unsafe_allow_html=True)
# ---------- SIMPLE PASSWORD ----------
def check_password():
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False
    if not st.session_state.authenticated:
        st.subheader("Sales Team Login")
        pwd = st.text_input("Password", type="password")
        if st.button("Enter"):
            if pwd == st.secrets["password"]:
                st.session_state.authenticated = True
                st.rerun()
            else:
                st.error("Incorrect password")
        st.stop()

check_password()

# ---------- SETUP ----------
UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)
DB_PATH = "excess_inventory.db"

EMAIL_ENABLED = False
SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT = 587
SENDER_EMAIL = "your-email@company.com"
SENDER_PASSWORD = "your-app-password"
NOTIFY_EMAILS = ["sales@company.com"]

def send_email(subject, body):
    if not EMAIL_ENABLED:
        return
    try:
        msg = MIMEMultipart()
        msg["From"] = SENDER_EMAIL
        msg["To"] = ", ".join(NOTIFY_EMAILS)
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain"))
        server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
        server.starttls()
        server.login(SENDER_EMAIL, SENDER_PASSWORD)
        server.send_message(msg)
        server.quit()
    except Exception as e:
        st.warning(f"Email failed: {e}")

def get_db():
    return sqlite3.connect(DB_PATH, check_same_thread=False)

def init_db():
    conn = get_db()
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS inventory (
        id TEXT PRIMARY KEY,
        part_number TEXT,
        brand TEXT,
        description TEXT,
        condition TEXT,
        quantity INTEGER,
        location TEXT,
        notes TEXT,
        internal_notes TEXT,
        price REAL,
        images TEXT,
        added_date TEXT,
        status TEXT DEFAULT 'available'
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS sold_history (
        id TEXT PRIMARY KEY,
        part_number TEXT,
        brand TEXT,
        description TEXT,
        condition TEXT,
        quantity INTEGER,
        location TEXT,
        notes TEXT,
        internal_notes TEXT,
        price REAL,
        images TEXT,
        sold_date TEXT,
        sold_by TEXT,
        sale_notes TEXT
    )''')
    conn.commit()
    conn.close()

init_db()

# Extra safety: make sure tables exist before the UI runs
try:
    conn = get_db()
    conn.execute("SELECT 1 FROM inventory LIMIT 1")
    conn.close()
except:
    init_db()  # Re-create if something went wrong

def save_images(uploaded_files):
    paths = []
    if uploaded_files:
        for f in uploaded_files:
            ext = f.name.split('.')[-1].lower()
            if ext in ["jpg", "jpeg", "png", "webp"]:
                filename = f"{uuid.uuid4()}.{ext}"
                path = os.path.join(UPLOAD_DIR, filename)
                with open(path, "wb") as out:
                    out.write(f.getbuffer())
                paths.append(path)
    return paths

def add_item(part_number, brand, description, condition, quantity, location, notes, internal_notes, price, image_paths):
    conn = get_db()
    c = conn.cursor()
    item_id = str(uuid.uuid4())
    c.execute('''INSERT INTO inventory 
                 (id, part_number, brand, description, condition, quantity, location, notes, internal_notes, price, images, added_date, status)
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
              (item_id, part_number, brand, description, condition, quantity, location, notes, internal_notes, price,
               json.dumps(image_paths), datetime.now().strftime("%Y-%m-%d %H:%M"), "available"))
    conn.commit()
    conn.close()
    send_email(f"New Excess Item: {part_number}", 
               f"Part: {part_number}\nBrand: {brand}\nCondition: {condition}\nQty: {quantity}\nLocation: {location}")

def get_available(search="", condition_filter=None, location_filter=None):
    conn = get_db()
    query = "SELECT * FROM inventory WHERE status = 'available'"
    params = []
    if search:
        query += """ AND (part_number LIKE ? OR brand LIKE ? OR description LIKE ? 
                      OR location LIKE ? OR notes LIKE ? OR internal_notes LIKE ?)"""
        s = f"%{search}%"
        params = [s] * 6
    if condition_filter and condition_filter != "All":
        query += " AND condition = ?"
        params.append(condition_filter)
    if location_filter and location_filter != "All":
        query += " AND location = ?"
        params.append(location_filter)
    df = pd.read_sql_query(query, conn, params=params)
    conn.close()
    return df

def get_distinct_locations():
    try:
        conn = get_db()
        df = pd.read_sql_query(
            "SELECT DISTINCT location FROM inventory WHERE status = 'available' AND location IS NOT NULL AND location != ''",
            conn
        )
        conn.close()
        locs = sorted(df["location"].dropna().tolist())
        return ["All"] + locs
    except Exception:
        # Table doesn't exist yet or DB is empty — return a safe default
        return ["All"]

def update_quantity(item_id, new_qty):
    if new_qty < 1:
        # Auto-remove if quantity hits 0
        mark_sold(item_id, "System", "Quantity reduced to 0", sold_qty=0, force_delete=True)
        return
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE inventory SET quantity = ? WHERE id = ?", (new_qty, item_id))
    conn.commit()
    conn.close()

def mark_sold(item_id, sold_by, sale_notes, sold_qty=None, force_delete=False):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM inventory WHERE id = ?", (item_id,))
    item = c.fetchone()
    if not item:
        conn.close()
        return
    current_qty = item[5]
    if sold_qty is None or sold_qty <= 0:
        sold_qty = current_qty
    sold_qty = min(sold_qty, current_qty)

    # Record in sold history
    hist_id = str(uuid.uuid4())
    c.execute('''INSERT INTO sold_history 
                 (id, part_number, brand, description, condition, quantity, location, notes, internal_notes, price, images, sold_date, sold_by, sale_notes)
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
              (hist_id, item[1], item[2], item[3], item[4], sold_qty, item[6], item[7], item[8], item[9], item[10],
               datetime.now().strftime("%Y-%m-%d %H:%M"), sold_by, sale_notes))

    remaining = current_qty - sold_qty
    if remaining <= 0 or force_delete:
        c.execute("DELETE FROM inventory WHERE id = ?", (item_id,))
    else:
        c.execute("UPDATE inventory SET quantity = ? WHERE id = ?", (remaining, item_id))

    conn.commit()
    conn.close()
    send_email(f"Item Sold: {item[1]}", 
               f"Part {item[1]} ({item[2]}) — Qty sold: {sold_qty} by {sold_by}.\nNotes: {sale_notes}")

def update_item(item_id, part_number, brand, description, condition, quantity, location, notes, internal_notes, price, image_paths=None):
    conn = get_db()
    c = conn.cursor()
    if image_paths is not None:
        c.execute('''UPDATE inventory SET part_number=?, brand=?, description=?, condition=?, quantity=?, 
                     location=?, notes=?, internal_notes=?, price=?, images=? WHERE id=?''',
                  (part_number, brand, description, condition, quantity, location, notes, internal_notes, price, json.dumps(image_paths), item_id))
    else:
        c.execute('''UPDATE inventory SET part_number=?, brand=?, description=?, condition=?, quantity=?, 
                     location=?, notes=?, internal_notes=?, price=? WHERE id=?''',
                  (part_number, brand, description, condition, quantity, location, notes, internal_notes, price, item_id))
    conn.commit()
    conn.close()

def get_sold():
    conn = get_db()
    df = pd.read_sql_query("SELECT * FROM sold_history ORDER BY sold_date DESC", conn)
    conn.close()
    return df

# ---------- UI ----------
st.title("Excess Inventory Clearance")
st.caption("Sales team tool")

tab1, tab2, tab3 = st.tabs(["📋 Available", "➕ Add Item", "📜 Sold History"])

# --- Available ---
with tab1:
    # Filters
    col_f1, col_f2, col_f3 = st.columns(3)
    with col_f1:
        condition_filter = st.selectbox("Condition", ["All", "New", "Used", "Incomplete"], key="cond_filter")
    with col_f2:
        locations = get_distinct_locations()
        location_filter = st.selectbox("Location", locations, key="loc_filter")
    with col_f3:
        search = st.text_input("🔍 Search part #, brand, description, location, notes...")

    df = get_available(search, condition_filter, location_filter)

    # Stats dashboard
    if not df.empty:
        total_items = len(df)
        total_qty = int(df["quantity"].sum())
        total_value = (df["price"].fillna(0) * df["quantity"]).sum()
        st.markdown(f"""
        **📊 Snapshot:** {total_items} items • {total_qty} total units • Estimated value: **${total_value:,.2f}**
        """)
    else:
        st.info("No items match the current filters.")

    col_export, _ = st.columns([1, 4])
    with col_export:
        if not df.empty:
            csv = df.to_csv(index=False).encode('utf-8')
            st.download_button("📥 Export Available (CSV)", csv, "available_inventory.csv", "text/csv")

    if not df.empty:
        st.write(f"**{len(df)} item(s)**")
        for _, row in df.iterrows():
            images = json.loads(row["images"]) if row["images"] else []
            with st.container(border=True):
                cols = st.columns([1.2, 3, 1.5])
                with cols[0]:
                    if images:
                        st.image(images[0], width=140)
                        if len(images) > 1:
                            with st.expander(f"+{len(images)-1} more"):
                                for img in images[1:]:
                                    st.image(img, width=120)
                    else:
                        st.write("📷 No photo")
                with cols[1]:
                    st.subheader(row["part_number"] or "—")
                    st.write(f"**{row['brand'] or ''}** — {row['description'] or ''}")
                    st.write(f"Condition: **{row['condition']}** | Location: **{row['location'] or '—'}**")
                    if row["price"]:
                        st.write(f"Asking: **${row['price']:.2f}**")
                    if row["notes"]:
                        st.caption(f"Notes: {row['notes']}")
                    if row["internal_notes"]:
                        st.caption(f"🔒 Internal: {row['internal_notes']}")
                with cols[2]:
                    # Quantity adjust
                    qcol1, qcol2, qcol3 = st.columns(3)
                    with qcol1:
                        if st.button("➖", key=f"minus_{row['id']}"):
                            update_quantity(row["id"], row["quantity"] - 1)
                            st.rerun()
                    with qcol2:
                        st.write(f"**{row['quantity']}**")
                    with qcol3:
                        if st.button("➕", key=f"plus_{row['id']}"):
                            update_quantity(row["id"], row["quantity"] + 1)
                            st.rerun()

                    # Edit button
                    if st.button("✏️ Edit", key=f"edit_{row['id']}"):
                        st.session_state.edit_id = row["id"]
                        st.rerun()

                    # Mark Sold form (partial quantity)
                    with st.form(key=f"sold_{row['id']}"):
                        sold_by = st.text_input("Sold by", key=f"by_{row['id']}")
                        sale_notes = st.text_input("Sale notes", key=f"sn_{row['id']}")
                        sold_qty = st.number_input("Qty sold", min_value=1, max_value=int(row["quantity"]), value=int(row["quantity"]), key=f"qty_{row['id']}")
                        if st.form_submit_button("✅ Mark Sold"):
                            if sold_by.strip():
                                mark_sold(row["id"], sold_by, sale_notes, sold_qty)
                                st.success("Marked sold!")
                                st.rerun()
                            else:
                                st.error("Enter who sold it")

# Edit form (shown when an item is selected for editing)
if "edit_id" in st.session_state and st.session_state.edit_id:
    edit_id = st.session_state.edit_id
    conn = get_db()
    edit_row = pd.read_sql_query("SELECT * FROM inventory WHERE id = ?", conn, params=(edit_id,))
    conn.close()
    if not edit_row.empty:
        er = edit_row.iloc[0]
        st.subheader(f"✏️ Editing: {er['part_number']}")
        with st.form("edit_form"):
            c1, c2 = st.columns(2)
            with c1:
                e_part = st.text_input("Part Number *", value=er["part_number"] or "")
                e_brand = st.text_input("Brand / Manufacturer", value=er["brand"] or "")
                e_condition = st.selectbox("Condition *", ["New", "Used", "Incomplete"], index=["New", "Used", "Incomplete"].index(er["condition"]) if er["condition"] in ["New", "Used", "Incomplete"] else 0)
                e_quantity = st.number_input("Quantity", min_value=1, value=int(er["quantity"]))
            with c2:
                e_location = st.text_input("Location", value=er["location"] or "")
                e_price = st.number_input("Asking Price", min_value=0.0, value=float(er["price"] or 0.0), step=0.01)
            e_description = st.text_area("Description", value=er["description"] or "")
            e_notes = st.text_area("Notes (visible to sales)", value=er["notes"] or "")
            e_internal = st.text_area("Internal Notes (private)", value=er["internal_notes"] or "")
            e_uploaded = st.file_uploader("Replace / Add Photos (leave empty to keep existing)", type=["jpg", "jpeg", "png", "webp"], accept_multiple_files=True, key="edit_upload")

            col_save, col_cancel = st.columns(2)
            with col_save:
                if st.form_submit_button("💾 Save Changes", type="primary"):
                    if not e_part.strip():
                        st.error("Part number is required")
                    else:
                        new_paths = None
                        if e_uploaded:
                            new_paths = save_images(e_uploaded)
                        update_item(edit_id, e_part.strip(), e_brand, e_description, e_condition, int(e_quantity),
                                    e_location, e_notes, e_internal, e_price if e_price > 0 else None, new_paths)
                        st.success("Item updated!")
                        del st.session_state.edit_id
                        st.rerun()
            with col_cancel:
                if st.form_submit_button("Cancel"):
                    del st.session_state.edit_id
                    st.rerun()
    else:
        del st.session_state.edit_id

# --- Add Item ---
with tab2:
    with st.form("add_form", clear_on_submit=True):
        st.subheader("Add Excess Item")
        c1, c2 = st.columns(2)
        with c1:
            part_number = st.text_input("Part Number *")
            brand = st.text_input("Brand / Manufacturer")
            condition = st.selectbox("Condition *", ["New", "Used", "Incomplete"])
            quantity = st.number_input("Quantity", min_value=1, value=1)
        with c2:
            location = st.text_input("Location")
            price = st.number_input("Asking Price", min_value=0.0, value=0.0, step=0.01)
        description = st.text_area("Description")
        notes = st.text_area("Notes (visible to sales)")
        internal_notes = st.text_area("Internal Notes (private)")
        uploaded_files = st.file_uploader("Photos", type=["jpg", "jpeg", "png", "webp"], accept_multiple_files=True)
        
        if st.form_submit_button("Add to Inventory", type="primary"):
            if not part_number.strip():
                st.error("Part number is required")
            else:
                paths = save_images(uploaded_files)
                add_item(part_number.strip(), brand, description, condition, int(quantity), 
                         location, notes, internal_notes, price if price > 0 else None, paths)
                st.success("Item added!")
                st.rerun()

# --- Sold History ---
with tab3:
    sold_df = get_sold()
    if not sold_df.empty:
        csv_sold = sold_df.to_csv(index=False).encode('utf-8')
        st.download_button("📥 Export Sold History (CSV)", csv_sold, "sold_history.csv", "text/csv")
        st.dataframe(sold_df[["sold_date", "part_number", "brand", "description", "condition", 
                              "quantity", "location", "sold_by", "sale_notes", "price"]], 
                     use_container_width=True, hide_index=True)
    else:
        st.info("No sold items yet.")
