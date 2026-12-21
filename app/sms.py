import os
import re
import json
import base64

from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")


class JarchiError(Exception):
    pass


def normalize_phone(phone: str) -> str:
    phone = re.sub(r"[\s\-()]", "", phone)

    if phone.startswith("+98"):
        phone = "0" + phone[3:]
    elif phone.startswith("0098"):
        phone = "0" + phone[4:]

    if not re.fullmatch(r"09\d{9}", phone):
        raise ValueError("Invalid mobile number")

    return phone


def send_guest_credentials(
    phone: str,
    username: str,
    password: str
) -> dict:

    api_url = os.getenv("JARCHI_API_URL", "")
    client_uuid = os.getenv("JARCHI_CLIENT_UUID", "")
    client_secret = os.getenv("JARCHI_CLIENT_SECRET", "")
    template = os.getenv("JARCHI_TEMPLATE", "unifi_login")

    if not all([api_url, client_uuid, client_secret, template]):
        raise JarchiError("Jarchi configuration is incomplete")

    phone = normalize_phone(phone)

    payload = {
        "channel": "SMS",
        "recipients": [phone],
        "template": template,
        "variables": {
            "username": username,
            "password": password
        }
    }

    credentials = f"{client_uuid}:{client_secret}".encode()
    authorization = base64.b64encode(credentials).decode()

    request = Request(
        api_url,
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Basic {authorization}",
            "Content-Type": "application/json",
            "Accept": "application/json"
        },
        method="POST"
    )

    try:
        with urlopen(request, timeout=20) as response:
            body = response.read().decode("utf-8", errors="replace")

            return {
                "success": True,
                "http_status": response.status,
                "response": body
            }

    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")

        raise JarchiError(
            f"Jarchi HTTP error {exc.code}: {body[:300]}"
        ) from exc

    except URLError as exc:
        raise JarchiError(
            f"Jarchi connection failed: {exc.reason}"
        ) from exc
