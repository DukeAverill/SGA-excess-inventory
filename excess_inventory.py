import streamlit as st
import sqlite3
import pandas as pd
from datetime import datetime
from PIL import Image
import os
import uuid
# ---------- CONFIG & BRANDING ----------
st.set_page_config(page_title="SGA Excess Inventory", page_icon="📦", layout="wide")

# Display logo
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
PASSWORD = "Sgallc#2026"  # ← Change this to whatever password you want

def check_password():
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False

    if not st.session_state.authenticated:
        st.subheader("Sales Team Login")
        pwd = st.text_input("Password", type="password")
        if st.button("Enter"):
            if pwd == PASSWORD:
                st.session_state.authenticated = True
                st.rerun()
            else:
                st.error("Incorrect password")
        st.stop()

check_password()
# --- Setup ---
UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)
DB_PATH = "excess_inventory.db"

def get_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS inventory (
        id TEXT PRIMARY KEY,
        part_number TEXT,
        description TEXT,
        condition TEXT,
        quantity INTEGER,
        notes TEXT,
        price REAL,
        image_path TEXT,
        added_date TEXT,
        status TEXT DEFAULT 'available'
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS sold_history (
        id TEXT PRIMARY KEY,
        part_number TEXT,
        description TEXT,
        condition TEXT,
        quantity INTEGER,
        notes TEXT,
        price REAL,
        image_path TEXT,
        sold_date TEXT,
        sold_by TEXT,
        sale_notes TEXT
    )''')
    conn.commit()
    conn.close()

init_db()

# --- Helper functions ---
def save_image(uploaded_file):
    if uploaded_file is None:
        return None
    ext = uploaded_file.name.split('.')[-1]
    filename = f"{uuid.uuid4()}.{ext}"
    path = os.path.join(UPLOAD_DIR, filename)
    with open(path, "wb") as f:
        f.write(uploaded_file.getbuffer())
    return path

def add_item(part_number, description, condition, quantity, notes, price, image_path):
    conn = get_db()
    c = conn.cursor()
    item_id = str(uuid.uuid4())
    c.execute('''INSERT INTO inventory 
                 (id, part_number, description, condition, quantity, notes, price, image_path, added_date, status)
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
              (item_id, part_number, description, condition, quantity, notes, price, image_path, 
               datetime.now().strftime("%Y-%m-%d %H:%M"), "available"))
    conn.commit()
    conn.close()

def get_available_items(condition_filter="All", search=""):
    conn = get_db()
    query = "SELECT * FROM inventory WHERE status = 'available'"
    params = []
    if condition_filter != "All":
        query += " AND condition = ?"
        params.append(condition_filter)
    if search:
        query += " AND (part_number LIKE ? OR description LIKE ?)"
        params.extend([f"%{search}%", f"%{search}%"])
    df = pd.read_sql_query(query, conn, params=params)
    conn.close()
    return df

def mark_as_sold(item_id, sold_by, sale_notes):
    conn = get_db()
    c = conn.cursor()
    # Get the item
    c.execute("SELECT * FROM inventory WHERE id = ?", (item_id,))
    item = c.fetchone()
    if item:
        c.execute('''INSERT INTO sold_history 
                     (id, part_number, description, condition, quantity, notes, price, image_path, sold_date, sold_by, sale_notes)
                     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                  (item[0], item[1], item[2], item[3], item[4], item[5], item[6], item[7],
                   datetime.now().strftime("%Y-%m-%d %H:%M"), sold_by, sale_notes))
        c.execute("DELETE FROM inventory WHERE id = ?", (item_id,))
        conn.commit()
    conn.close()

def get_sold_history():
    conn = get_db()
    df = pd.read_sql_query("SELECT * FROM sold_history ORDER BY sold_date DESC", conn)
    conn.close()
    return df

# --- UI ---
st.title("📦 Excess Inventory Clearance")
st.caption("Sales team tool — see what we need to move and mark items as sold")

tab1, tab2, tab3 = st.tabs(["📋 Available Inventory", "➕ Add New Item", "📜 Sold History"])

# --- Tab 1: Available Inventory ---
with tab1:
    col1, col2 = st.columns([2, 1])
    with col1:
        search = st.text_input("🔍 Search by part number or description")
    with col2:
        condition_filter = st.selectbox("Filter by Condition", ["All", "New", "Used", "Incomplete"])

    df = get_available_items(condition_filter, search)
    
    if df.empty:
        st.info("No items match your search. Add some excess inventory!")
    else:
        st.write(f"**{len(df)} item(s) available**")
        
        # Display as cards
        for idx, row in df.iterrows():
            with st.container(border=True):
                cols = st.columns([1, 3, 2])
                with cols[0]:
                    if row['image_path'] and os.path.exists(row['image_path']):
                        st.image(row['image_path'], width=150)
                    else:
                        st.write("📷 No photo")
                with cols[1]:
                    st.subheader(row['part_number'] or "No Part #")
                    st.write(f"**{row['description']}**")
                    st.write(f"Condition: **{row['condition']}** | Qty: **{row['quantity']}**")
                    if row['price']:
                        st.write(f"Price: ${row['price']:.2f}")
                    if row['notes']:
                        st.caption(row['notes'])
                    st.caption(f"Added: {row['added_date']}")
                with cols[2]:
                    with st.form(key=f"sold_{row['id']}"):
                        sold_by = st.text_input("Sold by", key=f"by_{row['id']}")
                        sale_notes = st.text_input("Sale notes", key=f"notes_{row['id']}")
                        if st.form_submit_button("✅ Mark as Sold / Used", type="primary"):
                            if sold_by:
                                mark_as_sold(row['id'], sold_by, sale_notes)
                                st.success("Item marked as sold and removed from inventory!")
                                st.rerun()
                            else:
                                st.error("Please enter who sold it.")

# --- Tab 2: Add New Item ---
with tab2:
    with st.form("add_item_form", clear_on_submit=True):
        st.subheader("Add Excess Inventory Item")
        part_number = st.text_input("Part Number *")
        description = st.text_area("Description / Name")
        col_a, col_b = st.columns(2)
        with col_a:
            condition = st.selectbox("Condition *", ["New", "Used", "Incomplete"])
            quantity = st.number_input("Quantity", min_value=1, value=1)
        with col_b:
            price = st.number_input("Asking Price (optional)", min_value=0.0, value=0.0, step=0.01)
        notes = st.text_area("Notes (condition details, location, etc.)")
        uploaded_file = st.file_uploader("Photo of the part", type=["jpg", "jpeg", "png", "webp"])
        
        submitted = st.form_submit_button("Add to Inventory", type="primary")
        if submitted:
            if not part_number:
                st.error("Part number is required.")
            else:
                image_path = save_image(uploaded_file)
                add_item(part_number, description, condition, quantity, notes, price if price > 0 else None, image_path)
                st.success(f"Added {part_number}!")
                st.rerun()

# --- Tab 3: Sold History ---
with tab3:
    sold_df = get_sold_history()
    if sold_df.empty:
        st.info("No items sold yet.")
    else:
        st.dataframe(
            sold_df[["sold_date", "part_number", "description", "condition", "quantity", "sold_by", "sale_notes", "price"]],
            use_container_width=True,
            hide_index=True
        )
        # Optional: show images in history if wanted
        st.caption("Full history is stored. Images are kept with the records.")

st.divider()
st.caption("Tip: Bookmark this page for the sales team. Data is saved automatically in the database file.")
