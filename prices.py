import requests, logging, argparse, time, os, urllib, configparser
from datetime import datetime
from sqlalchemy import create_engine, text

logging.basicConfig(filename='ingest.log', level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# --- Smart Configuration ---
IS_GITHUB_ACTIONS = os.getenv('GITHUB_ACTIONS') == 'true'
if IS_GITHUB_ACTIONS:
    logging.info("Running in GITHUB ACTIONS environment.")
    ALPHA_VANTAGE_API_KEY = os.getenv('ALPHA_VANTAGE_API_KEY')
    FINNHUB_API_KEY = os.getenv('FINNHUB_API_KEY')
    DB_SERVER = os.getenv('DB_SERVER')
    DB_NAME = os.getenv('DB_NAME')
    DB_USER = os.getenv('DB_USER')
    DB_PASSWORD = os.getenv('DB_PASSWORD')
    DB_DRIVER = os.getenv('DB_DRIVER')
    driver_safe = urllib.parse.quote_plus(DB_DRIVER if DB_DRIVER else '')
    CONN_URL = f"mssql+pyodbc://{DB_USER}:{DB_PASSWORD}@{DB_SERVER}/{DB_NAME}?driver={driver_safe}"
else:
    logging.info("Running in LOCAL environment.")
    config = configparser.ConfigParser()
    config.read('config.ini')
    db_config = config['database']
    api_config = config['api_keys']
    ALPHA_VANTAGE_API_KEY = api_config['alpha_vantage']
    FINNHUB_API_KEY = api_config['finnhub']
    driver_safe = urllib.parse.quote_plus(db_config['driver'])
    CONN_URL = f"mssql+pyodbc://@{db_config['server']}/{db_config['database']}?driver={driver_safe}&trusted_connection={db_config['trusted_connection']}"

def fetch_historical_data(tickers, conn):
    logging.info(f"Starting historical data fetch for {len(tickers)} tickers.")
    three_years_ago = datetime.now().replace(year=datetime.now().year - 3).date()
    for i, ticker in enumerate(tickers):
        try:
            logging.info(f"Fetching historical data for {ticker} ({i+1}/{len(tickers)})...")
            url = f'https://www.alphavantage.co/query?function=TIME_SERIES_DAILY&symbol={ticker}&outputsize=full&apikey={ALPHA_VANTAGE_API_KEY}'
            r = requests.get(url)
            r.raise_for_status()
            data = r.json()
            if 'Time Series (Daily)' not in data:
                logging.warning(f"Could not fetch historical data for {ticker}: {data.get('Note', 'No data found')}")
                continue

            params_to_insert = []
            for date_str, row in data['Time Series (Daily)'].items():
                price_date = datetime.strptime(date_str, '%Y-%m-%d').date()
                if price_date >= three_years_ago:
                    params = {
                        "ticker": ticker, "pdate": price_date, "open": row['1. open'], "high": row['2. high'], 
                        "low": row['3. low'], "close": row['4. close'], "volume": row['5. volume']
                    }
                    params_to_insert.append(params)

            if params_to_insert:
                with conn.begin() as transaction:
                    logging.info(f"Staging {len(params_to_insert)} rows (last 3 years) for {ticker}...")
                    conn.execute(text("CREATE TABLE #StageHistory (Ticker VARCHAR(10), PriceDate DATE, OpenPrice DECIMAL(18, 4), HighPrice DECIMAL(18, 4), LowPrice DECIMAL(18, 4), ClosePrice DECIMAL(18, 4), Volume BIGINT);"))
                    insert_stmt = text("INSERT INTO #StageHistory (Ticker, PriceDate, OpenPrice, HighPrice, LowPrice, ClosePrice, Volume) VALUES (:ticker, :pdate, :open, :high, :low, :close, :volume);")
                    conn.execute(insert_stmt, params_to_insert)
                    merge_stmt = text("MERGE DailyPriceHistory AS target USING #StageHistory AS source ON (target.Ticker = source.Ticker AND target.PriceDate = source.PriceDate) WHEN NOT MATCHED THEN INSERT (Ticker, PriceDate, OpenPrice, HighPrice, LowPrice, ClosePrice, Volume) VALUES (source.Ticker, source.PriceDate, source.OpenPrice, source.HighPrice, source.LowPrice, source.ClosePrice, source.Volume);")
                    conn.execute(merge_stmt)
                    conn.execute(text("DROP TABLE #StageHistory;"))
                logging.info(f"Successfully merged data for {ticker}.")

        except Exception as e:
            logging.error(f"An error occurred for {ticker}: {e}")
        finally:
            logging.info("Pausing for 15 seconds...")
            time.sleep(15)
    logging.info("Historical data fetch complete.")

def fetch_realtime_quotes(conn):
    logging.info("Starting real-time quote fetch.")
    result = conn.execute(text("SELECT DISTINCT Ticker FROM PortfolioTransactions"))
    tickers_in_portfolio = [row[0] for row in result]
    if not tickers_in_portfolio:
        logging.info("No tickers in portfolio. Skipping.")
        return
    for ticker in tickers_in_portfolio:
        try:
            url = f'https://finnhub.io/api/v1/quote?symbol={ticker}&token={FINNHUB_API_KEY}'
            r = requests.get(url)
            r.raise_for_status()
            data = r.json()
            if 'c' in data and data['c'] != 0:
                stmt = text("MERGE RealTimeQuotes AS target USING (SELECT :ticker AS Ticker, :price AS CurrentPrice, :now as LastUpdated) AS source ON (target.Ticker = source.Ticker) WHEN MATCHED THEN UPDATE SET CurrentPrice = source.CurrentPrice, LastUpdated = source.LastUpdated WHEN NOT MATCHED THEN INSERT (Ticker, CurrentPrice, LastUpdated) VALUES (source.Ticker, source.CurrentPrice, source.LastUpdated);")
                conn.execute(stmt, {"ticker": ticker, "price": data['c'], "now": datetime.now()})
                conn.commit()
                logging.info(f"Updated {ticker} with price: {data['c']}")
        except Exception as e:
            logging.error(f"Failed to update real-time quote for {ticker}: {e}")
    logging.info("Real-time quote fetch complete.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stock data ingestion script.")
    parser.add_argument("--mode", type=str, required=True, choices=['historical', 'realtime'], help="Mode to run.")
    args = parser.parse_args()
    try:
        engine = create_engine(CONN_URL)
        with engine.connect() as conn:
            logging.info("Database connection successful.")
            if args.mode == 'historical':
                TICKERS_TO_TRACK = {'AAPL': 'Apple Inc.', 'MSFT': 'Microsoft Corporation', 'GOOGL': 'Alphabet Inc.', 'AMZN': 'Amazon.com, Inc.', 'TSLA': 'Tesla, Inc.', 'NVDA': 'NVIDIA Corporation', 'JPM': 'JPMorgan Chase & Co.', 'JNJ': 'Johnson & Johnson', 'V': 'Visa Inc.', 'PG': 'Procter & Gamble Co.', 'UNH': 'UnitedHealth Group Inc.', 'HD': 'The Home Depot, Inc.', 'MA': 'Mastercard Incorporated', 'DIS': 'The Walt Disney Company', 'BAC': 'Bank of America Corp', 'PFE': 'Pfizer Inc.', 'KO': 'The Coca-Cola Company', 'XOM': 'Exxon Mobil Corporation', 'WMT': 'Walmart Inc.', 'CVX': 'Chevron Corporation'}
                for ticker, company_name in TICKERS_TO_TRACK.items():
                    stmt = text("IF NOT EXISTS (SELECT 1 FROM Stocks WHERE Ticker = :ticker) INSERT INTO Stocks (Ticker, CompanyName) VALUES (:ticker, :company_name)")
                    conn.execute(stmt, {"ticker": ticker, "company_name": company_name})
                conn.commit()
                fetch_historical_data(list(TICKERS_TO_TRACK.keys()), conn)
            elif args.mode == 'realtime':
                fetch_realtime_quotes(conn)
    except Exception as e:
        logging.error(f"A critical error occurred: {e}", exc_info=True)