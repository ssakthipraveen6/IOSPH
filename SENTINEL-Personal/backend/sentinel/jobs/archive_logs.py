from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pyarrow.parquet as pq


def archive_day(client, day: date, nas_dir: Path, database: str = "sentinel") -> Path:
    """Export one UTC day of otel_logs to nas_dir/logs/YYYY/MM/DD.parquet."""
    start = datetime(day.year, day.month, day.day, 0, 0, tzinfo=timezone.utc)
    end = start + timedelta(days=1)

    out_path = nas_dir / "logs" / f"{day.year:04d}" / f"{day.month:02d}" / f"{day.day:02d}.parquet"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    sql = (
        f"SELECT * FROM {database}.otel_logs "
        f"WHERE Timestamp >= {{start:DateTime64(3)}} AND Timestamp < {{end:DateTime64(3)}} "
        f"ORDER BY Timestamp ASC"
    )
    table = client.query_arrow(sql, parameters={"start": start, "end": end})

    if out_path.exists():
        existing = pq.read_metadata(out_path)
        if existing.num_rows == table.num_rows:
            return out_path

    pq.write_table(table, out_path, compression="zstd")
    return out_path
