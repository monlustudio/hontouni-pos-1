import streamlit as st
import pandas as pd
from datetime import datetime
import json
import altair as alt

# 頁面基本設定
st.set_page_config(
    page_title="紅斗泥快閃櫃 POS 與庫存管理系統",
    page_icon="🍓",
    layout="wide",
    initial_sidebar_state="expanded"
)

from zoneinfo import ZoneInfo
from uuid import uuid4
import storage

state = st.session_state
try:
    db = dict(st.secrets["database"])
    staff = st.secrets["staff_password"]
    admin = st.secrets["admin_password"]
    if not staff or not admin or staff == admin:
        raise ValueError
except Exception:
    st.error("尚未設定雲端資料庫或兩組不同的登入密碼。請檢查 Streamlit Secrets。")
    st.stop()

if "role" not in state:
    with st.form("login", clear_on_submit=True):
        pwd = st.text_input("快閃櫃登入密碼", type="password")
        if st.form_submit_button("登入"):
            if pwd in (staff, admin):
                state.role = "admin" if pwd == admin else "staff"
                st.rerun()
            st.error("密碼錯誤")
    st.stop()

if st.sidebar.button("登出"):
    state.clear()
    st.rerun()
st.sidebar.button("更新庫存")
try:
    row = storage.read(db)
except Exception:
    st.error("雲端資料庫讀取失敗。請檢查連線及 setup.sql，暫停操作以保護庫存。")
    st.stop()

if row is None:
    if state.role != "admin":
        st.info("請管理員先匯入資料。")
        st.stop()
    st.title("首次設定")
    st.info("可以先測試連線，之後再由管理員決定是否匯入舊帳。")
    if st.button("測試資料庫讀寫（不留測試資料）"):
        try:
            storage.check_empty(db)
        except Exception:
            st.error("讀寫測試未通過。請重新整理，若仍無帳本請檢查資料庫權限及連線設定。")
        else:
            st.success("已驗證新增、更新與讀取。測試已回滾，仍可稍後匯入舊帳。")
    st.divider()
    src = st.file_uploader("選擇最新的 daifuku_pos_data.json", type="json")
    if src:
        try:
            data = storage.normalize(json.loads(src.getvalue().decode("utf-8-sig")))
        except Exception:
            st.error("資料格式不符，請檢查專案、口味與訂單。")
            st.stop()
        st.write(f"專案 {len(data['projects'])} 個，口味 {len(data['flavors'])} 款，訂單 {len(data['orders'])} 筆")
        ready = st.button("確認匯入")
    else:
        data = dict(projects=[], flavors=[], orders=[])
        confirmed = st.checkbox("確定從空白開始，了解建立後會關閉首次匯入入口")
        ready = st.button("建立空白帳本", disabled=not confirmed)
    if ready:
        try:
            storage.write(db, None, data)
        except Exception:
            st.error("無法確認初始化結果，請重新整理。")
            st.stop()
        st.rerun()
    st.stop()

revision, data = row
for key in ("projects", "orders", "flavors"):
    state[key] = data[key]
if state.get("revision", revision) != revision:
    state.pos_cart = {}
    state.show_confirm_dialog = False
    state.delete_proj_target = None
    state.revision = revision
    state.notice = "資料已更新，未送出的購物車已清空。請核對最新庫存與訂單後再操作。"
    st.rerun()
state.revision = revision
if state.role == "admin":
    st.sidebar.download_button("下載完整備份", json.dumps(data, ensure_ascii=False, indent=2).encode("utf8"),
                               file_name=f"pos_backup_v{revision}.json", mime="application/json", on_click="ignore")
if "notice" in state:
    st.warning(state.pop("notice"))

if 'pos_cart' not in st.session_state:
    st.session_state.pos_cart = {}

if 'show_confirm_dialog' not in st.session_state:
    st.session_state.show_confirm_dialog = False

if 'toast_message' not in st.session_state:
    st.session_state.toast_message = None

