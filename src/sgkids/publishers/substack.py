import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime
from sgkids.config import settings

logger = logging.getLogger(__name__)


class SubstackPublisher:
    """Primary publisher using python-substack."""

    def publish(self, title: str, body: str, dry_run: bool = False) -> bool:
        if dry_run:
            print(f"\n--- DRY RUN: Substack post ---")
            print(f"Title: {title}")
            print(f"Body:\n{body}\n")
            return True
        try:
            from substack import Api
            api = Api(
                email=settings.substack_email,
                password=settings.substack_password,
                publication_url=settings.substack_publication_url,
            )
            post = api.post(
                title=title,
                subtitle=f"Your weekly roundup of Singapore family activities",
                body=body,
                is_published=True,
            )
            logger.info(f"Published Substack post: {post.get('id')}")
            return True
        except Exception as e:
            logger.error(f"Substack API publish failed: {e}")
            return False


class EmailFallbackPublisher:
    """Fallback: email-to-publish via Substack's email address."""

    def publish(self, title: str, body: str, dry_run: bool = False) -> bool:
        if dry_run:
            print(f"\n--- DRY RUN: Email-to-Substack ---")
            print(f"To: post@substack.com")
            print(f"Subject: {title}")
            print(f"Body:\n{body[:200]}...\n")
            return True
        try:
            msg = MIMEMultipart("alternative")
            msg["Subject"] = title
            msg["From"] = settings.substack_email
            msg["To"] = "post@substack.com"
            msg.attach(MIMEText(body, "plain"))
            with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
                server.login(settings.substack_email, settings.substack_password)
                server.sendmail(settings.substack_email, "post@substack.com", msg.as_string())
            logger.info("Sent digest via email fallback")
            return True
        except Exception as e:
            logger.error(f"Email fallback publish failed: {e}")
            return False


def get_publisher(prefer_email: bool = False):
    if prefer_email:
        return EmailFallbackPublisher()
    return SubstackPublisher()
