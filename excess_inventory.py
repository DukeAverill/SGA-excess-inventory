import streamlit as st
from supabase import create_client
import pandas as pd
from datetime import datetime
import uuid
import json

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

# ---------- SUPABASE SETUP ----------
@st.cache_resource
def get_supabase():
    return create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"])

supabase = get_supabase()
BUCKET = "Inventory-images"

def save_images(uploaded_files):
    urls = []
    errors = []
    if not uploaded_files:
        return urls
    for f in uploaded_files:
        try:
            ext = f.name.split('.')[-1].lower() if '.' in f.name else 'jpg'
            if ext not in ["jpg", "jpeg", "png", "webp"]:
                ext = "jpg"
            filename = f"{uuid.uuid4()}.{ext}"
            path = f"items/{filename}"
            
            supabase.storage.from_(BUCKET).upload(
                path=path,
                file=f.getvalue(),
                file_options={"content-type": f.type or "image/jpeg", "upsert": "true"}
            )
            
            public_url = supabase.storage.from_(BUCKET).get_public_url(path)
            urls.append(public_url)
        except Exception as e:
            errors.append(f"{f.name}: {str(e)}")
    
    if errors:
        st.error("Upload failed:\n" + "\n".join(errors))
        st.stop()
    return urls

def add_item(part_number, brand, description, condition, quantity, location, notes, internal_notes, price, image_urls):
    data = {
        "part_number": part_number,
        "brand": brand,
        "description": description,
        "condition": condition,
        "quantity": quantity,
        "location": location,
        "notes": notes,
        "internal_notes": internal_notes,
        "price": price,
        "images": json.dumps(image_urls),
        "status": "available"
    }
    supabase.table("inventory").insert(data).execute()

def get_available(search="", condition_filter=None, location_filter=None):
    query = supabase.table("inventory").select("*").in_("status", ["available", "loaned"])
    if condition_filter and condition_filter != "All":
        query = query.eq("condition", condition_filter)
    if location_filter and location_filter != "All":
        query = query.eq("location", location_filter)
    response = query.execute()
    df = pd.DataFrame(response.data)
    if search and not df.empty:
        search = search.lower()
        mask = (
            df["part_number"].fillna("").str.lower().str.contains(search) |
            df["brand"].fillna("").str.lower().str.contains(search) |
            df["description"].fillna("").str.lower().str.contains(search) |
            df["location"].fillna("").str.lower().str.contains(search) |
            df["notes"].fillna("").str.lower().str.contains(search) |
            df["internal_notes"].fillna("").str.lower().str.contains(search)
        )
        df = df[mask]
    return df

def get_distinct_locations():
    response = supabase.table("inventory").select("location").in_("status", ["available", "loaned"]).execute()
    locs = sorted(set(r["location"] for r in response.data if r.get("location")))
    return ["All"] + locs

def update_quantity(item_id, new_qty):
    if new_qty < 1:
        mark_sold(item_id, "System", "Quantity reduced to 0", sold_qty=0, force_delete=True)
        return
    supabase.table("inventory").update({"quantity": new_qty}).eq("id", item_id).execute()

def mark_sold(item_id, sold_by, sale_notes, sold_qty=None, force_delete=False):
    item = supabase.table("inventory").select("*").eq("id", item_id).execute().data
    if not item:
        return
    item = item[0]
    current_qty = item["quantity"]
    if sold_qty is None or sold_qty <= 0:
        sold_qty = current_qty
    sold_qty = min(sold_qty, current_qty)

    hist = {
        "part_number": item["part_number"],
        "brand": item["brand"],
        "description": item["description"],
        "condition": item["condition"],
        "quantity": sold_qty,
        "location": item["location"],
        "notes": item["notes"],
        "internal_notes": item["internal_notes"],
        "price": item["price"],
        "images": item["images"],
        "sold_by": sold_by,
        "sale_notes": sale_notes
    }
    supabase.table("sold_history").insert(hist).execute()

    remaining = current_qty - sold_qty
    if remaining <= 0 or force_delete:
        supabase.table("inventory").delete().eq("id", item_id).execute()
    else:
        supabase.table("inventory").update({"quantity": remaining}).eq("id", item_id).execute()

def update_item(item_id, part_number, brand, description, condition, quantity, location, notes, internal_notes, price, image_urls=None):
    data = {
        "part_number": part_number,
        "brand": brand,
        "description": description,
        "condition": condition,
        "quantity": quantity,
        "location": location,
        "notes": notes,
        "internal_notes": internal_notes,
        "price": price
    }
    if image_urls is not None:
        data["images"] = json.dumps(image_urls)
    supabase.table("inventory").update(data).eq("id", item_id).execute()

def mark_loaned(item_id, loaned_to):
    note = f"Loaned to: {loaned_to}"
    supabase.table("inventory").update({
        "status": "loaned",
        "notes": note
    }).eq("id", item_id).execute()

def mark_returned(item_id):
    supabase.table("inventory").update({
        "status": "available",
        "notes": ""
    }).eq("id", item_id).execute()

def part_exists(part_number):
    response = supabase.table("inventory").select("id").eq("part_number", part_number).execute()
    return len(response.data) > 0

def get_sold():
    response = supabase.table("sold_history").select("*").order("sold_date", desc=True).execute()
    return pd.DataFrame(response.data)

# ---------- UI ----------
st.title("Excess Inventory Clearance")
st.caption("Sales team tool")

tab1, tab2, tab3 = st.tabs(["📋 Available", "➕ Add Item", "📜 Sold History"])

