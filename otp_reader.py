import email
import html
import imaplib
import os
import re
import time


def _extract_body(msg) -> str:
    """Extract plain text (or tag-stripped HTML) from an email message."""
    plain_parts = []
    html_parts = []
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            decoded = payload.decode("utf-8", errors="ignore")
            if ctype == "text/plain":
                plain_parts.append(decoded)
            elif ctype == "text/html":
                html_parts.append(decoded)
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            decoded = payload.decode("utf-8", errors="ignore")
            if msg.get_content_type() == "text/html":
                html_parts.append(decoded)
            else:
                plain_parts.append(decoded)

    if plain_parts:
        return "\n".join(plain_parts)
    if html_parts:
        raw_html = "\n".join(html_parts)
        return html.unescape(re.sub(r"<[^>]+>", " ", raw_html))
    return ""


def _parse_otp(text: str) -> str | None:
    """Extract an 8-character Greenhouse/ATS verification code from email text."""
    # Prefer codes appearing right after phrases like "security code:" or "verification code is"
    contextual = re.search(
        r"(?:security|verification|confirmation)\s+code(?:\s+is)?[:\s]+([A-Za-z0-9]{8})\b",
        text,
        re.IGNORECASE,
    )
    if contextual:
        return contextual.group(1)

    # Fallback: 8-char alphanumeric token containing at least one digit (avoids plain words)
    with_digit = re.search(r"\b(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{8}\b", text)
    if with_digit:
        return with_digit.group(0)
    return None


def get_otp(max_wait_seconds: int = 45):
    user = os.getenv("GMAIL_USER")
    password = os.getenv("GMAIL_APP_PASSWORD")
    if not user or not password:
        print("Gmail credentials not found.")
        return None

    print(f"  -> Polling Gmail ({user}) for OTP (up to {max_wait_seconds}s)...")
    time.sleep(5)
    deadline = time.time() + max(0, max_wait_seconds - 5)

    while True:
        try:
            mail = imaplib.IMAP4_SSL("imap.gmail.com")
            mail.login(user, password)
            mail.select("inbox")

            result, data = mail.search(None, '(OR (FROM "greenhouse") (SUBJECT "security code"))')
            mail_ids = data[0].split() if result == "OK" and data[0] else []

            if not mail_ids:
                result, data = mail.search(None, "ALL")
                mail_ids = data[0].split()[-5:] if result == "OK" and data[0] else []

            for email_id in reversed(mail_ids[-5:]):
                res, msg_data = mail.fetch(email_id, "(RFC822)")
                if res != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                    continue
                msg = email.message_from_bytes(msg_data[0][1])
                subj = (msg.get("Subject") or "").lower()
                sender = (msg.get("From") or "").lower()
                if not any(k in subj or k in sender for k in ("greenhouse", "security code", "verification", "stripe")):
                    continue
                body = _extract_body(msg)
                code = _parse_otp(body)
                if code:
                    mail.logout()
                    return code

            mail.logout()
        except Exception as e:
            print(f"  -> Gmail poll error: {e}")

        if time.time() >= deadline:
            break
        time.sleep(5)

    return None
