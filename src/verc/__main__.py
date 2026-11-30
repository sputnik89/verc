"""Support python -m verc using the same CLI as the installed verc command."""

from .cli import main


if __name__ == "__main__":
    raise SystemExit(main())
