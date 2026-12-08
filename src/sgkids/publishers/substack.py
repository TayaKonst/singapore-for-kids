import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime
from sgkids.config import settings

logger = logging.getLogger(__name__)


class SubstackPublisher:
    """Primary publisher using python-substack.

    ``publish`` returns the public URL of the new post, or None on failure.
    """

    def publish(self, title: str, body: str, dry_run: bool = False) -> str | None:
        if dry_run:
            print(f"\n--- DRY RUN: Substack post ---")
            print(f"Title: {title}")
            print(f"Body:\n{body}\n")
            return "(dry run)"
        try:
            from substack import Api
            from substack.post import Post

            auth = (
                {"cookies_string": settings.substack_cookies}
                if settings.substack_cookies
                else {"email": settings.substack_email, "password": settings.substack_password}
            )
            api = Api(publication_url=settings.substack_publication_url, **auth)
            post = Post(
                title=title,
                subtitle="Your weekly roundup of Singapore family activities",
                user_id=api.get_user_id(),
            )
            post.from_markdown(body)
            draft = api.post_draft(post.get_draft())
            api.prepublish_draft(draft["id"])
            published = api.publish_draft(draft["id"], send=True)
            url = (published or {}).get("canonical_url") or ""
            if not url:
                slug = (published or {}).get("slug") or draft.get("slug") or ""
                base = settings.substack_publication_url.rstrip("/")
                url = f"{base}/p/{slug}" if slug else base
            logger.info(f"Published Substack post {draft['id']}: {url}")
            return url
        except Exception as e:
            logger.error(f"Substack API publish failed: {e}")
            return None


class EmailFallbackPublisher:
    """Fallback: email-to-publish via Substack's email address."""

    def publish(self, title: str, body: str, dry_run: bool = False) -> str | None:
        """Returns the publication URL on success (exact post URL is unknown), None on failure."""
        if dry_run:
            print(f"\n--- DRY RUN: Email-to-Substack ---")
            print(f"To: post@substack.com")
            print(f"Subject: {title}")
            print(f"Body:\n{body[:200]}...\n")
            return "(dry run)"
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
            return settings.substack_publication_url or "(sent by email)"
        except Exception as e:
            logger.error(f"Email fallback publish failed: {e}")
            return None


def get_publisher(prefer_email: bool = False):
    if prefer_email:
        return EmailFallbackPublisher()
    return SubstackPublisher()
