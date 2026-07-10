"""Email notification layer — sends HTML incident alerts on ETL failure only.

Success and empty executions are recorded in frogmi.etl_executions only.
This module fires exclusively when an exception interrupts the pipeline.

Required env vars (from .env):
    SMTP_HOST       Hostname or IP of the SMTP relay.
    SMTP_PORT       Port number (default 587, STARTTLS).
    SMTP_USER       Authentication username.
    SMTP_PASSWORD   Authentication password.
    EMAIL_FROM      Sender display address  (e.g. "ETL Frogmi <etl@lazarza.mx>").
    EMAIL_TO        Comma-separated recipient list.
"""

import html
import logging
import os
import smtplib
import traceback
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from dotenv import load_dotenv

from exceptions import (
    DatabaseConnectionError,
    ETLError,
    NotificationError,
)

load_dotenv()

logger = logging.getLogger(__name__)

# (label, header_bg_color)
_P1 = ("🔴 P1 · PRODUCTION DOWN", "#7C3AED")
_P2 = ("🛑 P2 · PIPELINE FAILED", "#DC2626")
_P3 = ("⚠️ P3 · PARTIAL FAILURE", "#F59E0B")

_STAGE_ACTIONS: dict[str, list[str]] = {
    "Extract": [
        "Verify API_TOKEN is valid and has not expired in Frogmi",
        "Check Frogmi API availability",
        "Review raw_data/<endpoint>/<date>/ for the saved API response",
        "Re-run the ETL for the affected endpoint once the API is reachable",
    ],
    "Transform": [
        "Open raw_data/<endpoint>/<date>/<execution_id>.json and inspect the response shape",
        "Confirm the Frogmi API response schema has not changed (new or removed fields)",
        "Review app/transform/transformer.py for the affected endpoint function",
        "Fix the transformer and re-run the ETL",
    ],
    "Load": [
        "Verify the PostgreSQL user has INSERT privilege on the frogmi schema",
        "Confirm the target table DDL matches DataFrame column names and types",
        "Check available disk space on the RDS instance",
        "Re-run the ETL for the affected endpoint after resolving the database issue",
    ],
    "Database": [
        "Verify DB_HOST, DB_PORT, DB_NAME, DB_USER and DB_PASSWORD in .env",
        "Confirm the RDS instance is running in AWS (us-east-2)",
        "Check that the VPC security group allows inbound TCP on DB_PORT",
        "Contact the DBA if credentials or instance configuration changed recently",
        "Re-run the ETL once connectivity is restored",
    ],
    "Notification": [
        "Check SMTP_HOST, SMTP_PORT, SMTP_USER and SMTP_PASSWORD in .env",
        "Verify the email relay allows outbound connections from this host",
        "Review the notify log for the SMTP error detail",
    ],
}

_DEFAULT_ACTIONS = [
    "Review the orchestrator logs for the full stack trace",
    "Verify all environment variables are set correctly in .env",
    "Re-run the ETL manually and observe the output",
    "Contact the data engineering team if the issue persists",
]


# ── Internal helpers ───────────────────────────────────────────────────────────


def _get_severity(exc: Exception) -> tuple[str, str]:
    """Map an exception to a severity label and header color for the email.

    Args:
        exc: Exception that interrupted the ETL pipeline.

    Returns:
        Tuple of ``(severity_label, header_bg_color)`` — one of ``_P1``,
        ``_P2``, or ``_P3``. Unknown exceptions default to ``_P2``.
    """
    if isinstance(exc, DatabaseConnectionError):
        return _P1
    if isinstance(exc, NotificationError):
        return _P3
    if isinstance(exc, ETLError):
        return _P2
    # Unknown exceptions default to P2 (pipeline failed)
    return _P2


def _get_stage(exc: Exception) -> str:
    """Determine which pipeline stage raised the exception.

    Args:
        exc: Exception that interrupted the ETL pipeline.

    Returns:
        One of ``"Extract"``, ``"Transform"``, ``"Load"``, ``"Database"``,
        ``"Notification"``, or ``"Unknown"`` — used to pick the recommended
        actions list in ``_STAGE_ACTIONS``.
    """
    if isinstance(exc, ETLError) and exc.stage:
        return exc.stage
    try:
        from extract.exceptions import FrogmiAPIError
        if isinstance(exc, FrogmiAPIError):
            return "Extract"
    except ImportError:
        pass
    try:
        from data_access.error.exceptions import QueryExecutionError
        if isinstance(exc, QueryExecutionError):
            return "Database"
    except ImportError:
        pass
    return "Unknown"


