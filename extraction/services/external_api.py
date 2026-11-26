"""Client for the third-party API (HubSpot CRM contacts).

This is the only module that knows about the external service. To extract from a
different provider, change the base URL / path / field mapping here.
"""
import logging
import time

import requests
from django.conf import settings

from extraction.exceptions import ExternalServiceError, InvalidTokenError

logger = logging.getLogger(__name__)

MAX_PAGE_SIZE = 100  # HubSpot's upper limit per request
MAX_BACKOFF_SECONDS = 30


class HubSpotClient:
    contacts_path = "/crm/v3/objects/contacts"

    def __init__(self):
        self.base_url = settings.EXTERNAL_API_BASE_URL.rstrip("/")
        self.timeout = settings.API_TIMEOUT
        self.page_size = min(settings.API_PAGE_SIZE, MAX_PAGE_SIZE)
        self.max_retries = settings.MAX_RETRIES

    def verify_token(self, token):
        """Raise InvalidTokenError / ExternalServiceError if the token cannot be used."""
        self._get(token, {"limit": 1})

    def iter_contacts(self, token):
        """Yield lists of normalized contacts, one list per page."""
        after = None
        while True:
            params = {"limit": self.page_size, "properties": "email,firstname,lastname"}
            if after:
                params["after"] = after
            payload = self._get(token, params)
            yield [self._normalize(item) for item in payload.get("results", [])]
            after = (payload.get("paging") or {}).get("next", {}).get("after")
            if not after:
                return

    @staticmethod
    def _normalize(item):
        props = item.get("properties") or {}
        return {
            "id_from_service": str(item["id"]),
            "email": props.get("email") or "",
            "first_name": props.get("firstname") or "",
            "last_name": props.get("lastname") or "",
        }

    def _get(self, token, params):
        url = self.base_url + self.contacts_path
        headers = {"Authorization": f"Bearer {token}"}
        for attempt in range(self.max_retries + 1):
            last_attempt = attempt == self.max_retries
            try:
                response = requests.get(url, headers=headers, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                if last_attempt:
                    raise ExternalServiceError(f"Could not reach the external API: {exc}") from exc
                self._wait(attempt, None, f"network error: {exc}")
                continue

            if response.status_code in (401, 403):
                raise InvalidTokenError()
            if response.status_code == 429 or response.status_code >= 500:
                if last_attempt:
                    raise ExternalServiceError(
                        f"The external API kept failing (HTTP {response.status_code}) after retries."
                    )
                self._wait(attempt, response.headers.get("Retry-After"), f"HTTP {response.status_code}")
                continue
            if not response.ok:
                raise ExternalServiceError(f"The external API rejected the request (HTTP {response.status_code}).")
            return response.json()

    @staticmethod
    def _wait(attempt, retry_after, reason):
        try:
            delay = float(retry_after) if retry_after is not None else 2**attempt
        except ValueError:
            delay = 2**attempt
        delay = min(delay, MAX_BACKOFF_SECONDS)
        logger.warning("External API call failed (%s). Retrying in %.1fs.", reason, delay)
        time.sleep(delay)
