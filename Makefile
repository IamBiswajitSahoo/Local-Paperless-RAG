.PHONY: push run-test rebuild-index test test-unit test-db-up test-db-down \
	build-ocr push-ocr build-liteparse push-liteparse build-paddleocr push-paddleocr \
	build-services push-services

run-test:
ifndef q
	$(error Usage: make run-test q="your question here" [reset=1])
endif
ifdef reset
	docker rm -f rag-postgres 2>/dev/null; \
	docker run -d --name rag-postgres \
		-e POSTGRES_USER=rag -e POSTGRES_PASSWORD=secret -e POSTGRES_DB=ragdb \
		-p 5432:5432 pgvector/pgvector:pg16 && sleep 2
else
	@docker start rag-postgres 2>/dev/null || \
		(docker run -d --name rag-postgres \
			-e POSTGRES_USER=rag -e POSTGRES_PASSWORD=secret -e POSTGRES_DB=ragdb \
			-p 5432:5432 pgvector/pgvector:pg16 && sleep 2)
endif
	uv run python scripts/run_migrations.py
	uv run python scripts/test_agent.py "$(q)"

rebuild-index:
	@docker start rag-postgres 2>/dev/null || \
		(docker run -d --name rag-postgres \
			-e POSTGRES_USER=rag -e POSTGRES_PASSWORD=secret -e POSTGRES_DB=ragdb \
			-p 5432:5432 pgvector/pgvector:pg16 && sleep 2)
	uv run python scripts/rebuild_index.py

test: test-db-up
	uv run pytest tests/ -v; ret=$$?; $(MAKE) test-db-down; exit $$ret

test-unit:
	uv run pytest tests/ -v --ignore=tests/test_index_tools.py

test-db-up:
	docker compose -f docker-compose.test.yml up -d --wait

test-db-down:
	docker compose -f docker-compose.test.yml down -v

REGISTRY := iambiswajit
PLATFORM := linux/amd64

push:
	docker buildx build --platform $(PLATFORM) -t $(REGISTRY)/paperless-rag:latest -f pipelines/Dockerfile --push .

build-paddleocr:
	docker buildx build --platform $(PLATFORM) -t $(REGISTRY)/liteparse-paddleocr:latest services/liteparse-paddleocr/

push-paddleocr:
	docker buildx build --platform $(PLATFORM) -t $(REGISTRY)/liteparse-paddleocr:latest --push services/liteparse-paddleocr/

build-liteparse:
	docker buildx build --platform $(PLATFORM) -t $(REGISTRY)/liteparse:latest services/liteparse/

push-liteparse:
	docker buildx build --platform $(PLATFORM) -t $(REGISTRY)/liteparse:latest --push services/liteparse/

build-ocr: build-paddleocr build-liteparse

push-ocr: push-paddleocr push-liteparse

build-services: build-ocr
	docker buildx build --platform $(PLATFORM) -t $(REGISTRY)/paperless-rag:latest -f pipelines/Dockerfile .

push-services: push-ocr push