if 'delete_proj_target' not in st.session_state:
    st.session_state.delete_proj_target = None

def persist_state():
    data = {
        "projects": st.session_state.projects,
        "flavors": st.session_state.flavors,
        "orders": st.session_state.orders
    }
    try:
        result = storage.write(db, revision, data)
    except Exception:
        state.revision = -1
        st.error("無法確認是否已寫入。請重新整理並核對訂單及庫存，勿直接重送。")
        st.stop()
    if not result:
        state.revision = -1
        st.rerun()
    state.revision = result[0]

# 顯示持續性成功提示訊息
if st.session_state.toast_message:
    st.success(st.session_state.toast_message)
    st.session_state.toast_message = None

# ---------------------------------------------------------
# 側邊欄：專案切換與模式選擇
# ---------------------------------------------------------
st.sidebar.title("🍓 紅斗泥快閃櫃管理系統")
mode = st.sidebar.radio("選擇操作模式", ["🛒 前台 POS 點餐結帳", "📊 後台庫存與營收管理", "⚙️ 專案與口味設定"])

st.sidebar.markdown("---")

active_projects = [p for p in st.session_state.projects if p["status"] == "進行中"]
active_project_names = {p["name"]: p["id"] for p in active_projects}

if active_project_names:
    selected_proj_name = st.sidebar.selectbox("📍 目前運作中的快閃櫃", list(active_project_names.keys()))
    current_project_id = active_project_names[selected_proj_name]
else:
    st.sidebar.warning("目前沒有進行中的專案，請至設定新增或開啟專案。")
    current_project_id = None

# ---------------------------------------------------------
# Mode 1: Front-end POS (前台點餐)
# ---------------------------------------------------------
if state.get("cart_project") != current_project_id:
    state.pos_cart = {}
    state.show_confirm_dialog = False
    state.cart_project = current_project_id

