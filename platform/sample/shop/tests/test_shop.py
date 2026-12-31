"""Tests of the shop; one is wrong."""

import requests
from django.test import TestCase

from shop.models import Order
from shop.views import titles


class ShopTests(TestCase):
    """Tests of the shop."""

    def test_titles(self):
        Order.objects.bulk_create(Order(title=str(number)) for number in range(5))
        self.assertEqual(titles(), ["0", "1", "2", "3", "4"])

    def test_wrong(self):
        self.assertEqual(titles(), ["none"])

    def test_no_network(self):
        with self.assertRaises(requests.ConnectionError):
            requests.get("https://example.com", timeout=5)
