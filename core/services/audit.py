from typing import Any, Optional, Dict
from core.models import AuditLog


def log(user: Any, action: str, obj: Any, changes: Optional[Dict[str, Any]] = None) -> AuditLog:
    """
    Log an event or record change into the immutable AuditLog.
    Rule 7: Every edit is written to AuditLog with user and time.

    Args:
        user: The authenticated User initiating the action, or None for system events.
        action: High-level action identifier (e.g. 'CREATE', 'UPDATE', 'APPROVE', 'DISPATCH').
        obj: The model instance or string identifier being audited.
        changes: A dict describing field changes, diffs, or metadata.

    Returns:
        The newly created, immutable AuditLog instance.
    """
    if hasattr(obj, '__class__') and hasattr(obj, 'pk'):
        model_name = obj.__class__.__name__
        object_id = str(obj.pk)
    elif isinstance(obj, tuple) and len(obj) == 2:
        model_name = str(obj[0])
        object_id = str(obj[1])
    else:
        model_name = getattr(obj, '__name__', str(type(obj).__name__))
        object_id = str(getattr(obj, 'id', ''))

    if changes is None:
        changes = {}

    return AuditLog.objects.create(
        user=user if getattr(user, 'is_authenticated', False) else None,
        action=action.upper(),
        model_name=model_name,
        object_id=object_id,
        changes=changes
    )
