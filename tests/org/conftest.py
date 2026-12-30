import pytest


@pytest.fixture
def admin_client(staff_client, admin_user):
    return staff_client(admin_user)


@pytest.fixture
def hr_client(staff_client, hr_user):
    return staff_client(hr_user)


@pytest.fixture
def media_root(tmp_path, settings):
    settings.MEDIA_ROOT = str(tmp_path)
    settings.STORAGE_BACKEND = "local"
    return tmp_path


@pytest.fixture
def org():
    from apps.org.models import OrgSettings

    return OrgSettings.get_solo()


@pytest.fixture(autouse=True)
def _master_key(settings):
    import base64

    settings.PRAMANIX_MASTER_KEY = base64.b64encode(b"k" * 32).decode()
