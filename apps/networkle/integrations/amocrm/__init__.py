"""Встроенная интеграция AmoCRM."""

from apps.networkle.integrations.amocrm.connector import AmoCRMConnector
from apps.networkle.integrations.amocrm.service import AmoCRMIntegrationService

__all__ = ["AmoCRMConnector", "AmoCRMIntegrationService"]
