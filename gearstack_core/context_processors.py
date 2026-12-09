"""Template context processors."""

from django.conf import settings
from django.utils.functional import SimpleLazyObject


def _resolve_workspace(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return None
    return user.get_active_workspace()


def workspace(request):
    """Expose the active workspace and the free-plan limit to templates."""
    return {
        "current_workspace": SimpleLazyObject(lambda: _resolve_workspace(request)),
        "free_plan_limit": settings.FREE_PLAN_ITEM_LIMIT,
        "SOURCE_URL": settings.SOURCE_URL,
    }
