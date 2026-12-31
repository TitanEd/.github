"""Models of the shop."""

from django.db import models


class Order(models.Model):
    """What somebody ordered."""

    title = models.CharField(max_length=50)
    note = models.CharField(max_length=50, default="")  # no migration adds it
