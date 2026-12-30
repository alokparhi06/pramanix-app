from django.conf import settings
from django.db import connection
from django.utils import translation

from .i18n import language_name, org_language_policy


def pramanix(request):
    tenant = getattr(connection, "tenant", None)
    is_public = tenant is None or tenant.schema_name == "public"
    ctx = {
        "APP_VERSION": settings.APP_VERSION,
        "IS_PUBLIC": is_public,
        "TENANT": None if is_public else tenant,
        "LANG_BIDI": translation.get_language_bidi(),
        "LANG_CHOICES": [],
    }
    if not is_public:
        try:
            from apps.org.models import OrgSettings

            ctx["ORG"] = OrgSettings.get_cached()
            _, enabled = org_language_policy()
            ctx["LANG_CHOICES"] = [(c, language_name(c)) for c in enabled]
        except Exception:  # noqa: BLE001
            pass
    return ctx
