from pathlib import Path
import pandas as pd

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "upload_sample.csv"
TARGET = HERE / "upload_sample.parquet"

# Install pyarrow first: pip install pyarrow
# This script creates a genuine Parquet file from the CSV fixture.
df = pd.read_csv(SOURCE)
df.to_parquet(TARGET, index=False, engine="pyarrow")
print(f"Created: {TARGET}")
