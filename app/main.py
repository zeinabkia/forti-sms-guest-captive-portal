import os
import secrets
import hashlib
import hmac
import logging

from pathlib import Path
from contextlib import asynccontextmanager

import psycopg

from psycopg.rows import dict_row
from fastapi import FastAPI, Form, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.sms import (
    normalize_phone,
    send_guest_credentials,
    JarchiError
)

from passlib.hash import sha512_crypt

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("guest-portal")

BASE_DIR = Path(__file__).resolve().parent
DATABASE_URL = os.environ["DATABASE_URL"]

templates = Jinja2Templates(
    directory=str(BASE_DIR / "templates")
)


def initialize_database():
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS public.guest_accounts (
                id BIGSERIAL PRIMARY KEY,
                phone VARCHAR(20) NOT NULL,
                username VARCHAR(40) UNIQUE NOT NULL,
                password_hash TEXT,
                status VARCHAR(30) NOT NULL DEFAULT 'pending_sms',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                sms_sent_at TIMESTAMPTZ,
                activated_at TIMESTAMPTZ,
                expires_at TIMESTAMPTZ,
                last_login_at TIMESTAMPTZ
            )
        """)


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize_database()
    yield


app = FastAPI(
    title="Rahkar Guest Portal",
    version="1.0.0",
    lifespan=lifespan
)

app.mount(
    "/static",
    StaticFiles(directory=str(BASE_DIR / "static")),
    name="static"
)


def render(request, page, **context):
    return templates.TemplateResponse(
        request=request,
        name=page,
        context=context
    )


def generate_username(conn):
    for _ in range(100):
        username = f"{secrets.randbelow(1_000_000):06d}"

        exists = conn.execute("""
            SELECT 1
            FROM public.guest_accounts
            WHERE username = %s
        """, (username,)).fetchone()

        if not exists:
            return username

    raise RuntimeError("Unable to generate unique username")


def generate_password():
    return f"{secrets.randbelow(100_000):05d}"


def hash_password(password):
    salt = secrets.token_bytes(16)

    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode(),
        salt,
        310000
    )

    return f"{salt.hex()}:{digest.hex()}"


def verify_password(password, stored_hash):
    try:
        salt_hex, digest_hex = stored_hash.split(":")
        salt = bytes.fromhex(salt_hex)

        calculated = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode(),
            salt,
            310000
        )

        return hmac.compare_digest(
            calculated.hex(),
            digest_hex
        )

    except (ValueError, TypeError, AttributeError):
        return False


@app.get("/")
@app.get("/register")
def registration_page(request: Request):
    return render(request, "register.html")


def get_portal_session(conn, state):
    if not state or len(state) > 128:
        return None

    state_hash = hashlib.sha256(state.encode()).hexdigest()

    return conn.execute("""
        SELECT id, magic, post_url, user_mac, ssid,
               account_id, status
        FROM public.portal_sessions
        WHERE state_token_hash = %s
          AND expires_at > NOW()
          AND consumed_at IS NULL
    """, (state_hash,)).fetchone()



@app.post("/register")
def register_user(
    request: Request,
    phone: str = Form(...),
    state: str | None = Form(default=None)
):
    state = state.strip() if state else None
    portal_session = None

    # Validate FortiGate session.
    with psycopg.connect(
        DATABASE_URL,
        row_factory=dict_row
    ) as conn:

        if state:
            portal_session = get_portal_session(conn, state)

            if (
                not portal_session
                or portal_session["status"] != "pending"
            ):
                return render(
                    request,
                    "register.html",
                    error="نشست اتصال معتبر نیست یا منقضی شده است."
                )

    # Normalize mobile number.
    try:
        phone = normalize_phone(phone)
    except ValueError:
        return render(
            request,
            "register.html",
            error="شماره موبایل معتبر نیست.",
            state=state
        )

    # Rate limiting and account creation.
    with psycopg.connect(
        DATABASE_URL,
        row_factory=dict_row
    ) as conn:

        username = phone
        password = generate_password()

        account = conn.execute("""
            INSERT INTO public.guest_accounts (
                phone,
                username,
                password_hash,
                status
            )
            VALUES (%s, %s, %s, 'pending_sms')
            ON CONFLICT (username)
            DO UPDATE SET
                phone = EXCLUDED.phone,
                password_hash = EXCLUDED.password_hash,
                status = 'pending_sms',
                sms_sent_at = NULL
            RETURNING id
        """, (
            phone,
            username,
            hash_password(password)
        )).fetchone()

        account_id = account["id"]

    # Send SMS first. Do not provision RADIUS before Jarchi accepts it.
    try:
        result = send_guest_credentials(
            phone=phone,
            username=username,
            password=password
        )

    except Exception:
        logger.exception(
            "Jarchi SMS request failed for account %s",
            account_id
        )

        with psycopg.connect(DATABASE_URL) as conn:
            conn.execute("""
                UPDATE public.guest_accounts
                SET status = 'sms_failed'
                WHERE id = %s
            """, (account_id,))

        return render(
            request,
            "register.html",
            error="ارسال پیامک موفق نبود. لطفاً بعداً دوباره تلاش کنید.",
            state=state
        )

    # Create RADIUS credentials after SMS acceptance.
    try:
        radius_hash = sha512_crypt.hash(password)

        # All database changes in this block are one transaction.
        with psycopg.connect(DATABASE_URL) as conn:

            conn.execute("""
                DELETE FROM public.radcheck
                WHERE username = %s
            """, (username,))

            conn.execute("""
                DELETE FROM public.radreply
                WHERE username = %s
            """, (username,))

            conn.execute("""
                INSERT INTO public.radcheck
                    (username, attribute, op, value)
                VALUES
                    (%s, 'Crypt-Password', ':=', %s)
            """, (username, radius_hash))

            conn.execute("""
                INSERT INTO public.radreply
                    (username, attribute, op, value)
                VALUES
                    (%s, 'Session-Timeout', ':=', '28800')
            """, (username,))

            updated_account = conn.execute("""
                UPDATE public.guest_accounts
                SET status = 'sms_sent',
                    sms_sent_at = NOW()
                WHERE id = %s
                  AND status = 'pending_sms'
                RETURNING id
            """, (account_id,)).fetchone()

            if not updated_account:
                raise RuntimeError(
                    "Could not activate guest account"
                )

            if state:
                updated_session = conn.execute("""
                    UPDATE public.portal_sessions
                    SET account_id = %s,
                        status = 'credentials_sent'
                    WHERE id = %s
                      AND status = 'pending'
                      AND expires_at > NOW()
                      AND consumed_at IS NULL
                    RETURNING id
                """, (
                    account_id,
                    portal_session["id"]
                )).fetchone()

                if not updated_session:
                    raise RuntimeError(
                        "FortiGate portal session expired"
                    )

    except Exception:
        logger.exception(
            "RADIUS provisioning failed for account %s",
            account_id
        )

        with psycopg.connect(DATABASE_URL) as conn:
            conn.execute("""
                UPDATE public.guest_accounts
                SET status = 'provision_failed'
                WHERE id = %s
            """, (account_id,))

        return render(
            request,
            "register.html",
            error="پیامک ارسال شد، اما فعال‌سازی حساب کامل نشد. لطفاً با پشتیبانی تماس بگیرید.",
            state=state
        )

    logger.info(
        "Guest account %s provisioned in RADIUS, Jarchi HTTP=%s",
        account_id,
        result["http_status"]
    )

    return render(
        request,
        "register.html",
        success="اطلاعات ورود برای شما پیامک شد.",
        show_login=True,
        state=state
    )


@app.get("/login")
def login_page(request: Request):

    state = request.query_params.get("state")

    if state:
        with psycopg.connect(
            DATABASE_URL,
            row_factory=dict_row
        ) as conn:
            portal_session = get_portal_session(conn, state)

        if (
            not portal_session
            or portal_session["status"] != "credentials_sent"
        ):
            return render(
                request,
                "login.html",
                error="نشست ورود معتبر نیست یا منقضی شده است."
            )

    return render(
        request,
        "login.html",
        state=state
    )


@app.post("/login")
def login_user(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    state: str | None = Form(default=None)
):
    from urllib.parse import urlsplit

    state = state.strip() if state else None
    username = username.strip()

    if not state:
        return render(
            request,
            "login.html",
            error="نشست معتبر Captive Portal پیدا نشد."
        )

    with psycopg.connect(
        DATABASE_URL,
        row_factory=dict_row
    ) as conn:
        account = conn.execute("""
            SELECT id, password_hash, status
            FROM public.guest_accounts
            WHERE username = %s
        """, (username,)).fetchone()

        portal_session = get_portal_session(conn, state)

    if (
        not account
        or account["status"] != "sms_sent"
        or not verify_password(password, account["password_hash"])
    ):
        return render(
            request,
            "login.html",
            error="نام کاربری یا رمز عبور اشتباه است.",
            state=state
        )

    if (
        not portal_session
        or portal_session["status"] != "credentials_sent"
        or portal_session["account_id"] != account["id"]
        or not portal_session["post_url"]
        or not portal_session["magic"]
    ):
        return render(
            request,
            "login.html",
            error="نشست FortiGate معتبر نیست یا منقضی شده است.",
            state=state
        )

    parsed_post = urlsplit(portal_session["post_url"])

    if (
        parsed_post.scheme != "http"
        or parsed_post.port != 1000
        or parsed_post.path != "/fgtauth"
        or parsed_post.username
        or parsed_post.password
        or parsed_post.query
        or parsed_post.fragment
    ):
        logger.error("Rejected unexpected FortiGate authentication URL")
        return render(
            request,
            "login.html",
            error="آدرس احراز هویت FortiGate معتبر نیست.",
            state=state
        )

    return render(
        request,
        "fortigate_auth.html",
        post_url=portal_session["post_url"],
        magic=portal_session["magic"],
        username=username,
        password=password
    )


@app.get("/healthz")
def health():
    return {"status": "ok"}


@app.get("/health/db")
def database_health():
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute("SELECT 1")

    return {
        "status": "ok",
        "database": "connected"
    }
# ============================================================
# FortiGate External Captive Portal
# ============================================================

@app.get("/fortigate/portal")
def fortigate_portal(request: Request):

    import re
    from urllib.parse import urlsplit

    params = request.query_params

    # Parameters received from FortiGate
    post_url = params.get("post", "").strip()
    magic = params.get("magic", "").strip()

    user_mac = params.get("usermac", "").strip().lower()
    ap_mac = params.get("apmac", "").strip().lower()

    ap_ip = params.get("apip", "").strip()
    ssid = params.get("ssid", "").strip()

    # Required session information
    if not post_url or not magic:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=400,
            detail="Missing FortiGate session parameters"
        )

    # Validate authentication endpoint format
    parsed_post = urlsplit(post_url)

    if (
        parsed_post.scheme not in ("http", "https")
        or not parsed_post.hostname
        or parsed_post.path.rstrip("/") != "/fgtauth"
        or parsed_post.username
        or parsed_post.password
        or parsed_post.fragment
    ):
        from fastapi import HTTPException
        raise HTTPException(
            status_code=400,
            detail="Invalid FortiGate authentication endpoint"
        )

    if len(magic) > 512 or len(post_url) > 2048:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=400,
            detail="Invalid session parameter length"
        )

    # Validate MAC addresses
    mac_pattern = r"^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$"

    for mac in (user_mac, ap_mac):
        if mac and not re.fullmatch(mac_pattern, mac):
            from fastapi import HTTPException
            raise HTTPException(
                status_code=400,
                detail="Invalid MAC address"
            )

    # Generate a random session token
    state_token = secrets.token_urlsafe(32)

    state_hash = hashlib.sha256(
        state_token.encode()
    ).hexdigest()

    # Store session in PostgreSQL
    with psycopg.connect(DATABASE_URL) as conn:

        conn.execute("""
            INSERT INTO public.portal_sessions (
                state_token_hash,
                magic,
                post_url,
                user_mac,
                ap_mac,
                ap_ip,
                ssid
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (
            state_hash,
            magic,
            post_url,
            user_mac or None,
            ap_mac or None,
            ap_ip or None,
            ssid or None
        ))

    logger.info(
        "FortiGate portal session created: MAC=%s SSID=%s",
        user_mac or "unknown",
        ssid or "unknown"
    )

    return render(
        request,
        "register.html",
        state=state_token,
        portal_session=True
    )