if mode == "🛒 前台 POS 點餐結帳":
    st.title("🛒 櫃台快速點餐結帳 (POS)")
    
    if not current_project_id:
        st.info("請先於左側確認或建立進行中的快閃櫃專案。")
        st.stop()
        
    st.markdown(f"**目前快閃櫃**：`{selected_proj_name}`")
    
    project_flavors = [f for f in st.session_state.flavors if f["project_id"] == current_project_id]
    
    if not project_flavors:
        st.warning("此專案尚未設定任何口味與價格，請先至後台設定新增。")
        st.stop()
        
    col_main, col_cart = st.columns([2, 1])
    
    with col_main:
        st.subheader("📦 點餐區 (點擊專屬色彩大按鈕直接加進購物車 +1)")
        
        cols = st.columns(2)
        for idx, f in enumerate(project_flavors):
            col_target = cols[idx % 2]
            with col_target:
                btn_color = f.get('color', '#8D6E63')
                stock_status = f"剩餘庫存: {f['stock']} 盒" if f['stock'] > 0 else "❌ 已售完"
                
                card_html = f"""
                    <div style="background-color: {btn_color}; color: white; padding: 22px; border-radius: 14px 14px 0 0; text-align: center; box-shadow: 0 4px 6px rgba(0,0,0,0.1);">
                        <div style="font-size: 22px; font-weight: bold; margin-bottom: 5px;">{f['name']}</div>
                        <div style="font-size: 16px; opacity: 0.95;">NT$ {f['price']} | {stock_status}</div>
                    </div>
                """
                st.markdown(card_html, unsafe_allow_html=True)
                
                if st.button(f"➕ 點選加入 【{f['name']}】", key=f"pos_click_{f['id']}_{idx}", width="stretch"):
                    if f['stock'] > 0:
                        current_qty = st.session_state.pos_cart.get(f['id'], {}).get('qty', 0)
                        if current_qty < f['stock']:
                            st.session_state.pos_cart[f['id']] = {
                                "name": f['name'],
                                "price": f['price'],
                                "qty": current_qty + 1,
                                "max_stock": f['stock']
                            }
                            st.toast(f"✅ 已將 {f['name']} 加入購物車！", icon="🛒")
                            st.rerun()
                        else:
                            st.toast(f"⚠️ {f['name']} 庫存不足，無法再加!", icon="⚠️")
                    else:
                        st.toast(f"❌ {f['name']} 已售完!", icon="❌")
                st.markdown("<div style='margin-bottom: 15px;'></div>", unsafe_allow_html=True)

    with col_cart:
        st.subheader("🛒 目前購物車")
        
        if st.session_state.pos_cart:
            total_amount = 0
            total_boxes = 0
            

            for fid, item in list(st.session_state.pos_cart.items()):
                subtotal = item['price'] * item['qty']
                total_amount += subtotal
                total_boxes += item['qty']
                
                st.markdown(f"**{item['name']}**")
                c1, c2, c3, c4 = st.columns([1, 1, 1, 2])
                with c1:
                    if st.button("➖", key=f"minus_{fid}"):
                        if item['qty'] > 1:
                            st.session_state.pos_cart[fid]['qty'] -= 1
                        else:
                            del st.session_state.pos_cart[fid]
                        st.rerun()
                with c2:
                    st.markdown(f"<div style='text-align:center; padding-top:12px; font-weight:bold; font-size:16px;'>{item['qty']}</div>", unsafe_allow_html=True)
                with c3:
                    if st.button("➕", key=f"plus_{fid}"):
                        if item['qty'] < item['max_stock']:
                            st.session_state.pos_cart[fid]['qty'] += 1
                        else:
                            st.toast("已達現有庫存上限！", icon="⚠️")
                        st.rerun()
                with c4:
                    st.markdown(f"<div style='text-align:right; padding-top:12px; color:#666; font-weight:bold;'>NT$ {subtotal}</div>", unsafe_allow_html=True)
                st.markdown("---")
                
            st.markdown(f"### 總計: NT$ {total_amount:,} ({total_boxes} 盒)")
            
            if st.button("🗑️ 清空購物車"):
                st.session_state.pos_cart = {}
                st.rerun()
                
            st.markdown("<br>", unsafe_allow_html=True)
            
            if st.button("💳 結帳送出訂單", type="primary", width="stretch"):
                st.session_state.show_confirm_dialog = True
                st.rerun()
        else:
            st.info("購物車是空的，請點擊左側彩色大按鈕點餐。")

    # 結帳確認彈出對話框
    if st.session_state.show_confirm_dialog:
        @st.dialog("📋 確認購買訂單明細")
        def confirm_dialog():
            total_amt = sum(item['price'] * item['qty'] for item in st.session_state.pos_cart.values())
            total_cnt = sum(item['qty'] for item in st.session_state.pos_cart.values())
            
            st.markdown("請向客人覆核以下購買品項與金額：")
            st.markdown("---")
            for item in st.session_state.pos_cart.values():
                st.markdown(f"- **{item['name']}** x {item['qty']} 盒 ＝ **NT$ {item['price'] * item['qty']}**")
            st.markdown("---")
            st.markdown(f"### 總金額：NT$ {total_amt:,} ({total_cnt} 盒)")
            
            col_yes, col_no = st.columns(2)
            with col_yes:
                if st.button("✅ 確認無誤，送出訂單", type="primary", width="stretch"):
                    current = {f["id"]: f for f in project_flavors}
                    for fid, item in state.pos_cart.items():
                        f = current.get(fid)
                        if not f or f["stock"] < item["qty"] or f["price"] != item["price"] or f["name"] != item["name"]:
                            state.revision = -1
                            st.rerun()
                    cart_items_list = [{"flavor_id": fid, "name": item["name"], "price": item["price"], "qty": item["qty"]} for fid, item in st.session_state.pos_cart.items()]
                    new_order = {
                        "id": f"ord_{uuid4().hex}",
                        "project_id": current_project_id,
                        "items": cart_items_list,
                        "total": total_amt,
                        "time": datetime.now(ZoneInfo("Asia/Taipei")).strftime("%Y-%m-%d %H:%M:%S")
                    }
                    st.session_state.orders.append(new_order)
                    
                    for fid, item in st.session_state.pos_cart.items():
                        for f in st.session_state.flavors:
                            if f["id"] == fid:
                                f["stock"] -= item["qty"]
                                
                    persist_state()
                    st.session_state.pos_cart = {}
                    st.session_state.show_confirm_dialog = False
                    st.session_state.toast_message = "🎉 訂單已成功送出！庫存已同步扣除。"
                    st.balloons()
                    st.rerun()
            with col_no:
                if st.button("❌ 返回修改", width="stretch"):
                    st.session_state.show_confirm_dialog = False
                    st.rerun()
                    
        confirm_dialog()

    st.markdown("---")
    st.subheader("📈 今日櫃位即時業績總覽")
    today_str = datetime.now(ZoneInfo("Asia/Taipei")).strftime("%Y-%m-%d")
    today_orders = [o for o in st.session_state.orders if o["project_id"] == current_project_id and o["time"].startswith(today_str)]
    
    today_revenue = sum(o["total"] for o in today_orders)
    today_boxes_sold = sum(sum(item["qty"] for item in o["items"]) for o in today_orders)
    
    m1, m2, m3 = st.columns(3)
    with m1:
        st.metric("今日總營業額", f"NT$ {today_revenue:,}")
    with m2:
        st.metric("今日銷售總盒數", f"{today_boxes_sold} 盒")
    with m3:
        st.metric("今日成交訂單數", f"{len(today_orders)} 筆")

