from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import os
import random
import re
import smtplib
import socket
import subprocess
import time
import uuid

import requests

DELIVERY_STATUSES = (
    "QUEUED",
    "SENT_TO_GMAIL",
    "DELIVERY_PENDING",
    "TEMPORARY_DELIVERY_FAILURE",
    "DELIVERED",
    "PERMANENT_BOUNCE",
    "INVALID_ADDRESS",
    "SMTP_CONNECTION_REFUSED",
    "SMTP_TIMEOUT",
    "RATE_LIMITED",
    "UNKNOWN",
)

TEMP_SMTP_ERROR_RE = re.compile(
    r"(?:temporary\s+problem|delivery\s+incomplete|try\s+again\s+later|4\.4\.\d|4\.2\.\d|4\.1\.\d|421|450|451|452|"
    r"connect\s+error\s*\(111\)|connection\s+refused|failed_precondition|greylist|throttl)",
    re.I,
)
RATE_LIMIT_RE = re.compile(
    r"(?:5\.4\.5|daily\s+user\s+sending\s+limit|rate\s+limit|too\s+many|429|421\s+4\.7\.0|quota\s+exceeded)",
    re.I,
)
PERM_BOUNCE_RE = re.compile(
    r"(?:550\s+5\.1\.1|550\s+5\.7\.1|550-5\.1\.1|553|5\.1\.0\s+address|user\s+unknown|"
    r"does\s+not\s+exist|address\s+not\s+found|recipient\s+address\s+rejected|unverified\s+address|"
    r"mailbox\s+unavailable|no\s+such\s+user|transport\.rules\.rejectmessage)",
    re.I,
)
_MX_MEM_CACHE: dict[str, tuple[bool, list[str], bool]] = {}


def generate_message_id(sender_email: str) -> str:
    dom = sender_email.split("@", 1)[1] if "@" in (sender_email or "") else "gmail.com"
    return f"<careeros.{uuid.uuid4().hex}@{dom}>"


def verify_domain_mx(con, domain: str, use_cache: bool = True) -> tuple[bool, list[str], bool]:
    """Verify domain DNS & MX records via DNS-over-HTTPS (no OS binary required) + OS fallback.

    Returns (has_mx, mx_hosts, dns_ok). Never mistakes an HTTP A-record for a mail exchanger.
    """
    dom = (domain or "").strip().lower().rstrip(".")
    if not dom or "." not in dom:
        return False, [], False

    if use_cache and con is not None:
        try:
            row = con.execute(
                """SELECT has_mx, mx_hosts, dns_ok FROM email_domains
                   WHERE domain=? AND checked_at >= datetime('now', '-24 hours')""",
                (dom,),
            ).fetchone()
            if row is not None:
                hosts = [h for h in (row["mx_hosts"] or "").split(",") if h]
                return bool(row["has_mx"]), hosts, bool(row["dns_ok"])
        except Exception:
            pass

    if use_cache and dom in _MX_MEM_CACHE:
        return _MX_MEM_CACHE[dom]

    has_mx = False
    mx_hosts: list[str] = []
    dns_ok = False

    # 1. Pure Python DNS-over-HTTPS (Google DNS, then Cloudflare) — reliable inside containers & CI
    for doh_url, headers in (
        ("https://dns.google/resolve", {}),
        ("https://cloudflare-dns.com/dns-query", {"Accept": "application/dns-json"}),
    ):
        try:
            r = requests.get(doh_url, params={"name": dom, "type": "MX"}, headers=headers, timeout=6)
            if r.status_code == 200:
                payload = r.json()
                rcode = int(payload.get("Status", -1))
                if rcode == 0:
                    dns_ok = True
                    for ans in payload.get("Answer") or []:
                        if int(ans.get("type", 0)) == 15:
                            parts = str(ans.get("data") or "").split()
                            host = (parts[-1] if parts else "").rstrip(".").lower()
                            if host and host != ".":
                                mx_hosts.append(host)
                    has_mx = len(mx_hosts) > 0
                    break
                elif rcode == 3:
                    # NXDOMAIN — domain does not exist
                    dns_ok = False
                    has_mx = False
                    break
        except Exception:
            continue

    # 2. Fallback to OS nslookup / dig if DoH unavailable
    if not dns_ok and not mx_hosts:
        for cmd in (["nslookup", "-type=mx", dom], ["dig", "+short", "MX", dom]):
            try:
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
                out = f"{res.stdout}\n{res.stderr}"
                for ln in out.splitlines():
                    m = re.search(r"(?:mail exchanger\s*=\s*|^\d+\s+)([a-z0-9.-]+\.[a-z]{2,})\.?", ln.strip(), re.I)
                    if m:
                        mx_hosts.append(m.group(1).lower())
                if mx_hosts:
                    dns_ok = True
                    has_mx = True
                    break
                if res.returncode == 0 and "nxdomain" not in out.lower():
                    dns_ok = True
            except FileNotFoundError:
                continue
            except Exception:
                continue

    _MX_MEM_CACHE[dom] = (has_mx, mx_hosts, dns_ok)
    if con is not None:
        try:
            con.execute(
                """INSERT INTO email_domains (domain, has_mx, mx_hosts, dns_ok, checked_at)
                   VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(domain) DO UPDATE SET
                       has_mx = excluded.has_mx,
                       mx_hosts = excluded.mx_hosts,
                       dns_ok = excluded.dns_ok,
                       checked_at = CURRENT_TIMESTAMP""",
                (dom, 1 if has_mx else 0, ",".join(mx_hosts[:6]), 1 if dns_ok else 0),
            )
        except Exception:
            pass
    return has_mx, mx_hosts, dns_ok


