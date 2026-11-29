"""
Clean helper utility module for documentation verification testing.
"""


def format_status_badge(service_name: str, is_active: bool = True) -> str:
    """
    Formats a markdown badge string representing the operational status of a service.

    Parameters:
        service_name: The display name of the target service.
        is_active: Boolean flag indicating if service is active.

    Returns:
        A formatted markdown string badge.
    """
    status_label = "ACTIVE" if is_active else "INACTIVE"
    return f"[{service_name}]: {status_label}"
