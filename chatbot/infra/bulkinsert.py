import pandas as pd
import math
import os

# Load the CSV
df = pd.read_csv(r"../airlines_flights_data.csv")

table_name = "dbo.AirlinesFlights"
batch_size = 10000   # number of rows per file
total_rows = len(df)
num_files = math.ceil(total_rows / batch_size)

os.makedirs("sql_batches", exist_ok=True)

for i in range(num_files):
    start = i * batch_size
    end = min((i + 1) * batch_size, total_rows)
    insert_statements = []

    for _, row in df.iloc[start:end].iterrows():
        values = []
        for val in row:
            if pd.isna(val):
                values.append("NULL")
            elif isinstance(val, str):
                values.append("'" + val.replace("'", "''") + "'")
            else:
                values.append(str(val))
        stmt = f"INSERT INTO {table_name} VALUES ({', '.join(values)});"
        insert_statements.append(stmt)

    file_name = f"sql_batches/airlines_inserts_part{i+1}.sql"
    with open(file_name, "w", encoding="utf-8") as f:
        f.write("\n".join(insert_statements))

print(f"✅ Generated {num_files} SQL files in 'sql_batches' folder, {batch_size} rows each (last file may be smaller).")
