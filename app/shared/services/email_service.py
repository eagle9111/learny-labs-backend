import logging
import smtplib
import asyncio
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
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
                Organization Verification
              </p>
            </td>
          </tr>

          <!-- Body -->
          <tr>
            <td style="padding: 28px 32px 24px 32px;">
              <p style="margin: 0 0 16px 0; font-size: 14px; line-height: 1.6; color: #334155;">
                Thank you for registering your organization with Learny Labs. Please use the verification code below to verify your email address and complete registration:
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
                This code is valid for <strong style="color: #0f172a;">5 days</strong>.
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
                  <strong>Action Required:</strong> Log in with this temporary password, then navigate to <strong>Profile Settings &rarr; Security</strong> to set your permanent password.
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


async def send_support_inquiry_email(from_user_email: str, inquiry_subject: str, message: str) -> None:
    to_email = settings.SUPPORT_EMAIL or settings.CONTACT_EMAIL or "help@learny-labs.com"
    subject = f"[Support Inquiry] {inquiry_subject} from {from_user_email}"
    
    text_content = f"""New Support Inquiry:
From: {from_user_email}
Subject: {inquiry_subject}
Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S UTC')}

Message:
{message}
"""
    html_content = f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"></head>
<body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background-color: #f8fafc; padding: 24px;">
  <table width="100%" cellpadding="0" cellspacing="0">
    <tr>
      <td align="center">
        <table width="560" style="background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 24px;">
          <tr>
            <td>
              <h2 style="margin: 0 0 16px 0; color: #0f172a; font-size: 18px;">New Support Inquiry</h2>
              <p style="margin: 4px 0; font-size: 14px; color: #475569;"><strong>From:</strong> {from_user_email}</p>
              <p style="margin: 4px 0; font-size: 14px; color: #475569;"><strong>Subject:</strong> {inquiry_subject}</p>
              <hr style="border: none; border-top: 1px solid #e2e8f0; margin: 16px 0;" />
              <div style="background-color: #f8fafc; padding: 16px; border-radius: 6px; font-size: 14px; line-height: 1.6; color: #1e293b; white-space: pre-wrap;">{message}</div>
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
        logger.warning(f"[EMAIL WARNING] Failed to send support inquiry email to {to_email}: {e}")


