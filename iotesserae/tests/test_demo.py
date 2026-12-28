"""The demo switch asks every app for its share: this one has none to add, and says so once."""
from iosuite_shared import demo

from iotesserae import config


def test_the_demo_has_nothing_to_add_here(client):
    demo.switch(True)
    demo.at_start(config.APP)
    assert demo.seeded(config.APP)
    import iosuite_demo
    assert not iosuite_demo.seed(config.APP)  # once
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"name": "morgan", "password": demo.DEMO_PASSWORD}).status_code == 200
