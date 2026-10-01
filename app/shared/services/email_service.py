import logging
import smtplib
import asyncio
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.application import MIMEApplication
from app.core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

def _get_sender_email() -> str:
    if settings.ZOHO_SENDER_EMAIL:
        return settings.ZOHO_SENDER_EMAIL
    if settings.ZOHO_USERNAME and "@" in settings.ZOHO_USERNAME:
        return settings.ZOHO_USERNAME
    domain = settings.ZOHO_DOMAIN or "learny-labs.com"
    return f"auth@{domain}"

def _send_sync_email(
    to_email: str,
    subject: str,
    html_content: str,
    text_content: str | None = None,
    attachment_bytes: bytes | None = None,
    attachment_filename: str | None = None,
    attachment_content_type: str | None = None,
    reply_to: str | None = None,
    from_name: str | None = None,
    sender_email: str | None = None,
    headers: dict[str, str] | None = None,
) -> None:
    actual_sender = sender_email or _get_sender_email()
    display_from = f"{from_name} <{actual_sender}>" if from_name else f"Learny Labs <{actual_sender}>"
    
    if attachment_bytes and attachment_filename:
        msg = MIMEMultipart("mixed")
        msg["Subject"] = subject
        msg["From"] = display_from
        msg["To"] = to_email
        if reply_to:
            msg["Reply-To"] = reply_to
        if headers:
            for k, v in headers.items():
                msg[k] = v

        body_part = MIMEMultipart("alternative")
        if text_content:
            body_part.attach(MIMEText(text_content, "plain"))
        body_part.attach(MIMEText(html_content, "html"))
        msg.attach(body_part)

        part = MIMEApplication(attachment_bytes)
        part.add_header("Content-Disposition", "attachment", filename=attachment_filename)
        if attachment_content_type:
            part.add_header("Content-Type", attachment_content_type)
        msg.attach(part)
    else:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = display_from
        msg["To"] = to_email
        if reply_to:
            msg["Reply-To"] = reply_to
        if headers:
            for k, v in headers.items():
                msg[k] = v

        if text_content:
            msg.attach(MIMEText(text_content, "plain"))
        msg.attach(MIMEText(html_content, "html"))



    server_name = settings.ZOHO_SERVER_NAME or "smtp.zoho.com"
    port = int(settings.ZOHO_TLS_PORT or 587)
    password = settings.ZOHO_PASSWORD
    username = settings.ZOHO_USERNAME

    if not username or not password:
        raise ValueError("Zoho SMTP credentials (ZOHO_USERNAME, ZOHO_PASSWORD) are not configured.")

    if port == 465:
        with smtplib.SMTP_SSL(server_name, port, timeout=15) as server:
            server.login(username, password)
            server.sendmail(actual_sender, to_email, msg.as_string())
    else:
        with smtplib.SMTP(server_name, port, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(username, password)
            server.sendmail(actual_sender, to_email, msg.as_string())


async def send_verification_email(to_email: str, code: str) -> None:
    subject = f"{code} is your Learny Labs Verification Code"
    
    text_content = f"""Hello,

Your verification code for Learny Labs is: {code}

This code will remain valid for 10 minutes.
If you did not request this verification code, you can safely ignore this email.

Best regards,
The Learny Labs Team
"""

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Verification Code</title>
</head>
<body style="margin: 0; padding: 0; background-color: #f8fafc; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; color: #0f172a; -webkit-font-smoothing: antialiased;">
  <table width="100%" border="0" cellspacing="0" cellpadding="0" style="background-color: #f8fafc; padding: 40px 16px;">
    <tr>
      <td align="center">
        <table width="100%" border="0" cellspacing="0" cellpadding="0" style="max-width: 480px; background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; overflow: hidden; box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05);">
          <!-- Header -->
          <tr>
            <td style="padding: 32px 32px 20px 32px; text-align: center; border-bottom: 1px solid #f1f5f9;">
              <h1 style="margin: 0; font-size: 20px; font-weight: 700; letter-spacing: -0.02em; color: #0f172a;">
                Learny Labs
              </h1>
              <p style="margin: 6px 0 0 0; font-size: 11px; color: #64748b; text-transform: uppercase; letter-spacing: 0.08em; font-weight: 600;">
                Email Verification
              </p>
            </td>
          </tr>

          <!-- Body -->
          <tr>
            <td style="padding: 28px 32px 24px 32px;">
              <p style="margin: 0 0 16px 0; font-size: 14px; line-height: 1.6; color: #334155;">
                Thank you for choosing Learny Labs. Please use the verification code below to verify your email address and complete your registration:
              </p>

              <!-- Code Box (Black & White Minimalist) -->
              <table width="100%" border="0" cellspacing="0" cellpadding="0" style="margin: 24px 0;">
                <tr>
                  <td align="center" style="background-color: #f8fafc; border: 1.5px solid #e2e8f0; border-radius: 10px; padding: 18px 20px;">
                    <span style="font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, Courier, monospace; font-size: 32px; font-weight: 700; letter-spacing: 8px; color: #0f172a; display: block;">
                      {code}
                    </span>
                  </td>
                </tr>
              </table>

              <p style="margin: 0 0 8px 0; font-size: 13px; color: #64748b; text-align: center;">
                This code is valid for <strong style="color: #0f172a;">10 minutes</strong>.
              </p>
              <p style="margin: 0; font-size: 12px; color: #94a3b8; text-align: center;">
                If you did not request this verification, no action is needed.
              </p>
            </td>
          </tr>

          <!-- Footer -->
          <tr>
            <td style="padding: 18px 32px 20px 32px; border-top: 1px solid #f1f5f9; text-align: center; background-color: #ffffff;">
              <p style="margin: 0; font-size: 12px; color: #94a3b8;">
                &copy; {datetime.now().year} Learny Labs. All rights reserved.
              </p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""

    await asyncio.to_thread(_send_sync_email, to_email, subject, html_content, text_content)


async def send_password_reset_email(to_email: str, temporary_password: str, org_name: str | None = None) -> None:
    subject = "Your Learny Labs Temporary Password"
    greeting = f" ({org_name})" if org_name else ""
    
    text_content = f"""Hello,

A password reset was requested for your Learny Labs account{greeting}.

Your temporary password is:
{temporary_password}

IMPORTANT SECURITY NOTE:
This temporary password is valid for 10 minutes. Please sign in using this temporary password and change it immediately to your permanent password inside your Profile Settings (click your profile avatar -> Profile Settings -> Security).

If you did not request this password reset, please secure your account immediately.

Best regards,
The Learny Labs Team
"""

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Password Reset</title>
</head>
<body style="margin: 0; padding: 0; background-color: #f8fafc; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; color: #0f172a; -webkit-font-smoothing: antialiased;">
  <table width="100%" border="0" cellspacing="0" cellpadding="0" style="background-color: #f8fafc; padding: 40px 16px;">
    <tr>
      <td align="center">
        <table width="100%" border="0" cellspacing="0" cellpadding="0" style="max-width: 480px; background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; overflow: hidden; box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05);">
          <!-- Header -->
          <tr>
            <td style="padding: 32px 32px 20px 32px; text-align: center; border-bottom: 1px solid #f1f5f9;">
              <h1 style="margin: 0; font-size: 20px; font-weight: 700; letter-spacing: -0.02em; color: #0f172a;">
                Learny Labs
              </h1>
              <p style="margin: 6px 0 0 0; font-size: 11px; color: #64748b; text-transform: uppercase; letter-spacing: 0.08em; font-weight: 600;">
                Password Reset Request
              </p>
            </td>
          </tr>

          <!-- Body -->
          <tr>
            <td style="padding: 28px 32px 24px 32px;">
              <p style="margin: 0 0 16px 0; font-size: 14px; line-height: 1.6; color: #334155;">
                A password reset was requested {greeting}. We have generated a secure temporary password for your account:
              </p>

              <!-- Password Box (Black & White Minimalist) -->
              <table width="100%" border="0" cellspacing="0" cellpadding="0" style="margin: 20px 0;">
                <tr>
                  <td align="center" style="background-color: #f8fafc; border: 1.5px solid #e2e8f0; border-radius: 10px; padding: 16px 20px;">
                    <span style="font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, Courier, monospace; font-size: 20px; font-weight: 700; letter-spacing: 2px; color: #0f172a; display: block; word-break: break-all;">
                      {temporary_password}
                    </span>
                  </td>
                </tr>
              </table>

              <!-- Notice Box -->
              <div style="background-color: #f8fafc; border-left: 3px solid #0f172a; padding: 12px 14px; border-radius: 6px; margin: 18px 0;">
                <p style="margin: 0; font-size: 13px; line-height: 1.5; color: #334155;">
                  <strong>Action Required:</strong> This temporary password is valid for <strong>10 minutes</strong>. Log in with this temporary password, then navigate to <strong>Profile Settings &rarr; Security</strong> to set your permanent password.
                </p>
              </div>

              <p style="margin: 16px 0 0 0; font-size: 12px; color: #94a3b8; text-align: center;">
                If you did not request this password reset, please secure your account immediately.
              </p>
            </td>
          </tr>

          <!-- Footer -->
          <tr>
            <td style="padding: 18px 32px 20px 32px; border-top: 1px solid #f1f5f9; text-align: center; background-color: #ffffff;">
              <p style="margin: 0; font-size: 12px; color: #94a3b8;">
                &copy; {datetime.now().year} Learny Labs. All rights reserved.
              </p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""

    await asyncio.to_thread(_send_sync_email, to_email, subject, html_content, text_content)


async def send_organization_approval_email(to_email: str, org_name: str, login_email: str) -> None:
    subject = f"Your Organization '{org_name}' Has Been Approved - Learny Labs"
    
    text_content = f"""Hello,

Great news! Your organization '{org_name}' has been reviewed and approved by the Learny Labs administration team.

You can now log in to the Organization Portal using your credentials:
Login Email: {login_email}

Portal URL: https://learny-labs.com/login

Inside the portal, you can manage your students, view comprehensive learning analytics, and customize tutoring curricula.

Welcome aboard!
Best regards,
The Learny Labs Team
"""

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Organization Approved</title>
</head>
<body style="margin: 0; padding: 0; background-color: #f8fafc; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; color: #0f172a; -webkit-font-smoothing: antialiased;">
  <table width="100%" border="0" cellspacing="0" cellpadding="0" style="background-color: #f8fafc; padding: 40px 16px;">
    <tr>
      <td align="center">
        <table width="100%" border="0" cellspacing="0" cellpadding="0" style="max-width: 500px; background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; overflow: hidden; box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05);">
          <!-- Header -->
          <tr>
            <td style="padding: 32px 32px 20px 32px; text-align: center; border-bottom: 1px solid #f1f5f9;">
              <h1 style="margin: 0; font-size: 20px; font-weight: 700; letter-spacing: -0.02em; color: #0f172a;">
                Learny Labs
              </h1>
              <p style="margin: 6px 0 0 0; font-size: 11px; color: #10b981; text-transform: uppercase; letter-spacing: 0.08em; font-weight: 600;">
                Organization Application Approved
              </p>
            </td>
          </tr>

          <!-- Body -->
          <tr>
            <td style="padding: 28px 32px 24px 32px;">
              <h2 style="margin: 0 0 12px 0; font-size: 18px; font-weight: 600; color: #0f172a;">
                Welcome to Learny Labs, {org_name}!
              </h2>
              <p style="margin: 0 0 16px 0; font-size: 14px; line-height: 1.6; color: #334155;">
                We are thrilled to inform you that your organization registration has been approved by our team. Your institutional portal is now active and ready to use.
              </p>

              <!-- Account Details Box -->
              <table width="100%" border="0" cellspacing="0" cellpadding="0" style="margin: 20px 0; background-color: #f8fafc; border: 1.5px solid #e2e8f0; border-radius: 10px; padding: 16px 20px;">
                <tr>
                  <td>
                    <div style="font-size: 12px; color: #64748b; margin-bottom: 4px;">Organization Name</div>
                    <div style="font-size: 14px; font-weight: 600; color: #0f172a; margin-bottom: 12px;">{org_name}</div>
                    
                    <div style="font-size: 12px; color: #64748b; margin-bottom: 4px;">Administrator Login Email</div>
                    <div style="font-size: 14px; font-weight: 600; color: #0f172a;">{login_email}</div>
                  </td>
                </tr>
              </table>

              <div style="text-align: center; margin: 26px 0;">
                <a href="https://learny-labs.com/login" style="display: inline-block; background-color: #0f172a; color: #ffffff; text-decoration: none; padding: 12px 28px; font-size: 14px; font-weight: 600; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1);">
                  Sign In to Organization Portal &rarr;
                </a>
              </div>

              <p style="margin: 20px 0 0 0; font-size: 13px; line-height: 1.5; color: #64748b;">
                If you have any questions or need help onboarding your students, please feel free to reach out to our team.
              </p>
            </td>
          </tr>

          <!-- Footer -->
          <tr>
            <td style="padding: 18px 32px 20px 32px; border-top: 1px solid #f1f5f9; text-align: center; background-color: #ffffff;">
              <p style="margin: 0; font-size: 12px; color: #94a3b8;">
                &copy; {datetime.now().year} Learny Labs. All rights reserved.
              </p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""

    try:
        await asyncio.to_thread(_send_sync_email, to_email, subject, html_content, text_content)
    except Exception as e:
        logger.warning(f"[EMAIL WARNING] Failed to send organization approval email to {to_email}: {e}")


async def send_organization_rejection_email(to_email: str, org_name: str, reason: str | None = None) -> None:
    subject = f"Update Regarding Your Organization Application '{org_name}' - Learny Labs"
    reason_text = f"\nReason / Feedback: {reason}\n" if reason else ""
    
    text_content = f"""Hello,

Thank you for your interest in Learny Labs.

We have reviewed your registration application for '{org_name}'. Unfortunately, we are unable to approve your organization application at this time.{reason_text}

If you believe this was a mistake or have additional documentation to provide, please contact our support team.

Best regards,
The Learny Labs Team
"""

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Organization Application Status</title>
</head>
<body style="margin: 0; padding: 0; background-color: #f8fafc; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; color: #0f172a; -webkit-font-smoothing: antialiased;">
  <table width="100%" border="0" cellspacing="0" cellpadding="0" style="background-color: #f8fafc; padding: 40px 16px;">
    <tr>
      <td align="center">
        <table width="100%" border="0" cellspacing="0" cellpadding="0" style="max-width: 500px; background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; overflow: hidden; box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05);">
          <!-- Header -->
          <tr>
            <td style="padding: 32px 32px 20px 32px; text-align: center; border-bottom: 1px solid #f1f5f9;">
              <h1 style="margin: 0; font-size: 20px; font-weight: 700; letter-spacing: -0.02em; color: #0f172a;">
                Learny Labs
              </h1>
              <p style="margin: 6px 0 0 0; font-size: 11px; color: #ef4444; text-transform: uppercase; letter-spacing: 0.08em; font-weight: 600;">
                Application Status Update
              </p>
            </td>
          </tr>

          <!-- Body -->
          <tr>
            <td style="padding: 28px 32px 24px 32px;">
              <h2 style="margin: 0 0 12px 0; font-size: 17px; font-weight: 600; color: #0f172a;">
                Regarding your application for {org_name}
              </h2>
              <p style="margin: 0 0 16px 0; font-size: 14px; line-height: 1.6; color: #334155;">
                Thank you for applying to create an organization on Learny Labs. After careful review, we regret to inform you that we are unable to approve your application at this time.
              </p>

              {f'''<div style="background-color: #fef2f2; border-left: 3px solid #ef4444; padding: 14px 16px; border-radius: 6px; margin: 18px 0;">
                <div style="font-size: 12px; font-weight: 600; color: #991b1b; text-transform: uppercase; margin-bottom: 4px;">Review Feedback</div>
                <div style="font-size: 13px; line-height: 1.5; color: #7f1d1d;">{reason}</div>
              </div>''' if reason else ''}

              <p style="margin: 16px 0 0 0; font-size: 13px; line-height: 1.5; color: #64748b;">
                If you have questions or would like to provide additional information, please reply directly to this email or contact support.
              </p>
            </td>
          </tr>

          <!-- Footer -->
          <tr>
            <td style="padding: 18px 32px 20px 32px; border-top: 1px solid #f1f5f9; text-align: center; background-color: #ffffff;">
              <p style="margin: 0; font-size: 12px; color: #94a3b8;">
                &copy; {datetime.now().year} Learny Labs. All rights reserved.
              </p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""

    try:
        await asyncio.to_thread(_send_sync_email, to_email, subject, html_content, text_content)
    except Exception as e:
        logger.warning(f"[EMAIL WARNING] Failed to send organization rejection email to {to_email}: {e}")


async def send_support_inquiry_email(
    from_user_email: str,
    inquiry_subject: str,
    message: str,
    category: str | None = None,
    attachment_bytes: bytes | None = None,
    attachment_filename: str | None = None,
    attachment_content_type: str | None = None,
    attachment_url: str | None = None,
) -> None:
    to_email = settings.SUPPORT_EMAIL or settings.CONTACT_EMAIL or "help@learny-labs.com"
    category_name = category.replace("_", " ").title() if category else "General Support"
    subject = f"[{category_name}] {inquiry_subject}"
    
    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{subject}</title>
  <style>
    body {{
      margin: 0;
      padding: 0;
      background-color: #f8fafc;
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
      -webkit-text-size-adjust: 100%;
      -ms-text-size-adjust: 100%;
    }}
    table {{
      border-collapse: collapse;
      mso-table-lspace: 0pt;
      mso-table-rspace: 0pt;
    }}
    @media only screen and (max-width: 600px) {{
      .email-wrapper {{
        padding: 12px 8px !important;
      }}
      .card-table {{
        width: 100% !important;
        max-width: 100% !important;
        border-radius: 8px !important;
      }}
      .card-header {{
        padding: 16px 18px !important;
      }}
      .card-header h2 {{
        font-size: 16px !important;
      }}
      .card-body {{
        padding: 16px !important;
      }}
      .meta-cell-label {{
        width: 64px !important;
        font-size: 12px !important;
      }}
      .meta-cell-value {{
        font-size: 13px !important;
      }}
      .message-box {{
        padding: 14px !important;
        font-size: 13px !important;
      }}
    }}
  </style>
</head>
<body style="margin: 0; padding: 0; background-color: #f8fafc; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; color: #0f172a;">
  <table width="100%" border="0" cellpadding="0" cellspacing="0" role="presentation" style="background-color: #f8fafc;">
    <tr>
      <td class="email-wrapper" align="center" style="padding: 24px 12px;">
        <table class="card-table" width="100%" border="0" cellpadding="0" cellspacing="0" role="presentation" style="max-width: 580px; width: 100%; background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; overflow: hidden; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.05);">
          <!-- Header -->
          <tr>
            <td class="card-header" style="background-color: #0f172a; padding: 20px 28px; color: #ffffff;">
              <h2 style="margin: 0; font-size: 18px; font-weight: 600; letter-spacing: -0.01em; color: #ffffff;">Learny Labs Help &amp; Reports</h2>
              <span style="display: inline-block; margin-top: 6px; background-color: rgba(255,255,255,0.15); padding: 3px 10px; border-radius: 9999px; font-size: 12px; font-weight: 500; color: #ffffff;">
                {category_name}
              </span>
            </td>
          </tr>

          <!-- Content Details -->
          <tr>
            <td class="card-body" style="padding: 24px 28px;">
              <table width="100%" border="0" cellpadding="4" cellspacing="0" role="presentation" style="font-size: 14px; color: #334155; margin-bottom: 16px;">
                <tr>
                  <td class="meta-cell-label" width="90" style="font-weight: 600; color: #64748b; vertical-align: top;">From:</td>
                  <td class="meta-cell-value"><a href="mailto:{from_user_email}" style="color: #0f172a; text-decoration: none; font-weight: 500; word-break: break-all;">{from_user_email}</a></td>
                </tr>
                <tr>
                  <td class="meta-cell-label" style="font-weight: 600; color: #64748b; vertical-align: top;">Subject:</td>
                  <td class="meta-cell-value" style="color: #0f172a; font-weight: 600; word-break: break-word;">{inquiry_subject}</td>
                </tr>
                <tr>
                  <td class="meta-cell-label" style="font-weight: 600; color: #64748b; vertical-align: top;">Date:</td>
                  <td class="meta-cell-value" style="color: #475569;">{datetime.now().strftime('%b %d, %Y - %H:%M UTC')}</td>
                </tr>
                {f'''<tr>
                  <td class="meta-cell-label" style="font-weight: 600; color: #64748b; vertical-align: top;">Attachment:</td>
                  <td class="meta-cell-value">
                    <span style="word-break: break-all;">📎 {attachment_filename}</span>
                    {f' — <a href="{attachment_url}" target="_blank" style="color: #0284c7; text-decoration: underline;">View in Storage</a>' if attachment_url else ''}
                  </td>
                </tr>''' if attachment_filename else ''}
              </table>

              <hr style="border: none; border-top: 1px solid #e2e8f0; margin: 16px 0;" />

              <div style="font-size: 12px; font-weight: 600; color: #64748b; text-transform: uppercase; letter-spacing: 0.04em; margin-bottom: 8px;">
                Message:
              </div>
              <div class="message-box" style="background-color: #f8fafc; border: 1px solid #e2e8f0; padding: 18px; border-radius: 8px; font-size: 14px; line-height: 1.6; color: #1e293b; white-space: pre-wrap; word-break: break-word; overflow-wrap: break-word;">{message}</div>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""
    support_sender = settings.SUPPORT_EMAIL or f"help@{settings.ZOHO_DOMAIN or 'learny-labs.com'}"
    try:
        await asyncio.to_thread(
            _send_sync_email,
            to_email=to_email,
            subject=subject,
            html_content=html_content,
            text_content=None,
            attachment_bytes=attachment_bytes,
            attachment_filename=attachment_filename,
            attachment_content_type=attachment_content_type,
            reply_to=from_user_email,
            from_name="Learny Labs Support",
            sender_email=support_sender,
        )
    except Exception as e:
        logger.warning(f"[EMAIL WARNING] Failed to send support inquiry email to {to_email}: {e}")


async def send_payment_receipt_email(
    to_email: str,
    ticket_number: str,
    plan_name: str,
    credits: int,
    amount_usd: float,
    user_name: str | None = None,
    date_str: str | None = None,
) -> None:
    """
    Sends a personalized purchase confirmation receipt and thank-you letter
    with the official transaction ticket reference number upon successful payment.
    """
    display_name = user_name or to_email.split("@")[0].capitalize()
    formatted_date = date_str or datetime.now().strftime("%B %d, %Y, %I:%M %p UTC")
    subject = f"Receipt & Thank You for Your Purchase - Ticket #{ticket_number}"

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Payment Receipt - Learny Labs</title>
  <style>
    body {{
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
      margin: 0;
      padding: 0;
      background-color: #f1f5f9;
      color: #0f172a;
    }}
    .email-wrapper {{
      max-width: 600px;
      margin: 30px auto;
      background: #ffffff;
      border-radius: 12px;
      overflow: hidden;
      box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1), 0 2px 4px -2px rgba(0, 0, 0, 0.1);
      border: 1px solid #e2e8f0;
    }}
    .header {{
      background: linear-gradient(135deg, #09090b 0%, #1e1b4b 100%);
      color: #ffffff;
      padding: 36px 32px;
      text-align: center;
    }}
    .header h1 {{
      margin: 0 0 8px 0;
      font-size: 24px;
      font-weight: 700;
      letter-spacing: -0.02em;
    }}
    .header p {{
      margin: 0;
      color: #94a3b8;
      font-size: 14px;
    }}
    .content {{
      padding: 32px;
    }}
    .greeting {{
      font-size: 16px;
      line-height: 1.6;
      color: #334155;
      margin-bottom: 24px;
    }}
    .receipt-card {{
      background-color: #f8fafc;
      border: 1px solid #e2e8f0;
      border-radius: 8px;
      padding: 24px;
      margin-bottom: 28px;
    }}
    .receipt-title {{
      font-size: 13px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: #64748b;
      margin-bottom: 16px;
      border-bottom: 1px solid #e2e8f0;
      padding-bottom: 8px;
    }}
    .receipt-row {{
      display: flex;
      justify-content: space-between;
      margin-bottom: 12px;
      font-size: 14px;
    }}
    .receipt-label {{
      color: #64748b;
    }}
    .receipt-value {{
      font-weight: 600;
      color: #0f172a;
      text-align: right;
    }}
    .receipt-total {{
      border-top: 2px dashed #cbd5e1;
      margin-top: 14px;
      padding-top: 14px;
      font-size: 16px;
      font-weight: 700;
      color: #047857;
    }}
    .ticket-badge {{
      display: inline-block;
      background: #e0f2fe;
      color: #0369a1;
      padding: 4px 10px;
      border-radius: 6px;
      font-family: monospace;
      font-size: 13px;
      font-weight: 700;
    }}
    .credits-badge {{
      display: inline-block;
      background: #ecfdf5;
      color: #059669;
      padding: 3px 8px;
      border-radius: 4px;
      font-weight: 700;
    }}
    .thank-you-note {{
      background: #faf5ff;
      border: 1px solid #f3e8ff;
      border-radius: 8px;
      padding: 20px;
      margin-bottom: 28px;
      font-size: 14px;
      line-height: 1.6;
      color: #581c87;
    }}
    .footer {{
      background: #f8fafc;
      padding: 20px 32px;
      text-align: center;
      border-top: 1px solid #e2e8f0;
      font-size: 13px;
      color: #64748b;
    }}
    .footer a {{
      color: #6366f1;
      text-decoration: none;
    }}
  </style>
</head>
<body>
  <div class="email-wrapper">
    <div class="header">
      <h1>Payment Confirmed</h1>
      <p>Official Receipt &amp; Credit Deposit</p>
    </div>

    <div class="content">
      <div class="greeting">
        Dear <strong>{display_name}</strong>,
        <br><br>
        Thank you for purchasing study credits with <strong>Learny Labs</strong>! We have received your payment via Whish Pay, and your account has been credited successfully.
      </div>

      <div class="receipt-card">
        <div class="receipt-title">Transaction Receipt</div>

        <table style="width: 100%; border-collapse: collapse;">
          <tr>
            <td style="padding: 6px 0; color: #64748b; font-size: 14px;">Ticket Number:</td>
            <td style="padding: 6px 0; text-align: right; font-size: 14px;"><span class="ticket-badge">{ticket_number}</span></td>
          </tr>
          <tr>
            <td style="padding: 6px 0; color: #64748b; font-size: 14px;">Package Purchased:</td>
            <td style="padding: 6px 0; text-align: right; font-size: 14px; font-weight: 600; color: #0f172a;">{plan_name}</td>
          </tr>
          <tr>
            <td style="padding: 6px 0; color: #64748b; font-size: 14px;">Credits Deposited:</td>
            <td style="padding: 6px 0; text-align: right; font-size: 14px;"><span class="credits-badge">+{credits:,} Credits</span></td>
          </tr>
          <tr>
            <td style="padding: 6px 0; color: #64748b; font-size: 14px;">Payment Method:</td>
            <td style="padding: 6px 0; text-align: right; font-size: 14px; color: #0f172a;">Whish Pay</td>
          </tr>
          <tr>
            <td style="padding: 6px 0; color: #64748b; font-size: 14px;">Date &amp; Time:</td>
            <td style="padding: 6px 0; text-align: right; font-size: 14px; color: #0f172a;">{formatted_date}</td>
          </tr>
          <tr>
            <td style="padding: 14px 0 0 0; color: #0f172a; font-weight: 700; font-size: 15px; border-top: 1px dashed #cbd5e1;">Total Amount Paid:</td>
            <td style="padding: 14px 0 0 0; text-align: right; font-size: 17px; font-weight: 700; color: #059669; border-top: 1px dashed #cbd5e1;">${amount_usd:.2f} USD</td>
          </tr>
        </table>
      </div>

      <div class="thank-you-note">
        <strong>A note from our team:</strong>
        <p style="margin: 8px 0 0 0;">
          Your credits are immediately available for live Socratic voice sessions and on-demand quiz generation. If you ever have any questions about your session history or need help, please reach out to us at <a href="mailto:help@learny-labs.com" style="color: #6d28d9; font-weight: 600;">help@learny-labs.com</a>.
        </p>
      </div>

      <p style="font-size: 14px; color: #64748b; line-height: 1.5; margin: 0;">
        Warm regards,<br>
        <strong>The Learny Labs Team</strong>
      </p>
    </div>

    <div class="footer">
      Learny Labs &copy; {datetime.now().year} &bull; <a href="https://learny-labs.com">learny-labs.com</a> &bull; Support: <a href="mailto:help@learny-labs.com">help@learny-labs.com</a>
    </div>
  </div>
</body>
</html>
"""

    text_content = f"""Hello {display_name},

Thank you for your purchase with Learny Labs!

Payment Details:
- Ticket Number: {ticket_number}
- Package: {plan_name}
- Credits Added: +{credits:,} Credits
- Total Paid: ${amount_usd:.2f} USD
- Date: {formatted_date}
- Gateway: Whish Pay

Your credits have been added to your account balance and are ready to use.

Best regards,
The Learny Labs Team
help@learny-labs.com
"""

    sales_sender = "sales@learny-labs.com"
    try:
        await asyncio.to_thread(
            _send_sync_email,
            to_email=to_email,
            subject=subject,
            html_content=html_content,
            text_content=text_content,
            from_name="Learny Labs Billing",
            sender_email=sales_sender,
        )
        logger.info(f"[Email] Successfully sent payment receipt for ticket {ticket_number} to {to_email}.")
    except Exception as e:
        logger.warning(f"[EMAIL WARNING] Failed to send payment receipt email to {to_email}: {e}")


def build_admin_professional_email_html(
    subject: str,
    body: str,
    headline: str | None = None,
    greeting: str | None = None,
    badge_text: str | None = None,
    badge_type: str | None = "announcement",
    cta_text: str | None = None,
    cta_url: str | None = None,
    sign_off: str | None = None,
    sender_address: str = "noreply@learny-labs.com",
    include_unsubscribe: bool = False,
    recipient_email: str | None = None,
) -> str:
    """
    Renders a sleek, minimal, black-and-white executive HTML email.
    Matches the Learny Labs minimalist pro theme.
    """
    headline_html = ""
    if headline and headline.strip():
        headline_html = f"""<h2 style="margin: 0 0 16px 0; font-size: 18px; font-weight: 700; color: #09090b; line-height: 1.4; letter-spacing: -0.01em;">{headline.strip()}</h2>"""

    greeting_html = ""
    if greeting and greeting.strip():
        greeting_html = f"""<p style="margin: 0 0 16px 0; font-size: 14px; font-weight: 600; color: #18181b;">{greeting.strip()}</p>"""

    # Format body into clean paragraphs
    formatted_body_paragraphs = []
    for paragraph in body.strip().split("\n\n"):
        p_clean = paragraph.strip().replace("\n", "<br>")
        if p_clean:
            formatted_body_paragraphs.append(
                f"""<p style="margin: 0 0 14px 0; font-size: 14px; line-height: 1.7; color: #27272a;">{p_clean}</p>"""
            )
    body_content_html = "".join(formatted_body_paragraphs)

    cta_html = ""
    if cta_text and cta_text.strip() and cta_url and cta_url.strip():
        cta_html = f"""
        <div style="margin: 24px 0;">
          <a href="{cta_url.strip()}" target="_blank" style="display: inline-block; background-color: #09090b; color: #ffffff; padding: 11px 22px; font-size: 13px; font-weight: 600; text-decoration: none; border-radius: 6px;">
            {cta_text.strip()} &rarr;
          </a>
        </div>
        """

    sign_off_html = ""
    if sign_off and sign_off.strip():
        sign_off_clean = sign_off.strip().replace("\n", "<br>")
        sign_off_html = f"""
        <div style="margin-top: 24px; padding-top: 18px; border-top: 1px solid #f4f4f5; font-size: 13px; line-height: 1.6; color: #52525b;">
          {sign_off_clean}
        </div>
        """

    app_base = (
        settings.APP_PUBLIC_URL.rstrip("/")
        if (settings.APP_PUBLIC_URL and settings.APP_PUBLIC_URL.startswith("https://"))
        else "https://learny-labs.com"
    )
    from app.security.jwt_handler import generate_unsubscribe_token
    token = generate_unsubscribe_token(recipient_email) if recipient_email else ""
    unsubscribe_url = (
        f"{app_base}/unsubscribe?email={recipient_email}&token={token}"
        if recipient_email
        else f"{app_base}/dashboard/settings"
    )

    top_preheader_bar = ""
    if include_unsubscribe:
        top_preheader_bar = f"""
        <div style="background-color: #f4f4f5; border-bottom: 1px solid #e4e4e7; padding: 9px 32px;">
          <table width="100%" border="0" cellspacing="0" cellpadding="0">
            <tr>
              <td align="left" style="font-size: 11px; color: #71717a; font-weight: 500;">
                Official Platform Communication
              </td>
              <td align="right" style="font-size: 11px; text-align: right;">
                <a href="{unsubscribe_url}" target="_blank" style="color: #09090b; font-weight: 700; text-decoration: underline; letter-spacing: 0.02em;">Unsubscribe</a>
              </td>
            </tr>
          </table>
        </div>
        """

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{subject}</title>
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
</head>
<body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; margin: 0; padding: 0; background-color: #f8fafc; color: #0f172a;">
  <div style="max-width: 580px; margin: 32px auto; background-color: #ffffff; border-radius: 8px; overflow: hidden; border: 1px solid #e4e4e7;">
    
    <!-- Top Utility Preheader Bar (Single Unsubscribe Link) -->
    {top_preheader_bar}

    <!-- Minimalist Black & White Header -->
    <div style="background-color: #ffffff; border-bottom: 1px solid #e4e4e7; padding: 22px 32px; text-align: left;">
      <h1 style="margin: 0; font-size: 16px; font-weight: 800; letter-spacing: 0.05em; color: #09090b; text-transform: uppercase;">Learny Labs</h1>
      <p style="margin: 3px 0 0 0; font-size: 11px; color: #71717a; text-transform: uppercase; letter-spacing: 0.06em;">Official Desk</p>
    </div>

    <!-- Body Content -->
    <div style="padding: 32px 32px 24px 32px;">
      {headline_html}
      {greeting_html}
      {body_content_html}
      {cta_html}
      {sign_off_html}
    </div>

    <!-- Minimalist Footer -->
    <div style="background-color: #fafafa; border-top: 1px solid #f4f4f5; padding: 18px 32px; text-align: center;">
      <p style="margin: 0; font-size: 11px; color: #a1a1aa;">&copy; {datetime.now().year} Learny Labs. All rights reserved.</p>
    </div>

  </div>
</body>
</html>
"""
    return html


async def send_admin_professional_email(
    to_email: str,
    subject: str,
    body: str,
    headline: str | None = None,
    greeting: str | None = None,
    badge_text: str | None = None,
    badge_type: str | None = None,
    cta_text: str | None = None,
    cta_url: str | None = None,
    sign_off: str | None = None,
    sender_name: str | None = "Learny Labs",
    sender_address: str = "noreply@learny-labs.com",
    include_unsubscribe: bool = False,
) -> None:
    """
    Dispatches a minimal, black-and-white professional email sent via specified address (help@, sales@, or noreply@).
    Includes RFC 8058 One-Click List-Unsubscribe header when include_unsubscribe is True.
    """
    clean_sender = sender_address.strip() if sender_address else "noreply@learny-labs.com"

    html_content = build_admin_professional_email_html(
        subject=subject,
        body=body,
        headline=headline,
        greeting=greeting,
        badge_text=badge_text,
        badge_type=badge_type,
        cta_text=cta_text,
        cta_url=cta_url,
        sign_off=sign_off,
        sender_address=clean_sender,
        include_unsubscribe=include_unsubscribe,
        recipient_email=to_email,
    )

    text_parts = []
    if greeting:
        text_parts.append(greeting)
    if headline:
        text_parts.append(f"\n{headline}\n")
    text_parts.append(body)
    if cta_text and cta_url:
        text_parts.append(f"\n{cta_text}: {cta_url}\n")
    if sign_off:
        text_parts.append(f"\n{sign_off}")
    app_base = (
        settings.APP_PUBLIC_URL.rstrip("/")
        if (settings.APP_PUBLIC_URL and settings.APP_PUBLIC_URL.startswith("https://"))
        else "https://learny-labs.com"
    )
    api_base = (
        settings.API_PUBLIC_URL.rstrip("/")
        if (settings.API_PUBLIC_URL and settings.API_PUBLIC_URL.startswith("https://"))
        else "https://api.learny-labs.com"
    )

    from app.security.jwt_handler import generate_unsubscribe_token
    token = generate_unsubscribe_token(to_email) if to_email else ""

    if include_unsubscribe:
        text_parts.append(f"\n---\nYou received this official announcement as a registered member of Learny Labs. To adjust your email preferences or unsubscribe, visit {app_base}/unsubscribe?email={to_email}&token={token} or reply with 'unsubscribe'.")

    text_content = "\n\n".join(text_parts)

    headers = {}
    if include_unsubscribe:
        # Full RFC 8058 compliance for Gmail & Apple Mail one-click unsubscribe
        headers["List-Unsubscribe"] = f"<{api_base}/api/v1/auth/unsubscribe?email={to_email}&token={token}>, <mailto:help@learny-labs.com?subject=Unsubscribe>"
        headers["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"

    await asyncio.to_thread(
        _send_sync_email,
        to_email=to_email,
        subject=subject,
        html_content=html_content,
        text_content=text_content,
        from_name=sender_name or "Learny Labs",
        sender_email=clean_sender,
        headers=headers if headers else None,
    )





