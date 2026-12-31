"""List saved Browserless profile metadata without starting a browser."""
import json
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv


def list_profiles(client, token):
    profiles = []
    while True:
        response = client.get("https://production-sfo.browserless.io/profiles",
                              params={"token": token, "limit": 100, "offset": len(profiles)})
        response.raise_for_status()
        page = response.json()
        if not isinstance(page, list):
            raise ValueError
        profiles.extend((item["name"], item["cookieCount"]) for item in page)
        if len(page) < 100:
            return profiles


def main():
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    token = os.getenv("BROWSERLESS_TOKEN", "").strip()
    if not token:
        raise SystemExit("Missing BROWSERLESS_TOKEN in .env")
    try:
        with httpx.Client(timeout=15) as client:
            profiles = list_profiles(client, token)
    except httpx.HTTPStatusError as exc:
        raise SystemExit(f"Browserless returned HTTP {exc.response.status_code}") from None
    except httpx.RequestError:
        raise SystemExit("Cannot reach Browserless. Check network access and DNS.") from None
    except (KeyError, TypeError, ValueError):
        raise SystemExit("Unexpected Browserless profile response.") from None
    print(f"Saved Browserless profiles: {len(profiles)}")
    for name, count in profiles:
        print(f"{json.dumps(name)}  ({count} cookies)")


if __name__ == "__main__":
    main()
