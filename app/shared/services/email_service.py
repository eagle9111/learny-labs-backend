import smtplib
import asyncio
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from app.core.config import get_settings

settings = get_settings()

def _get_sender_email() -> str:
    if settings.ZOHO_SENDER_EMAIL:
        return settings.ZOHO_SENDER_EMAIL
    if settings.ZOHO_USERNAME and "@" in settings.ZOHO_USERNAME:
        return settings.ZOHO_USERNAME
    domain = settings.ZOHO_DOMAIN or "learny-labs.com"
    return f"auth@{domain}"

def _send_sync_email(to_email: str, subject: str, html_content: str, text_content: str | None = None) -> None:
    sender_email = _get_sender_email()
    
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"Learny Labs <{sender_email}>"
    msg["To"] = to_email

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
            server.sendmail(sender_email, to_email, msg.as_string())
    else:
        with smtplib.SMTP(server_name, port, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(username, password)
            server.sendmail(sender_email, to_email, msg.as_string())


async def send_verification_email(to_email: str, code: str) -> None:
    subject = f"{code} is your Learny Labs Organization Verification Code"
    
    text_content = f"""Hello,

Your verification code for registering your organization with Learny Labs is: {code}

This code will remain valid for 5 days.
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
<body style="margin: 0; padding: 0; background-color: #0b0f17; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; color: #f3f4f6;">
  <table width="100%" border="0" cellspacing="0" cellpadding="0" style="background-color: #0b0f17; padding: 40px 20px;">
    <tr>
      <td align="center">
        <table width="100%" max-width="520" border="0" cellspacing="0" cellpadding="0" style="max-width: 520px; background-color: #111827; border: 1px solid #1f2937; border-radius: 16px; overflow: hidden; box-shadow: 0 10px 25px rgba(0, 0, 0, 0.4);">
          <!-- Header -->
          <tr>
            <td style="padding: 32px 32px 20px 32px; text-align: center; border-bottom: 1px solid #1f2937;">
              <h1 style="margin: 0; font-size: 22px; font-weight: 800; letter-spacing: -0.5px; color: #ffffff;">
                Learny<span style="color: #3b82f6;">Labs</span>
              </h1>
              <p style="margin: 6px 0 0 0; font-size: 13px; color: #9ca3af; text-transform: uppercase; letter-spacing: 1px; font-weight: 600;">
                Organization Verification
              </p>
            </td>
          </tr>

          <!-- Body -->
          <tr>
            <td style="padding: 32px 32px 24px 32px;">
              <p style="margin: 0 0 16px 0; font-size: 15px; line-height: 1.6; color: #d1d5db;">
                Thank you for registering your organization with Learny Labs. Please use the verification code below to verify your email address and complete registration:
              </p>

              <!-- Code Box -->
              <table width="100%" border="0" cellspacing="0" cellpadding="0" style="margin: 28px 0;">
                <tr>
                  <td align="center" style="background: linear-gradient(135deg, rgba(37, 99, 235, 0.1) 0%, rgba(59, 130, 246, 0.05) 100%); border: 1px solid rgba(59, 130, 246, 0.3); border-radius: 12px; padding: 20px;">
                    <span style="font-family: 'Courier New', Courier, monospace; font-size: 36px; font-weight: 800; letter-spacing: 10px; color: #60a5fa; display: block; text-shadow: 0 0 20px rgba(96, 165, 250, 0.3);">
                      {code}
                    </span>
                  </td>
                </tr>
              </table>

              <p style="margin: 0 0 8px 0; font-size: 13px; color: #9ca3af; text-align: center;">
                ⏳ This code is valid for <strong>5 days</strong>.
              </p>
              <p style="margin: 0; font-size: 12px; color: #6b7280; text-align: center;">
                If you did not request this verification, no action is needed.
              </p>
            </td>
          </tr>

          <!-- Footer -->
          <tr>
            <td style="padding: 20px 32px 28px 32px; border-top: 1px solid #1f2937; text-align: center;">
              <p style="margin: 0; font-size: 12px; color: #4b5563;">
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
    greeting = f"for {org_name}" if org_name else ""
    
    text_content = f"""Hello,

A password reset was requested for your Learny Labs organization account {greeting}.

Your temporary password is:
{temporary_password}

IMPORTANT SECURITY NOTE:
Please sign in using this temporary password and change it immediately to your permanent password inside your Profile Settings (click your profile avatar -> Profile Settings -> Security).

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
<body style="margin: 0; padding: 0; background-color: #0b0f17; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; color: #f3f4f6;">
  <table width="100%" border="0" cellspacing="0" cellpadding="0" style="background-color: #0b0f17; padding: 40px 20px;">
    <tr>
      <td align="center">
        <table width="100%" max-width="520" border="0" cellspacing="0" cellpadding="0" style="max-width: 520px; background-color: #111827; border: 1px solid #1f2937; border-radius: 16px; overflow: hidden; box-shadow: 0 10px 25px rgba(0, 0, 0, 0.4);">
          <!-- Header -->
          <tr>
            <td style="padding: 32px 32px 20px 32px; text-align: center; border-bottom: 1px solid #1f2937;">
              <h1 style="margin: 0; font-size: 22px; font-weight: 800; letter-spacing: -0.5px; color: #ffffff;">
                Learny<span style="color: #3b82f6;">Labs</span>
              </h1>
              <p style="margin: 6px 0 0 0; font-size: 13px; color: #f59e0b; text-transform: uppercase; letter-spacing: 1px; font-weight: 600;">
                Password Reset Request
              </p>
            </td>
          </tr>

          <!-- Body -->
          <tr>
            <td style="padding: 32px 32px 24px 32px;">
              <p style="margin: 0 0 16px 0; font-size: 15px; line-height: 1.6; color: #d1d5db;">
                A password reset was requested {greeting}. We have generated a secure temporary password for your account:
              </p>

              <!-- Password Box -->
              <table width="100%" border="0" cellspacing="0" cellpadding="0" style="margin: 24px 0;">
                <tr>
                  <td align="center" style="background: linear-gradient(135deg, rgba(245, 158, 11, 0.1) 0%, rgba(217, 119, 6, 0.05) 100%); border: 1px solid rgba(245, 158, 11, 0.3); border-radius: 12px; padding: 18px 24px;">
                    <span style="font-family: 'Courier New', Courier, monospace; font-size: 24px; font-weight: 800; letter-spacing: 2px; color: #fbbf24; display: block; word-break: break-all;">
                      {temporary_password}
                    </span>
                  </td>
                </tr>
              </table>

              <!-- Notice Box -->
              <div style="background-color: rgba(31, 41, 55, 0.6); border-left: 4px solid #3b82f6; padding: 14px 16px; border-radius: 6px; margin: 20px 0;">
                <p style="margin: 0; font-size: 13px; line-height: 1.5; color: #93c5fd;">
                  💡 <strong>Action Required:</strong> Log in with this temporary password, then go to <strong>Profile Settings &rarr; Security</strong> to set your custom permanent password.
                </p>
              </div>

              <p style="margin: 16px 0 0 0; font-size: 12px; color: #6b7280; text-align: center;">
                If you did not request this password reset, please review your account activity.
              </p>
            </td>
          </tr>

          <!-- Footer -->
          <tr>
            <td style="padding: 20px 32px 28px 32px; border-top: 1px solid #1f2937; text-align: center;">
              <p style="margin: 0; font-size: 12px; color: #4b5563;">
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
