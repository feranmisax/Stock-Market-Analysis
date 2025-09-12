import requests, logging, argparse, time, os, urllib, configparser
from datetime import datetime
from sqlalchemy import create_engine, text

logging.basicConfig(filename='ingest.log', level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

IS_GITHUB_ACTIONS = os.getenv('GITHUB_ACTIONS') == 'true'
if IS_GITHUB_ACTIONS:
    logging.info("Running in GITHUB ACTIONS environment.")
    ALPHA_VANTAGE_API_KEY = os.getenv('ALPHA_VANTAGE_API_KEY')
    FINNHUB_API_KEY = os.getenv('FINNHUB_API_KEY')
    SERVICE_URI = os.getenv('DATABASE_URL')
else:
    logging.info("Running in LOCAL environment.")
    config = configparser.ConfigParser()
    config.read('config.ini')
    api_config = config['api_keys']
    db_config = config['database']
    ALPHA_VANTAGE_API_KEY = api_config['alpha_vantage']
    FINNHUB_API_KEY = api_config['finnhub']
    SERVICE_URI = db_config['service_uri']

CONN_URL = SERVICE_URI.replace("postgres://", "postgresql+psycopg2://", 1)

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
                    params = {"ticker": ticker, "pdate": price_date, "open": row['1. open'], "high": row['2. high'], "low": row['3. low'], "close": row['4. close'], "volume": row['5. volume']}
                    params_to_insert.append(params)
            if params_to_insert:
                with conn.begin() as transaction:
                    stmt = text("INSERT INTO public.dailypricehistory (ticker, pricedate, openprice, highprice, lowprice, closeprice, volume) VALUES (:ticker, :pdate, :open, :high, :low, :close, :volume) ON CONFLICT (ticker, pricedate) DO NOTHING;")
                    conn.execute(stmt, params_to_insert)
                logging.info(f"Successfully inserted/updated data for {ticker}.")
        except Exception as e:
            logging.error(f"An error occurred for {ticker}: {e}")
        finally:
            logging.info("Pausing for 15 seconds...")
            time.sleep(15)
    logging.info("Historical data fetch complete.")

def fetch_realtime_quotes(conn):
    logging.info("Starting real-time quote fetch.")
    result = conn.execute(text("SELECT DISTINCT ticker FROM public.portfoliotransactions"))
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
                stmt = text("INSERT INTO public.realtimequotes (ticker, currentprice, lastupdated) VALUES (:ticker, :price, :now) ON CONFLICT (ticker) DO UPDATE SET currentprice = EXCLUDED.currentprice, lastupdated = EXCLUDED.lastupdated;")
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
                    stmt = text("INSERT INTO public.stocks (ticker, companyname) VALUES (:ticker, :company_name) ON CONFLICT (ticker) DO NOTHING;")
                    conn.execute(stmt, {"ticker": ticker, "company_name": company_name})
                conn.commit()
                fetch_historical_data(list(TICKERS_TO_TRACK.keys()), conn)
            elif args.mode == 'realtime':
                fetch_realtime_quotes(conn)
    except Exception as e:
        logging.error(f"A critical error occurred: {e}", exc_info=True)