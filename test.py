import configparser
from sqlalchemy import create_engine

print("--- Starting Render Connection Test ---")

try:
    # 1. Read the config.ini file
    config = configparser.ConfigParser()
    config.read('config.ini')
    print("Successfully read config.ini file.")

    # 2. Get the full connection URL from the file
    connection_url = config['database']['connection_url']
    print("Found connection URL in config file.")
    
    # 3. IMPORTANT: Add the '+psycopg2' driver name for SQLAlchemy
    # The URL from Render is 'postgresql://' but SQLAlchemy needs 'postgresql+psycopg2://'
    if "postgresql://" in connection_url:
        connection_url = connection_url.replace("postgresql://", "postgresql+psycopg2://", 1)
        print("Formatted connection URL for SQLAlchemy.")

    # 4. Attempt to connect to the database
    print("Attempting to connect to Render...")
    engine = create_engine(connection_url)
    with engine.connect() as conn:
        print("\n✅✅✅ CONNECTION SUCCESSFUL! ✅✅✅")
        print("Your Render connection URL and credentials are correct.")

except Exception as e:
    print("\n❌❌❌ CONNECTION FAILED. ❌❌❌")
    print(f"\nError details: {e}")

print("\n--- Test Complete ---")