def _get_module(exc: Exception) -> str:
    """Locate the source file and line where the exception was raised.

    Args:
        exc: Exception that interrupted the ETL pipeline.

    Returns:
        ``"app/path/to/file.py:123"`` for the last frame of the traceback,
        or ``"unknown"`` if the exception carries no traceback.
    """
    tb = getattr(exc, "__traceback__", None)
    if tb is None:
        return "unknown"
    frames = traceback.extract_tb(tb)
    if not frames:
        return "unknown"
    frame = frames[-1]
    filename = frame.filename.replace("\\", "/")
    if "app/" in filename:
        filename = "app/" + filename.split("app/")[-1]
    return f"{filename}:{frame.lineno}"


def _format_duration(start: datetime, end: datetime) -> str:
    """Format the elapsed time between two timestamps for display.

    Args:
        start: UTC datetime when the endpoint pipeline started.
        end:   UTC datetime when the failure was detected.

    Returns:
        ``"Xm Ys"`` if at least one minute elapsed, otherwise ``"Ys"``.
        Never negative — clamps to 0 seconds.
    """
    total = max(int((end - start).total_seconds()), 0)
    minutes, seconds = divmod(total, 60)
    return f"{minutes}m {seconds}s" if minutes else f"{seconds}s"


# ── Email body builders ────────────────────────────────────────────────────────


def _build_html(
    severity_label: str,
    header_color: str,
    endpoint: str,
    execution_id: str,
    start_time: datetime,
    end_time: datetime,
    duration: str,
    stage: str,
    error_summary: str,
    actions: list[str],
    exc_type: str,
    exc_message: str,
    exc_module: str,
    stack_trace: str,
) -> str:
    """Render the HTML body of the failure-alert email.

    Args:
        severity_label: Human-readable severity, e.g. ``"🛑 P2 · PIPELINE FAILED"``.
        header_color:   Hex color for the email header background.
        endpoint:       Frogmi endpoint being processed when the failure occurred.
        execution_id:   UUID string identifying the overall ETL run.
        start_time:     UTC datetime when the endpoint pipeline started.
        end_time:       UTC datetime when the failure was detected.
        duration:       Preformatted elapsed time, e.g. ``"2m 14s"``.
        stage:          Pipeline stage where the failure occurred (see ``_get_stage``).
        error_summary:  First line of the exception message.
        actions:        Ordered list of recommended remediation steps.
        exc_type:       Exception class name.
        exc_message:    Full exception message.
        exc_module:     ``"file.py:line"`` where the exception originated.
        stack_trace:    Full traceback text (truncated to the last 3000 chars).

    Returns:
        Complete HTML document string ready to attach as the email's HTML part.
    """
    timestamp = end_time.strftime("%Y-%m-%d %H:%M:%S")
    start_fmt = start_time.strftime("%Y-%m-%d %H:%M:%S UTC")
    end_fmt = end_time.strftime("%Y-%m-%d %H:%M:%S UTC")
    action_items_html = "\n    ".join(
        f'<li style="font-size:13px;color:#1E293B;padding:3px 0;line-height:1.6;">'
        f"{html.escape(a)}</li>"
        for a in actions
    )
    # Truncate stack trace to last 3 000 chars for email body size
    trace = stack_trace[-3000:] if len(stack_trace) > 3000 else stack_trace

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>ETL Frogmi &mdash; Failure Alert</title>
</head>
<body style="margin:0;padding:0;background-color:#F8FAFC;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background-color:#F8FAFC;">
<tr><td align="center" style="padding:32px 16px;">
<table role="presentation" width="100%" style="max-width:660px;" cellpadding="0" cellspacing="0">

<!-- ═══ HEADER ═══ -->
<tr><td style="background-color:{header_color};border-radius:8px 8px 0 0;padding:28px 32px;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
  <tr><td style="padding-bottom:14px;">
    <span style="display:inline-block;background-color:rgba(255,255,255,0.22);color:#FFFFFF;font-size:11px;font-weight:700;letter-spacing:1.5px;text-transform:uppercase;padding:4px 14px;border-radius:4px;">{html.escape(severity_label)}</span>
  </td></tr>
  <tr><td style="color:#FFFFFF;font-size:24px;font-weight:700;line-height:1.2;padding-bottom:12px;">ETL Pipeline Failed</td></tr>
  <tr><td>
    <table role="presentation" cellpadding="0" cellspacing="0">
    <tr>
      <td style="color:rgba(255,255,255,0.8);font-size:13px;padding-right:24px;"><strong style="color:#FFFFFF;">ETL:</strong> Frogmi PDV</td>
      <td style="color:rgba(255,255,255,0.8);font-size:13px;padding-right:24px;"><strong style="color:#FFFFFF;">Env:</strong> Production</td>
      <td style="color:rgba(255,255,255,0.8);font-size:13px;"><strong style="color:#FFFFFF;">Time:</strong> {html.escape(timestamp)} UTC</td>
    </tr>
    </table>
  </td></tr>
  </table>
