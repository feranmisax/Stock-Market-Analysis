import streamlit as st
import pyodbc
import configparser
import pandas as pd
from datetime import datetime

# --- Smart Database Connection (Final, Most Robust Version) ---
def get_db_connection():
    try:
        # This will ONLY succeed if running in Streamlit Cloud AND secrets are set
        db_config = st.secrets["database"]
        # Use SQL Server Authentication for cloud deployment
        conn_str = f"DRIVER={{{db_config['driver']}}};SERVER={db_config['server']};DATABASE={db_config['database']};UID={db_config['username']};PWD={db_config['password']};"
    except Exception:
        # This block will run if the 'try' block fails for any reason (e.g., running locally)
        config = configparser.ConfigParser()
        config.read('config.ini')
        db_config = config['database']
        # Use Windows Authentication for local development
        conn_str = f"DRIVER={{{db_config['driver']}}};SERVER={db_config['server']};DATABASE={db_config['database']};Trusted_Connection={db_config['trusted_connection']};"

    return pyodbc.connect(conn_str)

def get_tracked_stocks():
    try:
        conn = get_db_connection()
        df = pd.read_sql("SELECT Ticker, CompanyName FROM Stocks ORDER BY CompanyName ASC", conn)
        stock_list = [f"{row.CompanyName} ({row.Ticker})" for index, row in df.iterrows()]
        conn.close()
        return stock_list
    except Exception as e:
        st.error(f"Could not load stock list from database. Have you run the historical script? Error: {e}")
        return []

st.set_page_config(page_title="Stock Portfolio Tracker", layout="wide")
st.title("📈 Stock Portfolio Tracker")
st.markdown('<meta http-equiv="refresh" content="300">', unsafe_allow_html=True)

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

if submitted:
    if selected_stock:
        ticker = selected_stock.split('(')[-1].replace(')', '')
    else: ticker = ""
    if not ticker or quantity <= 0 or price_per_share <= 0:
        st.warning("Please fill out all fields with valid values.")
    else:
        try:
            conn = get_db_connection()
            cursor = conn.cursor()
            insert_sql = "INSERT INTO PortfolioTransactions (Ticker, TransactionType, TransactionDate, Quantity, PricePerShare) VALUES (?, ?, ?, ?, ?);"
            cursor.execute(insert_sql, ticker.upper(), transaction_type, transaction_date, quantity, price_per_share)
            conn.commit()
            st.success(f"Successfully logged {transaction_type} of {quantity} shares of {ticker}!")
            cursor.close()
            conn.close()
        except Exception as e:
            st.error(f"An error occurred: {e}")

st.header("Portfolio Summary")
try:
    with get_db_connection() as conn:
        summary_df = pd.read_sql("SELECT CompanyName, Ticker, CurrentShares, AverageCost, CurrentPrice, MarketValue, ProfitLoss FROM vw_PortfolioPerformance ORDER BY MarketValue DESC", conn)
        st.dataframe(summary_df)
except Exception as e:
    st.error(f"Could not load portfolio summary: {e}")

st.header("Transaction History")
try:
    with get_db_connection() as conn:
        history_df = pd.read_sql('SELECT t.TransactionDate, s.CompanyName, t.Ticker, t.TransactionType, t.Quantity, t.PricePerShare FROM PortfolioTransactions t LEFT JOIN Stocks s ON t.Ticker = s.Ticker ORDER BY t.TransactionDate DESC;', conn)
        st.dataframe(history_df)
except Exception as e:
    st.error(f"Could not load transaction history: {e}")