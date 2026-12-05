"""Example custom check using Playwright to inspect a licence expiry date."""

from datetime import datetime, timezone
import json
import os
import re

from playwright.sync_api import sync_playwright


def main() -> None:
    target = os.environ["SENTINEL_CHECK_TARGET"]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(target, timeout=30000)
        text = page.inner_text("body")
        browser.close()

    match = re.search(r"(\d{4}-\d{2}-\d{2})", text)
    if not match:
        print(json.dumps({"status": "warning", "message": "Expiry date not found", "metrics": {}}))
        return

    exp = datetime.strptime(match.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
    days_left = (exp - datetime.now(timezone.utc)).days
    status = "critical" if days_left < 7 else "warning" if days_left < 30 else "ok"
    print(
        json.dumps(
            {
                "status": status,
                "message": f"Licence expires in {days_left} days",
                "metrics": {"days_left": days_left},
            }
        )
    )


if __name__ == "__main__":
    main()
