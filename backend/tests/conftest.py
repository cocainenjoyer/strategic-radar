import pytest

from app.layer3_graph.neo4j_client import neo4j_client


@pytest.fixture
async def neo4j_available() -> bool:
    """Skip интеграционных тестов, если Neo4j не поднят."""
    try:
        await neo4j_client.verify_connectivity()
    except Exception:
        pytest.skip("Neo4j недоступен — подними docker-compose up -d neo4j")
    return True