def classify_error(err_text: str) -> str:
    """Classify an SMTP, gRPC, or DSN error string into canonical delivery_status."""
    txt = str(err_text or "")
    low = txt.lower()
    if RATE_LIMIT_RE.search(txt):
        return "RATE_LIMITED"
    if "authentication" in low or "535" in low or "534" in low or "badcredentials" in low:
        return "AUTH_ERROR"
    if "timed out" in low or "timeout" in low:
        return "SMTP_TIMEOUT"
    if "111" in low or "connection refused" in low or "failed_precondition" in low or "errno 111" in low:
        return "SMTP_CONNECTION_REFUSED"
    if PERM_BOUNCE_RE.search(txt):
        return "PERMANENT_BOUNCE"
    if "invalid" in low and "address" in low:
        return "INVALID_ADDRESS"
    if TEMP_SMTP_ERROR_RE.search(txt):
        return "TEMPORARY_DELIVERY_FAILURE"
    return "UNKNOWN"


def record_domain_outcome(con, domain: str, outcome: str, detail: str = "") -> None:
    """Update domain-level health counters cleanly without permanently blacklisting on single failures."""
    if con is None or not domain:
        return
    dom = domain.strip().lower()
    con.execute("INSERT OR IGNORE INTO email_domains (domain) VALUES (?)", (dom,))
    if outcome == "SENT_TO_GMAIL":
        con.execute("UPDATE email_domains SET accepted_count = accepted_count + 1, checked_at=CURRENT_TIMESTAMP WHERE domain=?", (dom,))
    elif outcome == "DELIVERED":
        con.execute("UPDATE email_domains SET confirmed_delivered_count = confirmed_delivered_count + 1, checked_at=CURRENT_TIMESTAMP WHERE domain=?", (dom,))
    elif outcome == "SMTP_CONNECTION_REFUSED":
        con.execute(
            """UPDATE email_domains
               SET smtp_refused_count = smtp_refused_count + 1,
                   cooldown_until = datetime('now', '+4 hours'),
                   last_error = ?,
                   checked_at = CURRENT_TIMESTAMP
               WHERE domain=?""",
            (detail[:250], dom),
        )
    elif outcome in ("TEMPORARY_DELIVERY_FAILURE", "DELIVERY_PENDING", "SMTP_TIMEOUT"):
        con.execute(
            """UPDATE email_domains
               SET temp_failure_count = temp_failure_count + 1,
                   cooldown_until = datetime('now', '+2 hours'),
                   last_error = ?,
                   checked_at = CURRENT_TIMESTAMP
               WHERE domain=?""",
            (detail[:250], dom),
        )
    elif outcome in ("PERMANENT_BOUNCE", "INVALID_ADDRESS"):
        con.execute(
            """UPDATE email_domains
               SET perm_bounce_count = perm_bounce_count + 1,
                   last_error = ?,
                   checked_at = CURRENT_TIMESTAMP
               WHERE domain=?""",
            (detail[:250], dom),
        )