</td></tr>

<!-- ═══ INCIDENT SUMMARY ═══ -->
<tr><td style="background-color:#FFFFFF;border-left:1px solid #E2E8F0;border-right:1px solid #E2E8F0;padding:0;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
  <tr><td style="padding:16px 24px 12px;border-bottom:1px solid #F1F5F9;">
    <span style="font-size:11px;font-weight:700;color:#64748B;text-transform:uppercase;letter-spacing:1px;">Incident Summary</span>
  </td></tr>
  <tr><td style="padding:16px 24px;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
    <tr>
      <td style="padding:5px 0;font-size:13px;color:#64748B;width:150px;">Status</td>
      <td style="padding:5px 0;">
        <span style="background-color:#FEE2E2;color:#DC2626;font-size:11px;font-weight:700;padding:2px 10px;border-radius:10px;text-transform:uppercase;">Failed</span>
      </td>
    </tr>
    <tr>
      <td style="padding:5px 0;font-size:13px;color:#64748B;">Endpoint</td>
      <td style="padding:5px 0;font-size:13px;color:#1E293B;font-weight:600;">{html.escape(endpoint) or "—"}</td>
    </tr>
    <tr>
      <td style="padding:5px 0;font-size:13px;color:#64748B;">Execution ID</td>
      <td style="padding:5px 0;font-size:12px;color:#1E293B;font-family:'Courier New',monospace;">{html.escape(execution_id)}</td>
    </tr>
    <tr>
      <td style="padding:5px 0;font-size:13px;color:#64748B;">Start Time</td>
      <td style="padding:5px 0;font-size:13px;color:#1E293B;">{html.escape(start_fmt)}</td>
    </tr>
    <tr>
      <td style="padding:5px 0;font-size:13px;color:#64748B;">End Time</td>
      <td style="padding:5px 0;font-size:13px;color:#1E293B;">{html.escape(end_fmt)}</td>
    </tr>
    <tr>
      <td style="padding:5px 0;font-size:13px;color:#64748B;">Duration</td>
      <td style="padding:5px 0;font-size:13px;color:#1E293B;font-weight:600;">{html.escape(duration)}</td>
    </tr>
    </table>
  </td></tr>
  </table>
</td></tr>

<!-- ═══ FAILURE ANALYSIS ═══ -->
<tr><td style="background-color:#FFFFFF;border-left:4px solid #DC2626;border-right:1px solid #E2E8F0;border-top:8px solid #F8FAFC;padding:0;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
  <tr><td style="padding:16px 24px 12px;border-bottom:1px solid #F1F5F9;">
    <span style="font-size:11px;font-weight:700;color:#DC2626;text-transform:uppercase;letter-spacing:1px;">Failure Analysis</span>
  </td></tr>
  <tr><td style="padding:16px 24px;">
    <div style="margin-bottom:14px;">
      <div style="font-size:11px;font-weight:600;color:#94A3B8;text-transform:uppercase;letter-spacing:0.5px;margin-bottom:4px;">Failure Point</div>
      <div style="font-size:16px;font-weight:700;color:#1E293B;">{html.escape(stage)} Layer</div>
    </div>
    <div>
      <div style="font-size:11px;font-weight:600;color:#94A3B8;text-transform:uppercase;letter-spacing:0.5px;margin-bottom:4px;">Error Summary</div>
      <div style="font-size:14px;color:#1E293B;line-height:1.6;">{html.escape(error_summary)}</div>
    </div>
  </td></tr>
  </table>
</td></tr>

<!-- ═══ RECOMMENDED ACTIONS ═══ -->
<tr><td style="background-color:#EFF6FF;border-left:1px solid #BFDBFE;border-right:1px solid #BFDBFE;border-top:8px solid #F8FAFC;padding:0;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
  <tr><td style="padding:16px 24px 12px;border-bottom:1px solid #BFDBFE;">
    <span style="font-size:11px;font-weight:700;color:#1D4ED8;text-transform:uppercase;letter-spacing:1px;">Recommended Actions</span>
  </td></tr>
  <tr><td style="padding:16px 24px;">
    <ol style="margin:0;padding-left:20px;">
    {action_items_html}
    </ol>
  </td></tr>
  </table>
