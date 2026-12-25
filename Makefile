.PHONY: install test lint validate build

install:
	uv sync

test:
	uv run pytest

lint:
	uv run ruff check .

build:
	uv run project-edge data build

validate:
	uv run project-edge data validate --strict
