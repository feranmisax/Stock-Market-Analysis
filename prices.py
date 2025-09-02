import requests
import pyodbc
import logging
import argparse
from datetime import datetime
import time
import os

# --- 1. SETUP LOGGING ---
logging.basicConfig(filename='ingest.log', level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# --- READ FROM ENVIRONMENT VARIABLES (FOR GITHUB ACTIONS) ---
ALPHA_VANTAGE_API_KEY = os.getenv('ALPHA_VANTAGE_API_KEY')
FINNHUB_API_KEY = os.getenv('FINNHUB_API_KEY')
DB_SERVER = os.getenv('DB_SERVER')
DB_NAME = os.getenv('DB_NAME')
DB_USER = os.getenv('DB_USER')
DB_PASSWORD = os.getenv('DB_PASSWORD')
DB_DRIVER = os.getenv('DB_DRIVER')

CONN_STR = f'DRIVER={DB_DRIVER};SERVER={DB_SERVER};DATABASE={DB_NAME};UID={DB_USER};PWD={DB_PASSWORD};'

# --- 2. DEFINE DATA FETCHING FUNCTIONS ---
def fetch_historical_data(tickers, cursor, conn):
    logging.info(f"Starting historical data fetch for {len(tickers)} tickers.")
    for i, ticker in enumerate(tickers):
        try:
            logging.info(f"Fetching historicals for {ticker} ({i+1}/{len(tickers)})...")
            url = f'https://www.alphavantage.co/query?function=TIME_SERIES_DAILY&symbol={ticker}&outputsize=full&apikey={ALPHA_VANTAGE_API_KEY}'
            r = requests.get(url)
            r.raise_for_status()
            data = r.json()
            if 'Time Series (Daily)' not in data:
                logging.warning(f"Could not fetch data for {ticker}. Note: {data.get('Note', 'No data found')}")
                continue
            sql_insert = "INSERT INTO DailyPriceHistory (Ticker, PriceDate, OpenPrice, HighPrice, LowPrice, ClosePrice, Volume) SELECT ?, ?, ?, ?, ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM DailyPriceHistory WHERE Ticker = ? AND PriceDate = ?);"
            for index_date, row in data['Time Series (Daily)'].items():
                price_date = datetime.strptime(index_date, '%Y-%m-%d').date()
                cursor.execute(sql_insert, ticker, price_date, row['1. open'], row['2. high'], row['3. low'], row['4. close'], row['5. volume'], ticker, price_date)
            conn.commit()
            logging.info(f"Successfully updated historicals for {ticker}.")
        except Exception as e:
            logging.error(f"An error occurred for {ticker}: {e}")
        finally:
            logging.info("Pausing for 15 seconds to respect API rate limit...")
            time.sleep(15) 
    logging.info("Historical data fetch complete.")

def fetch_realtime_quotes(cursor, conn):
    logging.info("Starting real-time quote fetch.")
    cursor.execute("SELECT DISTINCT Ticker FROM PortfolioTransactions")
    tickers_in_portfolio = [row.Ticker for row in cursor.fetchall()]
    if not tickers_in_portfolio:
        logging.info("No tickers in portfolio. Skipping real-time fetch.")
        return
    for ticker in tickers_in_portfolio:
        try:
            url = f'https://finnhub.io/api/v1/quote?symbol={ticker}&token={FINNHUB_API_KEY}'
            r = requests.get(url)
            r.raise_for_status()
            data = r.json()
            if 'c' in data and data['c'] != 0:
                cursor.execute("MERGE RealTimeQuotes AS target USING (SELECT ? AS Ticker, ? AS CurrentPrice, ? as LastUpdated) AS source ON (target.Ticker = source.Ticker) WHEN MATCHED THEN UPDATE SET CurrentPrice = source.CurrentPrice, LastUpdated = source.LastUpdated WHEN NOT MATCHED THEN INSERT (Ticker, CurrentPrice, LastUpdated) VALUES (source.Ticker, source.CurrentPrice, source.LastUpdated);", ticker, data['c'], datetime.now())
                conn.commit()
                logging.info(f"Updated {ticker} with price: {data['c']}")
            else:
                logging.warning(f"No current price in response for {ticker}.")
        except Exception as e:
            logging.error(f"Failed to update real-time quote for {ticker}: {e}")
    logging.info("Real-time quote fetch complete.")

# --- 3. MAIN EXECUTION BLOCK ---
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stock data ingestion script.")
    parser.add_argument("--mode", type=str, required=True, choices=['historical', 'realtime'],
                        help="Mode to run: 'historical' or 'realtime'.")
    args = parser.parse_args()
    try:
        conn = pyodbc.connect(CONN_STR)
        cursor = conn.cursor()
        logging.info("Database connection successful.")
        if args.mode == 'historical':
            TICKERS_TO_TRACK = {'AAPL': 'Apple Inc.', 'MSFT': 'Microsoft Corporation', 'GOOGL': 'Alphabet Inc.', 'AMZN': 'Amazon.com, Inc.', 'TSLA': 'Tesla, Inc.', 'NVDA': 'NVIDIA Corporation', 'JPM': 'JPMorgan Chase & Co.', 'JNJ': 'Johnson & Johnson', 'V': 'Visa Inc.', 'PG': 'Procter & Gamble Co.', 'UNH': 'UnitedHealth Group Inc.', 'HD': 'The Home Depot, Inc.', 'MA': 'Mastercard Incorporated', 'DIS': 'The Walt Disney Company', 'BAC': 'Bank of America Corp', 'PFE': 'Pfizer Inc.', 'KO': 'The Coca-Cola Company', 'XOM': 'Exxon Mobil Corporation', 'WMT': 'Walmart Inc.', 'CVX': 'Chevron Corporation'}
            for ticker, company_name in TICKERS_TO_TRACK.items():
                cursor.execute("IF NOT EXISTS (SELECT 1 FROM Stocks WHERE Ticker = ?) INSERT INTO Stocks (Ticker, CompanyName) VALUES (?, ?)", ticker, ticker, company_name)
            conn.commit()
            fetch_historical_data(list(TICKERS_TO_TRACK.keys()), cursor, conn)
        elif args.mode == 'realtime':
            fetch_realtime_quotes(cursor, conn)
    except Exception as e:
        print(f"A critical error occurred. Check ingest.log for details.")
        logging.error(f"A critical error occurred: {e}", exc_info=True)
    finally:
        if 'conn' in locals() and conn:
            cursor.close()
            conn.close()
            logging.info("Database connection closed.")