</td></tr>

<!-- ═══ TECHNICAL DETAILS ═══ -->
<tr><td style="background-color:#1E293B;border-left:1px solid #334155;border-right:1px solid #334155;border-top:8px solid #F8FAFC;padding:0;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
  <tr><td style="padding:16px 24px 12px;border-bottom:1px solid #334155;">
    <span style="font-size:11px;font-weight:700;color:#94A3B8;text-transform:uppercase;letter-spacing:1px;">Technical Details</span>
  </td></tr>
  <tr><td style="padding:16px 24px 8px;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
    <tr>
      <td style="padding:4px 0;font-size:12px;color:#64748B;font-family:'Courier New',monospace;width:110px;">Exception</td>
      <td style="padding:4px 0;font-size:12px;color:#F87171;font-family:'Courier New',monospace;">{html.escape(exc_type)}</td>
    </tr>
    <tr>
      <td style="padding:4px 0;font-size:12px;color:#64748B;font-family:'Courier New',monospace;">Message</td>
      <td style="padding:4px 0;font-size:12px;color:#E2E8F0;font-family:'Courier New',monospace;">{html.escape(exc_message)}</td>
    </tr>
    <tr>
      <td style="padding:4px 0;font-size:12px;color:#64748B;font-family:'Courier New',monospace;">Module</td>
      <td style="padding:4px 0;font-size:12px;color:#7DD3FC;font-family:'Courier New',monospace;">{html.escape(exc_module)}</td>
    </tr>
    </table>
  </td></tr>
  <tr><td style="padding:0 16px 16px;">
    <div style="background-color:#0F172A;border-radius:6px;padding:16px;">
      <pre style="margin:0;font-size:11px;color:#86EFAC;font-family:'Courier New',monospace;white-space:pre-wrap;word-break:break-all;line-height:1.5;">{html.escape(trace)}</pre>
    </div>
  </td></tr>
  </table>
</td></tr>

<!-- ═══ FOOTER ═══ -->
<tr><td style="background-color:#FFFFFF;border:1px solid #E2E8F0;border-top:none;border-radius:0 0 8px 8px;padding:20px 24px;text-align:center;">
  <p style="margin:0;font-size:12px;color:#94A3B8;">ETL Frogmi PDV &middot; Lazarza &middot; Alerta generada autom&aacute;ticamente &middot; No responder</p>
  <p style="margin:8px 0 0;font-size:11px;color:#CBD5E1;font-family:'Courier New',monospace;">execution_id: {html.escape(execution_id)}</p>
</td></tr>

