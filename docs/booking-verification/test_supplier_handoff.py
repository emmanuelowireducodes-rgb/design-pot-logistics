"""Exercise one real delivery through three independent HTTP login sessions."""

import os
import re
from pathlib import Path
from decimal import Decimal
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.urls import reverse

from operations import price_cards
from operations.models import (
    Delivery,
    OperationalZone,
    Organization,
    ProofOfDelivery,
    Quote,
    Resource,
    StatusEvent,
    User,
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class BrowserSession:
    """Loopback HTTP with the same session cookies and CSRF tokens as a browser."""

    def __init__(self, base):
        self.base = base
        self.cookies = CookieJar()
        self.opener = build_opener(NoRedirect(), HTTPCookieProcessor(self.cookies))

    def visit(self, path, data=None):
        assert path.startswith("/") and not path.startswith("//")
        url = self.base + path
        headers = {}
        body = None
        if data is not None:
            csrf = next(cookie.value for cookie in self.cookies if cookie.name == "csrftoken")
            body = urlencode({**data, "csrfmiddlewaretoken": csrf}).encode()
            headers = {"Referer": url, "Content-Type": "application/x-www-form-urlencoded"}
        req = Request(url, data=body, headers=headers, method="GET" if body is None else "POST")
        try:
            response = self.opener.open(req, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            return response.status, response.headers, response.read().decode()

    def login(self, username, password):
        assert self.visit("/login/")[0] == 200
        status, headers, body = self.visit("/login/", {"username": username, "password": password})
        assert status == 302, body
        path = urlsplit(headers["Location"]).path
        if path == "/":
            status, headers, body = self.visit(path)
            assert status == 302, body
            path = urlsplit(headers["Location"]).path
        return path


def hidden(html, field):
    match = re.search(r'<input[^>]*name="' + re.escape(field) + r'"[^>]*value="([^"]+)"', html)
    assert match, "Expected generated form field: " + field
    return match.group(1)


class SupplierHandoffLiveTests(StaticLiveServerTestCase):
    def _fixture_teardown(self):
        # This suite contains one test and runs in its own Django invocation.
        # Immutable-history triggers intentionally reject Django's DELETE-based flush.
        # Keep them enabled; the runner drops only the disposable database file instead.
        path = Path(connection.settings_dict["NAME"]).resolve()
        expected = Path(os.environ["DPOT_PORTFOLIO_TMP"]).resolve() / "test.sqlite3"
        if connection.vendor != "sqlite" or path != expected:
            raise RuntimeError("Refusing to bypass flush outside the isolated test database")

    def test_customer_admin_rider_handoff_and_retry(self):
        password = "isolated-local-portfolio-test-only!"
        org = Organization.objects.create(name="Fictional Trade Desk")
        customer = User.objects.create_user("customer-fixture", password=password, role="client",
                                            organization=org)
        admin = User.objects.create_user("dispatch-fixture", password=password, role="admin")
        rider = User.objects.create_user("rider-fixture", password=password, role="rider")
        bike = Resource.objects.create(user=rider, vehicle_type="bike", vehicle_name="Demo Bike",
                                       registration="PORTFOLIO-FIXTURE", status="available")
        origin = OperationalZone.objects.create(name="Demo Pickup")
        destination = OperationalZone.objects.create(name="Demo Drop-off")
        card = price_cards.save_card(actor=admin, name="Local portfolio fixture")
        price_cards.save_route_price(
            actor=admin, card_id=card.pk, origin_id=origin.pk, destination_id=destination.pk,
            bike_price=Decimal("20.00"), car_price=Decimal("50.00"), service="standard",
            bidirectional=True, reason="Fictional fixed area rate",
        )

        buyer, dispatch, field = [BrowserSession(self.live_server_url) for _ in range(3)]
        self.assertEqual(buyer.login(customer.username, password), "/client/dashboard/")
        self.assertEqual(dispatch.login(admin.username, password), "/admin/dashboard/")
        self.assertEqual(field.login(rider.username, password), "/field/dashboard/")

        booking_url = reverse("booking")
        status, _, html = buyer.visit(booking_url)
        self.assertEqual(status, 200)
        valid = {
            "booking_key": hidden(html, "booking_key"), "revision": "0",
            "pickup_zone": origin.pk, "destination_zone": destination.pk,
            "pickup_address": "Fixture Warehouse", "destination_address": "Fixture Reception",
            "recipient_name": "Demo Recipient", "recipient_phone": "+233200000000",
            "package_description": "Fictional parcel", "vehicle_type": "bike",
            "service": "standard", "payment_method": "paid",
        }
        status, _, body = buyer.visit(booking_url, {**valid, "recipient_phone": "letters"})
        self.assertEqual(status, 200)  # HTML form re-render, not a silent redirect
        self.assertIn("Enter a valid phone number", body)
        self.assertEqual(Delivery.objects.count(), 0)
        self.assertEqual(Quote.objects.count(), 0)

        status, headers, _ = buyer.visit(booking_url, valid)
        self.assertEqual(status, 302)
        quote_url = headers["Location"]
        self.assertEqual(buyer.visit(booking_url, valid)[1]["Location"], quote_url)
        self.assertEqual(Delivery.objects.count(), 1)
        self.assertEqual(Quote.objects.count(), 1)
        self.assertIn("GHS 20.00", buyer.visit(quote_url)[2])
        status, headers, _ = buyer.visit(quote_url, {})
        self.assertEqual(status, 302)
        detail_url = headers["Location"]
        delivery = Delivery.objects.get()
        self.assertEqual(detail_url, reverse("delivery-detail", args=[delivery.pk]))
        self.assertEqual(delivery.status, "assigned")
        self.assertEqual(delivery.assignments.count(), 1)
        self.assertEqual(delivery.assignments.get().resource, bike)
        ref = delivery.reference
        self.assertTrue(ref)
        self.assertIn(ref, dispatch.visit("/admin/deliveries/?status=assigned")[2])
        self.assertIn(ref, field.visit("/field/dashboard/")[2])

        for before, target in (("assigned", "to_pickup"), ("to_pickup", "picked_up"),
                               ("picked_up", "in_transit")):
            action = reverse("status-action", args=[delivery.pk, target])
            status, _, html = field.visit(action)
            self.assertEqual(status, 200)
            data = {"request_key": hidden(html, "request_key"), "expected_status": before,
                    "target": target}
            self.assertEqual(field.visit(action, data)[0], 302)
            if target == "to_pickup":
                self.assertEqual(field.visit(action, data)[0], 302)
                self.assertEqual(StatusEvent.objects.filter(delivery=delivery, status=target).count(), 1)

        completion = reverse("complete-delivery", args=[delivery.pk])
        status, _, html = field.visit(completion)
        self.assertEqual(status, 200)
        key = hidden(html, "request_key")
        status, _, body = field.visit(completion, {"request_key": key, "recipient_name": ""})
        self.assertEqual(status, 200)
        self.assertIn("Enter the name of the person who received the package", body)
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, "in_transit")
        self.assertFalse(ProofOfDelivery.objects.filter(delivery=delivery).exists())
        self.assertEqual(field.visit(completion, {"request_key": key, "recipient_name": "Demo Receiver",
                                                  "note": "Fictional reception handoff"})[0], 302)
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, "delivered")
        self.assertEqual(ProofOfDelivery.objects.get(delivery=delivery).recipient_name, "Demo Receiver")
        for session in (buyer, dispatch, field):
            status, _, body = session.visit(detail_url)
            self.assertEqual(status, 200)
            self.assertIn(ref, body)
            self.assertIn("Delivered", body)
            self.assertIn("Demo Receiver", body)

        print(
            "Verified: customer/admin/rider saw one delivery; invalid phone and blank recipient "
            "left no unintended state; repeated booking and status update remained single writes."
        )