# ---------------------------------------------------------
# Mode 2: Back-end Analytics & Restock (後台管理)
# ---------------------------------------------------------
elif mode == "📊 後台庫存與營收管理":
    st.title("📊 後台管理：庫存調整、圖表與營收分析")
    
    if not current_project_id:
        st.info("請先選擇專案。")
        st.stop()
        
    tab1, tab2, tab3 = st.tabs(["📦 庫存管理與快速加減", "📉 橫向庫存圖表與見底警示", "💰 歷史銷售與營業額"])
    
    project_flavors = [f for f in st.session_state.flavors if f["project_id"] == current_project_id]
    
    with tab1:
        st.subheader("📦 庫存即時調整 (支援單獨加減數量)")
        st.markdown("---")
        
        if project_flavors:
            for idx, f in enumerate(project_flavors):
                c_name, c_stock, c_minus, c_plus = st.columns([3, 2, 1, 1])
                with c_name:
                    st.markdown(f"**{f['name']}** (售價: NT$ {f['price']})")
                with c_stock:
                    stock_color = "red" if f['stock'] <= 5 else ("orange" if f['stock'] <= 10 else "green")
                    st.markdown(f"目前庫存: <span style='color:{stock_color}; font-weight:bold; font-size:18px;'>{f['stock']} 盒</span>", unsafe_allow_html=True)
                with c_minus:
                    if st.button("➖ 減 1", key=f"backend_minus_{f['id']}_{idx}"):
                        for item in st.session_state.flavors:
                            if item["id"] == f["id"]:
                                item["stock"] = max(0, item["stock"] - 1)
                        persist_state()
                        st.toast(f"已將 {f['name']} 庫存減 1", icon="ℹ️")
                        st.rerun()
                with c_plus:
                    if st.button("➕ 加 1", key=f"backend_plus_{f['id']}_{idx}"):
                        for item in st.session_state.flavors:
                            if item["id"] == f["id"]:
                                item["stock"] += 1
                        persist_state()
                        st.toast(f"已將 {f['name']} 庫存加 1", icon="ℹ️")
                        st.rerun()
                st.markdown("---")
        else:
            st.info("尚無口味資料。")
            
        st.subheader("📥 批次補貨登錄")
        with st.form("restock_form"):
            flavor_options = {f["name"]: f["id"] for f in project_flavors}
            selected_flavor_name = st.selectbox("選擇口味進行批次補貨", list(flavor_options.keys()) if flavor_options else [])
            restock_qty = st.number_input("補貨數量 (盒)", min_value=1, value=20, step=1)
            
            submit_restock = st.form_submit_button("確認批次補貨")
            if submit_restock and flavor_options:
                fid = flavor_options[selected_flavor_name]
                for item in st.session_state.flavors:
                    if item["id"] == fid:
                        item["stock"] += restock_qty
                persist_state()
                st.session_state.toast_message = f"✅ 成功為【{selected_flavor_name}】補貨 {restock_qty} 盒！"
                st.rerun()
            
    with tab2:
        st.subheader("📉 各口味橫向庫存量與見底警示")
        if project_flavors:
            df_chart = pd.DataFrame(project_flavors)
            
            chart = alt.Chart(df_chart).mark_bar(cornerRadiusTopRight=6, cornerRadiusBottomRight=6).encode(
                x=alt.X('stock:Q', title='目前庫存 (盒)'),
                y=alt.Y('name:N', sort='-x', title='口味名稱'),
                color=alt.Color('color:N', scale=None, legend=None)
            ).properties(height=300)
            
            st.altair_chart(chart, use_container_width=True)
            
            st.markdown("### ⚠️ 庫存見底警示 (< 10 盒)")
            low_stock_items = [f for f in project_flavors if f["stock"] <= 10]
            if low_stock_items:
                for item in low_stock_items:
                    st.error(f"🔴 【{item['name']}】目前庫存僅剩 **{item['stock']} 盒**，請儘速補貨！")
            else:
                st.success("🟢 目前所有口味庫存充足。")
        else:
            st.info("尚無口味資料。")
            
    with tab3:
        st.subheader("💰 歷史銷售與營業額")
        project_orders = [o for o in st.session_state.orders if o["project_id"] == current_project_id]
        if project_orders:
            order_summary = []
            for o in project_orders:
                items_str = ", ".join([f"{i['name']}x{i['qty']}" for i in o['items']])
                order_summary.append({
                    "訂單編號": o["id"],
                    "銷售時間": o["time"],
                    "購買明細": items_str,
                    "總金額 (NT$)": o["total"]
                })
            df_orders = pd.DataFrame(order_summary)
            st.dataframe(df_orders, width="stretch")
            
            if state.role == "admin":
                with st.expander("刪除訂單並回補庫存"):
                    by_id = {o["id"]: o for o in project_orders}
                    def describe(oid):
                        o = by_id[oid]
                        detail = "、".join(f"{i['name']} × {i['qty']}" for i in o["items"])
                        return f"{o['time']} ｜ {detail} ｜ NT$ {o['total']} ｜ {oid}"
                    oid = st.selectbox("核對訂單時間及品項", list(by_id), format_func=describe, index=None)
                    if oid is not None:
                        st.warning("確認後會刪除這一筆訂單並加回庫存。請先下載備份。")
                        with st.form(f"remove_{oid}_{revision}", clear_on_submit=True):
                            pwd = st.text_input("管理員密碼", type="password")
                            if st.form_submit_button("確認刪除訂單"):
                                if pwd != admin:
                                    st.error("管理員密碼錯誤")
                                else:
                                    restore = []
                                    for item in by_id[oid]["items"]:
                                        matches = [f for f in project_flavors if f["id"] == item.get("flavor_id")]
                                        if len(matches) != 1 or type(item["qty"]) is not int or item["qty"] <= 0:
                                            st.error("無法確認回補品項或數量，已取消刪除。")
                                            break
                                        restore.append((matches[0], item["qty"]))
                                    else:
                                        for f, qty in restore:
                                            f["stock"] += qty
                                        state.orders.remove(by_id[oid])
                                        persist_state()
                                        state.toast_message = "已刪除一筆訂單並回補庫存。"
                                        st.rerun()

            df_orders["日期"] = pd.to_datetime(df_orders["銷售時間"]).dt.date
            daily_rev = df_orders.groupby("日期")["總金額 (NT$)"].sum().reset_index()
            st.markdown("### 📅 每日營業額趨勢")
            st.line_chart(daily_rev.set_index("日期"))
        else:
            st.info("目前尚無銷售記錄。")