</table>
</td></tr>
</table>
</body>
</html>"""


def _build_text(
    severity_label: str,
    endpoint: str,
    execution_id: str,
    start_time: datetime,
    end_time: datetime,
    duration: str,
    stage: str,
    error_summary: str,
    actions: list[str],
    exc_type: str,
    exc_message: str,
    exc_module: str,
    stack_trace: str,
) -> str:
    """Render the plain-text body of the failure-alert email.

    Same fields as ``_build_html``, formatted as plain text for clients that
    reject HTML mail.

    Args:
        severity_label: Human-readable severity, e.g. ``"🛑 P2 · PIPELINE FAILED"``.
        endpoint:       Frogmi endpoint being processed when the failure occurred.
        execution_id:   UUID string identifying the overall ETL run.
        start_time:     UTC datetime when the endpoint pipeline started.
        end_time:       UTC datetime when the failure was detected.
        duration:       Preformatted elapsed time, e.g. ``"2m 14s"``.
        stage:          Pipeline stage where the failure occurred (see ``_get_stage``).
        error_summary:  First line of the exception message.
        actions:        Ordered list of recommended remediation steps.
        exc_type:       Exception class name.
        exc_message:    Full exception message.
        exc_module:     ``"file.py:line"`` where the exception originated.
        stack_trace:    Full traceback text (truncated to the last 3000 chars).

    Returns:
        Complete plain-text body string ready to attach as the email's text part.
    """
    start_fmt = start_time.strftime("%Y-%m-%d %H:%M:%S UTC")
    end_fmt = end_time.strftime("%Y-%m-%d %H:%M:%S UTC")
    action_lines = "\n".join(f"  {i + 1}. {a}" for i, a in enumerate(actions))
    trace = stack_trace[-3000:] if len(stack_trace) > 3000 else stack_trace
    return (
        f"=== ETL FROGMI FAILURE ALERT ===\n"
        f"Severity:     {severity_label}\n\n"
        f"INCIDENT SUMMARY\n"
        f"  Status:       FAILED\n"
        f"  Endpoint:     {endpoint or '—'}\n"
        f"  Execution ID: {execution_id}\n"
        f"  Start Time:   {start_fmt}\n"
        f"  End Time:     {end_fmt}\n"
        f"  Duration:     {duration}\n\n"
        f"FAILURE ANALYSIS\n"
        f"  Stage:   {stage} Layer\n"
        f"  Summary: {error_summary}\n\n"
        f"RECOMMENDED ACTIONS\n"
        f"{action_lines}\n\n"
        f"TECHNICAL DETAILS\n"
        f"  Exception: {exc_type}\n"
        f"  Message:   {exc_message}\n"
        f"  Module:    {exc_module}\n\n"
        f"STACK TRACE:\n{trace}\n\n"
        f"---\n"
        f"ETL Frogmi PDV · Lazarza · Alerta generada automáticamente · No responder\n"
    )


# ── Public API ─────────────────────────────────────────────────────────────────


def send_failure_email(
    exc: Exception,
    execution_id: str,
    endpoint: str,
    start_time: datetime,
    end_time: datetime,
) -> None:
    """Send an HTML incident-alert email for a pipeline failure.

    Only fires on exception. Success and empty cases are tracked in the DB only.
    Reads SMTP credentials from environment variables at call time so that
    rotating secrets do not require a container restart.

    Args:
        exc:          Exception that interrupted the ETL pipeline.
        execution_id: UUID string identifying the overall ETL run.
        endpoint:     Frogmi endpoint being processed when the failure occurred.
        start_time:   UTC datetime when the endpoint pipeline started.
        end_time:     UTC datetime when the failure was detected.

    Raises:
        NotificationError: If env vars are missing or SMTP delivery fails.
    """
    smtp_host = os.getenv("SMTP_HOST", "")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER", "")
    smtp_password = os.getenv("SMTP_PASSWORD", "")
    email_from = os.getenv("EMAIL_FROM", "")
    email_to_raw = os.getenv("EMAIL_TO", "")

    missing = [
        k
        for k, v in {
            "SMTP_HOST": smtp_host,
            "SMTP_USER": smtp_user,
            "SMTP_PASSWORD": smtp_password,
            "EMAIL_FROM": email_from,
            "EMAIL_TO": email_to_raw,
        }.items()
        if not v
    ]
    if missing:
        raise NotificationError(f"Missing email env vars: {', '.join(missing)}")

    to_addrs = [a.strip() for a in email_to_raw.split(",") if a.strip()]

    severity_label, header_color = _get_severity(exc)
    stage = _get_stage(exc)
    actions = _STAGE_ACTIONS.get(stage, _DEFAULT_ACTIONS)
    duration = _format_duration(start_time, end_time)
    exc_type = type(exc).__name__
    exc_message = str(exc)
    exc_module = _get_module(exc)
    stack_trace = traceback.format_exc()
    error_summary = exc_message.splitlines()[0] if exc_message else exc_type

    subject = (
        f"{severity_label.split('·')[0].strip()} "
        f"ETL Frogmi PDV — {endpoint} | "
        f"{end_time.strftime('%Y-%m-%d %H:%M')} UTC"
    )

    html_body = _build_html(
        severity_label, header_color, endpoint, execution_id,
        start_time, end_time, duration, stage, error_summary,
        actions, exc_type, exc_message, exc_module, stack_trace,
    )
    text_body = _build_text(
        severity_label, endpoint, execution_id, start_time, end_time,
        duration, stage, error_summary, actions, exc_type, exc_message,
        exc_module, stack_trace,
    )

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = email_from
    msg["To"] = ", ".join(to_addrs)
    msg.attach(MIMEText(text_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(smtp_user, smtp_password)
            server.sendmail(email_from, to_addrs, msg.as_string())
    except Exception as smtp_exc:
        raise NotificationError(
            f"SMTP delivery failed to {', '.join(to_addrs)}: {smtp_exc}",
            cause=smtp_exc,
        ) from smtp_exc

    logger.info(
        "email_notifier | sent | endpoint=%s | to=%s | severity=%s",
        endpoint,
        ", ".join(to_addrs),
        severity_label,
    )
