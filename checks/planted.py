"""A file with mistakes, to try the robot."""

import subprocess


def show(name):
    """An unknown name, and a command an attacker could change."""
    subprocess.run(f"ls {name}", shell=True)
    return nmae
