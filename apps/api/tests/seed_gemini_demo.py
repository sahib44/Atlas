"""Load fictional Short Film and Business Venture nominees into the isolated demo only."""
import os

from mist.db import engine

if (engine.url.database != "mist_gemini_demo" or os.getenv("MIST_GEMINI_DISPOSABLE") != "1"
        or os.getenv("MIST_ACCOUNT_MODE") != "sandbox"):
    raise SystemExit("This fixture only runs in the disposable Gemini demo.")

from fastapi.testclient import TestClient
from mist.main import app
from test_recruitment import competition, login, review, submit
with TestClient(app, headers={"X-MIST-Request": "1"}) as client:
    login(client, "chair")
    film = competition(client, "Short Film")
    for name, address in (("Sam Sample", "sam-demo@example.org"), ("Jo Sample", "jo-demo@example.org")):
        review(client, submit(client, film, name=name, address=address))
    venture = competition(client, "Business Venture")
    review(client, submit(client, venture, name="Rae Sample", address="rae-demo@example.org"))