def log_delivery_event(
    con,
    cold_email_id: int | None,
    email: str,
    domain: str,
    delivery_status: str,
    attempt: int = 1,
    smtp_port: int | None = None,
    error_code: str = "",
    detail: str = "",
    kind: str = "COLD_OUTREACH",
) -> None:
    if con is None or not email:
        return
    try:
        con.execute(
            """INSERT INTO email_delivery_logs
               (cold_email_id, email, domain, kind, delivery_status, attempt, smtp_port, error_code, detail)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (cold_email_id, email, domain, kind, delivery_status, int(attempt), smtp_port, error_code[:40], detail[:300]),
        )
    except Exception:
        pass


def update_sender_health(con, account: str, status: str, error_msg: str = "", rate_limit_hours: int = 0) -> None:
    if con is None or not account:
        return
    try:
        cutoff_24h = (datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
        sent_24h = con.execute(
            """SELECT COUNT(*) FROM cold_emails
               WHERE (sent_at >= ?)
                  OR (followup_sent_at IS NOT NULL AND followup_sent_at >= ?)""",
            (cutoff_24h, cutoff_24h),
        ).fetchone()[0]
    except Exception:
        sent_24h = 0

    if status == "HEALTHY":
        con.execute(
            """INSERT INTO sender_account_health (account, status, last_error, consecutive_failures, sent_24h, rate_limited_until, updated_at)
               VALUES (?, 'HEALTHY', NULL, 0, ?, NULL, CURRENT_TIMESTAMP)
               ON CONFLICT(account) DO UPDATE SET
                   status = 'HEALTHY',
                   last_error = NULL,
                   consecutive_failures = 0,
                   sent_24h = excluded.sent_24h,
                   rate_limited_until = NULL,
                   updated_at = CURRENT_TIMESTAMP""",
            (account, sent_24h),
        )
    else:
        rl_clause = f"datetime('now', '+{int(rate_limit_hours)} hours')" if rate_limit_hours > 0 else "NULL"
        con.execute(
            f"""INSERT INTO sender_account_health (account, status, last_error, consecutive_failures, sent_24h, rate_limited_until, updated_at)
                VALUES (?, ?, ?, 1, ?, {rl_clause}, CURRENT_TIMESTAMP)
                ON CONFLICT(account) DO UPDATE SET
                    status = excluded.status,
                    last_error = excluded.last_error,
                    consecutive_failures = sender_account_health.consecutive_failures + 1,
                    sent_24h = excluded.sent_24h,
                    rate_limited_until = excluded.rate_limited_until,
                    updated_at = CURRENT_TIMESTAMP""",
            (account, status, error_msg[:280], sent_24h),
        )


def compute_backoff_minutes(retry_count: int) -> int:
    """Exponential backoff with jitter: ~30m, ~2h, ~8h, ~24h."""
    bases = (30, 120, 480, 1440)
    base = bases[min(max(0, retry_count), len(bases) - 1)]
    jitter = random.randint(0, max(5, base // 4))
    return base + jitter


def schedule_retry(
    con,
    row_id: int,
    email: str,
    domain: str,
    delivery_status: str,
    err_msg: str,
    current_retries: int = 0,
    max_retries: int = 4,
    smtp_port: int | None = None,
) -> bool:
    """Schedule randomized exponential-backoff retry for transient errors; mark terminal FAILED past limit."""
    new_retries = int(current_retries or 0) + 1
    is_permanent = delivery_status in ("PERMANENT_BOUNCE", "INVALID_ADDRESS")
    if is_permanent or new_retries > max_retries:
        con.execute(
            """UPDATE cold_emails
               SET status='FAILED', delivery_status=?, retry_count=?, last_error_code=?, error_msg=?
               WHERE id=?""",
            (delivery_status, new_retries, delivery_status, err_msg[:250], row_id),
        )
        record_domain_outcome(con, domain, delivery_status, err_msg)
        log_delivery_event(con, row_id, email, domain, delivery_status, new_retries, smtp_port, delivery_status, err_msg)
        return False

    delay_mins = compute_backoff_minutes(new_retries - 1)
    con.execute(
        f"""UPDATE cold_emails
            SET status='QUEUED',
                delivery_status=?,
                retry_count=?,
                next_retry_at=datetime('now', '+{delay_mins} minutes'),
                last_error_code=?,
                error_msg=?
            WHERE id=?""",
        (delivery_status, new_retries, delivery_status, err_msg[:250], row_id),
    )
    record_domain_outcome(con, domain, delivery_status, err_msg)
    log_delivery_event(con, row_id, email, domain, delivery_status, new_retries, smtp_port, delivery_status, f"Retry scheduled in {delay_mins}m: {err_msg}")
    return True


def connect_gmail_smtp(gmail_user: str, gmail_pass: str, sleep_fn=time.sleep):
    """Connect & authenticate with Gmail SMTP with 465 SSL -> 587 STARTTLS fallback and exponential backoff."""
    last_err: Exception | None = None
    for attempt in range(3):
        for port in (465, 587):
            try:
                if port == 465:
                    srv = smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20)
                else:
                    srv = smtplib.SMTP("smtp.gmail.com", 587, timeout=20)
                    srv.ehlo()
                    srv.starttls()
                    srv.ehlo()
                srv.login(gmail_user, gmail_pass)
                return srv, port
            except smtplib.SMTPAuthenticationError as auth_err:
                raise auth_err
            except Exception as exc:
                last_err = exc
        if attempt < 2:
            sleep_fn((2 ** attempt) + random.uniform(0.2, 1.0))
    raise (last_err or ConnectionRefusedError("Unable to connect to smtp.gmail.com on ports 465/587"))


def send_via_gmail(
    con,
    msg: EmailMessage,
    gmail_user: str,
    gmail_pass: str,
    cold_email_id: int | None = None,
    recipient: str = "",
    kind: str = "COLD_OUTREACH",
    attempt: int = 1,
) -> tuple[bool, str, int | None, str]:
    """Send one EmailMessage safely using resilient Gmail SMTP transport & health logging."""
    to_addr = (recipient or msg.get("To") or "").strip().lower()
    dom = to_addr.split("@", 1)[1] if "@" in to_addr else ""
    if not msg.get("Message-ID"):
        msg["Message-ID"] = generate_message_id(gmail_user)

    srv = None
    used_port = None
    try:
        srv, used_port = connect_gmail_smtp(gmail_user, gmail_pass)
        srv.send_message(msg)
        update_sender_health(con, gmail_user, "HEALTHY")
        record_domain_outcome(con, dom, "SENT_TO_GMAIL")
        log_delivery_event(con, cold_email_id, to_addr, dom, "SENT_TO_GMAIL", attempt, used_port, "OK", f"Accepted by smtp.gmail.com:{used_port}", kind=kind)
        return True, "SENT_TO_GMAIL", used_port, ""
    except smtplib.SMTPAuthenticationError as auth_err:
        err_s = str(auth_err)
        update_sender_health(con, gmail_user, "AUTH_ERROR", err_s)
        log_delivery_event(con, cold_email_id, to_addr, dom, "UNKNOWN", attempt, used_port, "AUTH_ERROR", err_s, kind=kind)
        return False, "AUTH_ERROR", used_port, err_s
    except Exception as exc:
        err_s = str(exc)
        classified = classify_error(err_s)
        if classified == "RATE_LIMITED":
            update_sender_health(con, gmail_user, "RATE_LIMITED", err_s, rate_limit_hours=4)
        elif classified in ("SMTP_CONNECTION_REFUSED", "SMTP_TIMEOUT"):
            update_sender_health(con, gmail_user, "SMTP_UNREACHABLE", err_s)
        log_delivery_event(con, cold_email_id, to_addr, dom, classified, attempt, used_port, classified, err_s, kind=kind)
        return False, classified, used_port, err_s
    finally:
        if srv is not None:
            try:
                srv.quit()
            except Exception:
                pass
