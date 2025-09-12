import streamlit as st
import configparser
import pandas as pd
from datetime import datetime
from sqlalchemy import create_engine, text

# --- Smart Database Connection ---
def get_db_connection():
    try: # Try to connect using Streamlit Cloud secrets
        service_uri = st.secrets["database"]["service_uri"]
    except Exception: # Fall back to local config.ini if secrets aren't found
        config = configparser.ConfigParser()
        config.read('config.ini')
        service_uri = config['database']['service_uri']
    
    # SQLAlchemy requires the driver name in the URL
    conn_url = service_uri.replace("postgres://", "postgresql+psycopg2://", 1)
    engine = create_engine(conn_url)
    return engine.connect()

# --- Function to Fetch Stock List for Dropdown ---
def get_tracked_stocks():
    try:
        conn = get_db_connection()
        # Use lowercase column names for PostgreSQL
        df = pd.read_sql("SELECT ticker, companyname FROM public.stocks ORDER BY companyname ASC", conn)
        # Use lowercase .companyname and .ticker
        stock_list = [f"{row.companyname} ({row.ticker})" for index, row in df.iterrows()]
        conn.close()
        return stock_list
    except Exception as e:
        st.error(f"Could not load stock list from database. Have you run the historical script? Error: {e}")
        return []

# --- Streamlit App Layout ---
st.set_page_config(page_title="Stock Portfolio Tracker", layout="wide")
st.title("📈 Stock Portfolio Tracker")
st.markdown('<meta http-equiv="refresh" content="300">', unsafe_allow_html=True)

# --- Transaction Input Form ---
with st.form("transaction_form", clear_on_submit=True):
    st.write("### Log a New Transaction")
    stock_list = get_tracked_stocks()
    col1, col2, col3 = st.columns(3)
    with col1:
        selected_stock = st.selectbox("Stock", options=stock_list)
        transaction_type = st.selectbox("Transaction Type", ["Buy", "Sell"])
    with col2:
        quantity = st.number_input("Quantity", min_value=0.0, format="%.4f")
        price_per_share = st.number_input("Price Per Share", min_value=0.0, format="%.4f")
    with col3:
        transaction_date = st.date_input("Transaction Date", datetime.now())

    submitted = st.form_submit_button("Submit Transaction")

# --- Form Submission Logic ---
if submitted:
    if selected_stock:
        ticker = selected_stock.split('(')[-1].replace(')', '')
    else: ticker = ""
    if not ticker or quantity <= 0 or price_per_share <= 0:
        st.warning("Please fill out all fields with valid values.")
    else:
        try:
            conn = get_db_connection()
            stmt = text("INSERT INTO public.portfoliotransactions (ticker, transactiontype, transactiondate, quantity, pricepershare) VALUES (:ticker, :ttype, :tdate, :quantity, :price);")
            conn.execute(stmt, {"ticker": ticker.upper(), "ttype": transaction_type, "tdate": transaction_date, "quantity": quantity, "price": price_per_share})
            conn.commit()
            conn.close()
            st.success(f"Successfully logged {transaction_type} of {quantity} shares of {ticker}!")
        except Exception as e:
            st.error(f"An error occurred: {e}")

# --- Display BOTH Portfolio Summary AND Transaction History ---
st.header("Portfolio Summary")
try:
    conn = get_db_connection()
    summary_df = pd.read_sql("SELECT * FROM public.vw_portfolio_performance ORDER BY marketvalue DESC", conn)
    st.dataframe(summary_df)
    conn.close()
except Exception as e:
    st.error(f"Could not load portfolio summary: {e}")

st.header("Transaction History")
try:
    conn = get_db_connection()
    # --- THIS QUERY IS NOW CORRECTED for PostgreSQL ---
    history_query = """
        SELECT
            t.transactiondate,
            s.companyname,
            t.ticker, 
            t.transactiontype,
            t.quantity,
            t.pricepershare
        FROM
            public.portfoliotransactions t
        LEFT JOIN
            public.stocks s ON t.ticker = s.ticker
        ORDER BY
            t.transactiondate DESC;
    """
    history_df = pd.read_sql(history_query, conn)
    st.dataframe(history_df)
    conn.close()
except Exception as e:
    st.error(f"Could not load transaction history: {e}")