CONDITIONS = ["New", "Used", "Incomplete", "Loaner"]

# --- Available ---
with tab1:
    col_f1, col_f2, col_f3 = st.columns(3)
    with col_f1:
        condition_filter = st.selectbox("Condition", ["All"] + CONDITIONS, key="cond_filter")
    with col_f2:
        locations = get_distinct_locations()
        location_filter = st.selectbox("Location", locations, key="loc_filter")
    with col_f3:
        search = st.text_input("🔍 Search part #, brand, description, location, notes...")

    df = get_available(search, condition_filter, location_filter)

    if not df.empty:
        total_items = len(df)
        total_qty = int(df["quantity"].sum())
        total_value = (df["price"].fillna(0) * df["quantity"]).sum()
        st.markdown(f"**📊 Snapshot:** {total_items} items • {total_qty} total units • Estimated value: **${total_value:,.2f}**")
    else:
        st.info("No items match the current filters.")

    if not df.empty:
        csv = df.to_csv(index=False).encode('utf-8')
        st.download_button("📥 Export Available (CSV)", csv, "available_inventory.csv", "text/csv")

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
                    status_display = "🔴 Loaned" if row["status"] == "loaned" else ""
                    st.write(f"Condition: **{row['condition']}** {status_display} | Location: **{row['location'] or '—'}**")
                    if row["price"]:
                        st.write(f"Asking: **${row['price']:.2f}**")
                    if row["notes"]:
                        st.caption(f"Notes: {row['notes']}")
                    if row["internal_notes"]:
                        st.caption(f"🔒 Internal: {row['internal_notes']}")
                with cols[2]:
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

                    if st.button("✏️ Edit", key=f"edit_{row['id']}"):
                        st.session_state.edit_id = row["id"]
                        st.rerun()

                    # Loaner / Loaned buttons
                    if row["condition"] == "Loaner" and row["status"] != "loaned":
                        with st.form(key=f"loan_{row['id']}"):
                            loaned_to = st.text_input("Loaned to", key=f"loanedto_{row['id']}")
                            if st.form_submit_button("📦 Mark as Loaned"):
                                if loaned_to.strip():
                                    mark_loaned(row["id"], loaned_to.strip())
                                    st.success("Marked as loaned!")
                                    st.rerun()
                                else:
                                    st.error("Enter who it was loaned to")
                    elif row["status"] == "loaned":
                        if st.button("✅ Mark as Returned", key=f"return_{row['id']}"):
                            mark_returned(row["id"])
                            st.success("Marked as returned!")
                            st.rerun()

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

# Edit form
if "edit_id" in st.session_state and st.session_state.edit_id:
    edit_id = st.session_state.edit_id
    edit_row = pd.DataFrame(supabase.table("inventory").select("*").eq("id", edit_id).execute().data)
    if not edit_row.empty:
        er = edit_row.iloc[0]
        st.subheader(f"✏️ Editing: {er['part_number']}")
        with st.form("edit_form"):
            c1, c2 = st.columns(2)
            with c1:
                e_part = st.text_input("Part Number *", value=er["part_number"] or "")
                e_brand = st.text_input("Brand / Manufacturer", value=er["brand"] or "")
                e_condition = st.selectbox("Condition *", CONDITIONS, index=CONDITIONS.index(er["condition"]) if er["condition"] in CONDITIONS else 0)
                e_quantity = st.number_input("Quantity", min_value=1, value=int(er["quantity"]))
            with c2:
                e_location = st.text_input("Location", value=er["location"] or "")
                e_price = st.number_input("Asking Price (enter number only, e.g. 2.00 for $2.00)", min_value=0.0, value=float(er["price"] or 0.0), step=0.01)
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
                        new_urls = None
                        if e_uploaded:
                            new_urls = save_images(e_uploaded)
                        update_item(edit_id, e_part.strip(), e_brand, e_description, e_condition, int(e_quantity),
                                    e_location, e_notes, e_internal, e_price if e_price > 0 else None, new_urls)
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
    st.subheader("Check if part already exists")
    check_part = st.text_input("Type part number to check", key="check_part")
    if check_part:
        if part_exists(check_part.strip()):
            st.warning(f"Part number **{check_part}** already exists in inventory.")
        else:
            st.success(f"Part number **{check_part}** is not in the system yet.")

    with st.form("add_form", clear_on_submit=True):
        st.subheader("Add Excess Item")
        c1, c2 = st.columns(2)
        with c1:
            part_number = st.text_input("Part Number *")
            brand = st.text_input("Brand / Manufacturer")
            condition = st.selectbox("Condition *", CONDITIONS)
            quantity = st.number_input("Quantity", min_value=1, value=1)
        with c2:
            location = st.text_input("Location")
            price = st.number_input("Asking Price (enter number only, e.g. 2.00 for $2.00)", min_value=0.0, value=0.0, step=0.01)
        description = st.text_area("Description")
        notes = st.text_area("Notes (visible to sales)")
        internal_notes = st.text_area("Internal Notes (private)")
        uploaded_files = st.file_uploader("Photos", type=["jpg", "jpeg", "png", "webp"], accept_multiple_files=True)
        
        if st.form_submit_button("Add to Inventory", type="primary"):
            if not part_number.strip():
                st.error("Part number is required")
            elif part_exists(part_number.strip()):
                st.error(f"Part number **{part_number}** already exists. Use the search above or edit the existing item.")
            else:
                urls = save_images(uploaded_files)
                add_item(part_number.strip(), brand, description, condition, int(quantity), 
                         location, notes, internal_notes, price if price > 0 else None, urls)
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
