"""A small package with one mistake for each check. The job "platform" of this repository expects all of them."""

from setuptools import setup

setup(
    name="shop",
    version="1.0",
    packages=["shop"],
    entry_points={"lms.djangoapp": ["shop = shop.apps:ShopConfig"]},
)
