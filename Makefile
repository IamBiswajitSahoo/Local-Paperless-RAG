.PHONY: push run-test test test-unit test-db-up test-db-down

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

test: test-db-up
	uv run pytest tests/ -v; ret=$$?; $(MAKE) test-db-down; exit $$ret

test-unit:
	uv run pytest tests/ -v --ignore=tests/test_index_tools.py

test-db-up:
	docker compose -f docker-compose.test.yml up -d --wait

test-db-down:
	docker compose -f docker-compose.test.yml down -v

push:
	docker compose build && \
	docker tag paperlessrag-pipelines iambiswajit/paperless-rag:latest && \
	docker push iambiswajit/paperless-rag:latest
