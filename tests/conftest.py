import pytest

from app import app as flask_app
from database import queries

EMAIL = "asha@example.com"
PASSWORD = "secret123"


@pytest.fixture
def app(tmp_path):
    """The app pointed at a fresh database file for each test."""
    flask_app.config.update(
        TESTING=True,
        DATABASE=str(tmp_path / "rupeeflow-test.db"),
        SECRET_KEY="test-secret",
        CSRF_ENABLED=False,
    )
    return flask_app


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def signup(client):
    """Create an account through the register form (which also signs it in)."""
    def _signup(name="Asha Verma", email=EMAIL, password=PASSWORD, salary="15000", other_income="10000"):
        return client.post("/register", data={
            "name": name, "email": email, "password": password,
            "salary": salary, "other_income": other_income,
        })
    return _signup


@pytest.fixture
def user(signup):
    """A signed-in user who registered with ₹15,000 salary + ₹10,000 parental support."""
    response = signup()
    assert response.status_code == 302, response.get_data(as_text=True)
    return {"email": EMAIL, "password": PASSWORD}


@pytest.fixture
def api(client):
    """Call the JSON API the page uses: api("POST", "/api/expenses", {...})."""
    def _api(method, url, payload=None):
        return client.open(url, method=method, json=payload)
    return _api


@pytest.fixture
def state(api):
    """The signed-in user's current state, as the page receives it."""
    def _state():
        response = api("GET", "/api/state")
        assert response.status_code == 200
        return response.get_json()
    return _state


@pytest.fixture
def read(app):
    """Run a database query outside a request: read(queries.get_plan, user_id)."""
    def _read(func, *args, **kwargs):
        with app.app_context():
            return func(*args, **kwargs)
    return _read


@pytest.fixture
def user_id(user, read):
    return read(queries.get_user_by_email, user["email"])["id"]
