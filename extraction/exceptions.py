"""Domain errors. Each maps to an HTTP status through DRF's exception handler."""
from rest_framework import status
from rest_framework.exceptions import APIException


class InvalidTokenError(APIException):
    status_code = status.HTTP_401_UNAUTHORIZED
    default_detail = "The API token is invalid or does not have the required permissions."
    default_code = "invalid_token"


class ExternalServiceError(APIException):
    status_code = status.HTTP_502_BAD_GATEWAY
    default_detail = "The external service is unavailable or returned an error."
    default_code = "external_service_error"


class JobConflictError(APIException):
    """The job is in a state that does not allow the requested operation."""

    status_code = status.HTTP_409_CONFLICT
    default_detail = "The job is in a state that does not allow this operation."
    default_code = "job_conflict"
