.PHONY: test test-container test-all

DOCKER_COMPOSE ?= docker compose

test: test-container

test-container:
	$(DOCKER_COMPOSE) exec api pytest tests/unit -q

test-all:
	$(DOCKER_COMPOSE) exec api pytest tests
