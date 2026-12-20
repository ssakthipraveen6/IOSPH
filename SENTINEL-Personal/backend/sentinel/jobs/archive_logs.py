from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


def archive_day(client, day: date, nas_dir: Path, database: str = "sentinel") -> Path:
    """Export one UTC day of otel_logs to nas_dir/logs/YYYY/MM/DD.parquet.

    Uses count-first skip and streams Arrow batches into a .part file before atomic rename.
    """
    start = datetime(day.year, day.month, day.day, 0, 0, tzinfo=timezone.utc)
    end = start + timedelta(days=1)

    out_path = nas_dir / "logs" / f"{day.year:04d}" / f"{day.month:02d}" / f"{day.day:02d}.parquet"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    params = {"start": start, "end": end}

    # Count first when query_rows is available and skip if archive already matches.
    expected_rows: int | None = None
    if hasattr(client, "query_rows"):
        count_sql = (
            f"SELECT count() FROM {database}.otel_logs "
            f"WHERE Timestamp >= {{start:DateTime64(3)}} AND Timestamp < {{end:DateTime64(3)}}"
        )
        rows = client.query_rows(count_sql, parameters=params)
        if rows and rows[0]:
            expected_rows = int(rows[0][0])
        if out_path.exists() and expected_rows is not None:
            existing = pq.read_metadata(out_path)
            if existing.num_rows == expected_rows:
                return out_path
        if expected_rows == 0 and not out_path.exists():
            return out_path

    sql = (
        f"SELECT * FROM {database}.otel_logs "
        f"WHERE Timestamp >= {{start:DateTime64(3)}} AND Timestamp < {{end:DateTime64(3)}} "
        f"ORDER BY Timestamp ASC"
    )
    part_path = out_path.with_suffix(".parquet.part")
    try:
        if hasattr(client, "query_arrow_stream"):
            writer: pq.ParquetWriter | None = None
            written_rows = 0
            try:
                for batch in client.query_arrow_stream(sql, parameters=params):
                    tbl = batch if isinstance(batch, pa.Table) else pa.Table.from_batches([batch])
                    if writer is None:
                        writer = pq.ParquetWriter(part_path, tbl.schema, compression="zstd")
                    writer.write_table(tbl)
                    written_rows += tbl.num_rows
            finally:
                if writer is not None:
                    writer.close()
            if written_rows == 0 and not part_path.exists():
                return out_path
            part_path.replace(out_path)
            return out_path

        table = client.query_arrow(sql, parameters=params)
        if out_path.exists():
            existing = pq.read_metadata(out_path)
            if existing.num_rows == table.num_rows:
                return out_path
        pq.write_table(table, part_path, compression="zstd")
        part_path.replace(out_path)
        return out_path
    except Exception:
        part_path.unlink(missing_ok=True)
        raise
