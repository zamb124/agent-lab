"""Live mail integration tests."""

from core.mail.models import MailboxInfo, MailboxSecret

type LiveMailbox = tuple[MailboxInfo, MailboxSecret]
