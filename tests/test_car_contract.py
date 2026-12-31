"""The car treats a reply without these fields as no reply, and would send the alert again and again."""

import pytest
from helpers import CANCEL, JOURNEY, PATH, START

RECEIPT = {"incident_id", "activation_state"}
STATUS = RECEIPT | {"version", "status_sequence", "assignment", "call", "unit"}


@pytest.mark.parametrize("route,body", [("/observations", JOURNEY), ("/decision", CANCEL)])
def test_every_reply_to_the_car_can_be_read(client, route, body):
    first = client.post("/incidents", json=START).json()
    assert first.keys() >= RECEIPT and first["incident_id"] == "D1"
    assert client.post(PATH + route, json=body).json().keys() >= RECEIPT
    assert client.get(PATH).json().keys() >= STATUS
