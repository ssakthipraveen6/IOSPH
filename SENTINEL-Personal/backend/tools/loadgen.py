import argparse
from datetime import datetime, timezone

from sentinel.collect.writer import MetricWriter
from sentinel.config import Settings
from sentinel.stores.metrics import Sample


def push_synthetic_batch(writer: MetricWriter, host_count: int = 2000) -> int:
    now = datetime.now(timezone.utc)
    samples = [
        Sample(
            name="system_cpu_utilization",
            labels={"host": f"host-{i:04d}.prod.local"},
            value=float((i % 80) + 10),
            at=now,
        )
        for i in range(host_count)
    ]
    writer.write(samples)
    return len(samples)


def main() -> None:
    p = argparse.ArgumentParser(prog="loadgen")
    p.add_argument("--hosts", type=int, default=2000)
    args = p.parse_args()
    settings = Settings()
    writer = MetricWriter(settings.victoria_nodes)
    count = push_synthetic_batch(writer, host_count=args.hosts)
    print(f"Pushed {count} samples")


if __name__ == "__main__":
    main()
