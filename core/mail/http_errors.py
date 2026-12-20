"""Единые ответы почтовых маршрутов и платформенных операций."""

from typing import NoReturn

from fastapi import HTTPException

from core.mail.exceptions import (
    MailBindingNotFoundError,
    MailConfigError,
    MailConnectionNotFoundError,
    MailDeleteDeniedError,
    MailError,
    MailFolderCreateError,
    MailMailboxNotFoundError,
    MailMessageNotFoundError,
    MailPermissionError,
    MailProvisionUnsupportedError,
    MailSecretMissingError,
    MailSystemConnectionReadOnlyError,
)


def raise_http_for_mail_error(error: Exception) -> NoReturn:
    if isinstance(error, (
        MailConnectionNotFoundError, MailBindingNotFoundError, MailMessageNotFoundError, MailMailboxNotFoundError,
    )):
        raise HTTPException(status_code=404, detail=str(error)) from error
    if isinstance(
        error,
        (
            MailSystemConnectionReadOnlyError,
            MailDeleteDeniedError,
            MailPermissionError,
        ),
    ):
        raise HTTPException(status_code=403, detail=str(error)) from error
    if isinstance(
        error,
        (
            MailConfigError,
            MailProvisionUnsupportedError,
            MailSecretMissingError,
            MailFolderCreateError,
            ValueError,
        ),
    ):
        raise HTTPException(status_code=400, detail=str(error)) from error
    if isinstance(error, MailError):
        raise HTTPException(status_code=502, detail=str(error)) from error
    raise error
