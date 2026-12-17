from __future__ import annotations

import os
import random
import re
import time
from typing import Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

BASE_URL = "https://www.screener.in"
LOGIN_URL = "https://www.screener.in/login/"
DEFAULT_TIMEOUT_SECONDS = 30

RETRYABLE_STATUS_CODES = {403, 405, 429, 500, 502, 503, 504}

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Connection": "keep-alive",
}

# Phrases screener.in shows in place of results when a screen needs a login
# (e.g. an unlisted/private screen viewed anonymously).
PAYWALL_MARKERS = (
    "get a free account",
    "login to view",
    "register for free",
    "login using google",
)


def clean_text(value: Optional[str]) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", value).strip()


def is_blocked_page(soup: BeautifulSoup) -> bool:
    """True if the page is showing a login/paywall prompt instead of actual
    screen results."""
    text = clean_text(soup.get_text(" ")).lower()
    return any(marker in text for marker in PAYWALL_MARKERS)


def build_session() -> requests.Session:
    """Public screens work anonymously, but private/unlisted screens need a
    logged-in session. If SCREENER_EMAIL / SCREENER_PASSWORD are set in a
    .env file, this logs in; otherwise it proceeds anonymously (fine for
    public screens, will hit is_blocked_page() for private ones)."""

    load_dotenv()
    session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)
    get_with_retry(session, BASE_URL, timeout=DEFAULT_TIMEOUT_SECONDS)

    email = os.getenv("SCREENER_EMAIL") or ""
    password = os.getenv("SCREENER_PASSWORD") or ""
    if email and password:
        logged_in = _attempt_login(session, email, password)
        print("[login] succeeded" if logged_in else "[login] attempted but could not confirm success")
    else:
        print("[login] no SCREENER_EMAIL/SCREENER_PASSWORD in .env — proceeding anonymously")

    return session


def _attempt_login(session: requests.Session, email: str, password: str) -> bool:
    login_page = get_with_retry(session, LOGIN_URL, timeout=DEFAULT_TIMEOUT_SECONDS)
    soup = BeautifulSoup(login_page.text, "lxml")

    form = soup.find("form")
    if form is None:
        return False

    csrf_input = form.select_one('input[name="csrfmiddlewaretoken"]')
    csrf_value = clean_text(csrf_input.get("value")) if csrf_input and csrf_input.has_attr("value") else ""

    email_input = (
        form.select_one('input[type="email"]')
        or form.select_one('input[name="username"]')
        or form.select_one('input[name="email"]')
    )
    password_input = form.select_one('input[type="password"]')

    if email_input is None or password_input is None or not email_input.has_attr("name"):
        return False

    email_field = email_input["name"]
    password_field = password_input["name"]

    action = form.get("action") or LOGIN_URL
    post_url = urljoin(LOGIN_URL, action)

    payload = {
        "csrfmiddlewaretoken": csrf_value,
        email_field: email,
        password_field: password,
    }

    response = session.post(
        post_url,
        data=payload,
        headers={"Referer": LOGIN_URL},
        timeout=DEFAULT_TIMEOUT_SECONDS,
        allow_redirects=True,
    )
    response.raise_for_status()

    result_soup = BeautifulSoup(response.text, "lxml")
    # If we're still being shown a login form, the attempt failed.
    return result_soup.select_one('input[type="password"]') is None


def get_with_retry(
    session: requests.Session,
    url: str,
    max_retries: int = 5,
    backoff_base_seconds: float = 5.0,
    **kwargs,
) -> requests.Response:
    """GET with exponential backoff on rate-limit-ish status codes and on
    connection-level failures (DNS drops, timeouts, resets)."""

    timeout = kwargs.pop("timeout", DEFAULT_TIMEOUT_SECONDS)
    last_response: Optional[requests.Response] = None
    last_error: Optional[Exception] = None

    for attempt in range(max_retries + 1):
        try:
            response = session.get(url, timeout=timeout, **kwargs)
        except requests.exceptions.RequestException as error:
            last_error = error
            last_response = None
            if attempt == max_retries:
                break
            sleep_seconds = backoff_base_seconds * (2**attempt) + random.uniform(0, 2)
            print(
                f"    ~ connection error for {url} ({error.__class__.__name__}), "
                f"backing off {sleep_seconds:.1f}s (attempt {attempt + 1}/{max_retries})"
            )
            time.sleep(sleep_seconds)
            continue

        last_response = response
        last_error = None
        if response.status_code not in RETRYABLE_STATUS_CODES:
            response.raise_for_status()
            return response

        if attempt == max_retries:
            break

        sleep_seconds = backoff_base_seconds * (2**attempt) + random.uniform(0, 2)
        print(
            f"    ~ got {response.status_code} for {url}, "
            f"backing off {sleep_seconds:.1f}s (attempt {attempt + 1}/{max_retries})"
        )
        time.sleep(sleep_seconds)

    if last_response is not None:
        last_response.raise_for_status()
        return last_response
    assert last_error is not None
    raise last_error