# ---------------------------------------------------------
# Mode 3: Project & Flavor Settings (專案與口味設定)
# ---------------------------------------------------------
elif mode == "⚙️ 專案與口味設定":
    if state.role != "admin":
        st.warning("請以管理員登入。")
        st.stop()
    st.title("⚙️ 快閃櫃專案與口味設定")
    
    tab_p, tab_f = st.tabs(["📁 快閃櫃專案管理", "🏷️ 口味與定價管理 (新增/編輯/刪除)"])
    
    with tab_p:
        st.subheader("新增快閃櫃專案")
        with st.form("new_project_form"):
            new_proj_name = st.text_input("專案名稱 (例如：高雄漢神巨蛋快閃櫃)")
            new_proj_pwd = st.text_input("管理員確認密碼", type="password")
            create_proj_btn = st.form_submit_button("建立新專案")
            
            if create_proj_btn:
                if not new_proj_name:
                    st.error("❌ 請輸入專案名稱！")
                elif new_proj_pwd != admin:
                    st.error("❌ 密碼錯誤！新增專案需輸入正確密碼。")
                else:
                    new_id = f"proj_{uuid4().hex}"
                    st.session_state.projects.append({"id": new_id, "name": new_proj_name, "status": "進行中"})
                    persist_state()
                    st.session_state.toast_message = f"✅ 成功建立專案：{new_proj_name}"
                    st.rerun()
                
        st.markdown("---")
        st.subheader("現有專案管理與狀態切換")
        
        if st.session_state.projects:
            for p in list(st.session_state.projects):
                col1, col2, col3, col4 = st.columns([3, 2, 2, 2])
                with col1:
                    st.markdown(f"**{p['name']}**")
                with col2:
                    st.markdown(f"狀態: `{p['status']}`")
                with col3:
                    new_status = st.selectbox(
                        "變更狀態", 
                        ["進行中", "已完成"], 
                        index=0 if p["status"]=="進行中" else 1,
                        key=f"status_{p['id']}",
                        label_visibility="collapsed"
                    )
                    if new_status != p["status"]:
                        p["status"] = new_status
                        persist_state()
                        st.rerun()
                with col4:
                    if st.button("🗑️ 刪除專案", key=f"del_proj_btn_{p['id']}"):
                        st.session_state.delete_proj_target = p['id']
                        st.rerun()
                
                # 如果點擊了刪除，展開第二層密碼確認框
                if st.session_state.delete_proj_target == p['id']:
                    with st.container():
                        st.warning(f"⚠️ 您正在嘗試刪除專案 **【{p['name']}】**。此操作將一併刪除該專案所有口味與歷史訂單且無法復原！")
                        with st.form(f"delete_verify_form_{p['id']}"):
                            del_pwd = st.text_input("請輸入管理員密碼確認刪除", type="password", key=f"dpwd_{p['id']}")
                            c_confirm, c_cancel = st.columns(2)
                            with c_confirm:
                                sub_del = st.form_submit_button("🚨 確認永久刪除", type="primary")
                                if sub_del:
                                    if del_pwd == admin:
                                        st.session_state.projects = [item for item in st.session_state.projects if item["id"] != p["id"]]
                                        st.session_state.flavors = [item for item in st.session_state.flavors if item["project_id"] != p["id"]]
                                        st.session_state.orders = [item for item in st.session_state.orders if item["project_id"] != p["id"]]
                                        st.session_state.delete_proj_target = None
                                        persist_state()
                                        st.session_state.toast_message = f"🗑️ 已成功永久刪除專案：{p['name']}"
                                        st.rerun()
                                    else:
                                        st.error("❌ 密碼錯誤！刪除失敗。")
                            with c_cancel:
                                cancel_del = st.form_submit_button("❌ 取消")
                                if cancel_del:
                                    st.session_state.delete_proj_target = None
                                    st.rerun()
                st.markdown("---")
        else:
            st.info("目前尚無任何專案。")
                    
    with tab_f:
        st.subheader("➕ 新增口味")
        all_proj_options = {p["name"]: p["id"] for p in st.session_state.projects}
        
        if all_proj_options:
            with st.form("new_flavor_form"):
                target_proj_name = st.selectbox("選擇專案", list(all_proj_options.keys()))
                target_proj_id = all_proj_options[target_proj_name]
                
                flavor_name = st.text_input("口味名稱 (例如：法式經典奶酥)")
                flavor_price = st.number_input("單價 (NT$)", min_value=0, value=280, step=10)
                initial_stock = st.number_input("初始庫存數量 (盒)", min_value=0, value=50, step=5)
                flavor_color = st.color_picker("按鈕與圖表顯示顏色", "#8D6E63")
                
                add_pwd = st.text_input("新增口味管理員密碼", type="password")
                add_flavor_btn = st.form_submit_button("確認新增口味")
                if add_flavor_btn and add_pwd != admin:
                    st.error("管理員密碼錯誤")
                elif add_flavor_btn and flavor_name:
                    new_fav_id = f"fav_{uuid4().hex}"
                    st.session_state.flavors.append({
                        "id": new_fav_id,
                        "project_id": target_proj_id,
                        "name": flavor_name,
                        "price": flavor_price,
                        "stock": initial_stock,
                        "color": flavor_color
                    })
                    persist_state()
                    st.session_state.toast_message = f"✅ 成功為【{target_proj_name}】新增口味：{flavor_name}！"
                    st.rerun()
                    
            st.markdown("---")
            st.subheader("✏️ 現有口味清單 (支援編輯與刪除)")
            
            if st.session_state.flavors:
                for idx, f in enumerate(list(st.session_state.flavors)):
                    proj_name = next((p["name"] for p in st.session_state.projects if p["id"] == f["project_id"]), "未知專案")
                    
                    with st.expander(f"📦 [{proj_name}] {f['name']} (售價: NT${f['price']} | 庫存: {f['stock']}盒)"):
                        with st.form(f"edit_flavor_form_{f['id']}_{idx}"):
                            edit_name = st.text_input("修改口味名稱", value=f['name'], key=f"ename_{f['id']}_{idx}")
                            edit_price = st.number_input("修改單價 (NT$)", min_value=0, value=f['price'], step=10, key=f"eprice_{f['id']}_{idx}")
                            edit_color = st.color_picker("修改按鈕顏色", value=f.get('color', '#8D6E63'), key=f"ecolor_{f['id']}_{idx}")
                            
                            c_save, c_del = st.columns(2)
                            with c_save:
                                save_btn = st.form_submit_button("💾 儲存變更")
                                if save_btn:
                                    f['name'] = edit_name
                                    f['price'] = edit_price
                                    f['color'] = edit_color
                                    persist_state()
                                    st.session_state.toast_message = f"✅ 成功更新【{edit_name}】資訊！"
                                    st.rerun()
                            with c_del:
                                remove_pwd = st.text_input("刪除口味管理員密碼", type="password")
                                delete_btn = st.form_submit_button("🗑️ 刪除此口味")
                                if delete_btn and remove_pwd != admin:
                                    st.error("管理員密碼錯誤")
                                elif delete_btn:
                                    st.session_state.flavors = [item for item in st.session_state.flavors if item["id"] != f["id"]]
                                    if f['id'] in st.session_state.pos_cart:
                                        del st.session_state.pos_cart[f['id']]
                                    persist_state()
                                    st.session_state.toast_message = f"🗑️ 已刪除口味：{f['name']}"
                                    st.rerun()
            else:
                st.info("目前尚無任何口味資料。")
        else:
            st.info("請先至左側建立專案。")