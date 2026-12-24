#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys


def main() -> None:
    """Run Django management commands using this project's settings module."""
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backendcore.settings")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
