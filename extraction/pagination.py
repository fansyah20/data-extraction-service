from rest_framework.pagination import LimitOffsetPagination


class StandardPagination(LimitOffsetPagination):
    """?limit=&offset= pagination; responses include count, next, previous, results."""

    default_limit = 50
    max_limit = 500
