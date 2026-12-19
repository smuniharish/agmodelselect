"""Built-in metadata stores checked against the extend skill's store contract.

SQLite always runs. PostgreSQL and Redis run when their extra is installed and
``AGMODELSELECT_TEST_POSTGRES_URL`` or ``AGMODELSELECT_TEST_REDIS_URL`` points
at a disposable server; each test uses its own table or key namespace.
"""

import hashlib
import os
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError
from store_contract import PROMISES, StoreFactory, check_promise

from agmodelselect import (
    AGModelSelectError,
    Category,
    ErrorCode,
    InMemoryMetadataStore,
    Lifecycle,
    MetadataStore,
    ModelDescriptor,
    ModelGetRequest,
    ModelKey,
    ModelRecord,
    StorageWriteRequest,
    StoredModel,
)
from agmodelselect.stores.sqlite import SQLiteMetadataStore, SQLiteStoreConfig

POSTGRES_URL = os.environ.get("AGMODELSELECT_TEST_POSTGRES_URL")
REDIS_URL = os.environ.get("AGMODELSELECT_TEST_REDIS_URL")
BACKENDS = ("memory", "sqlite", "postgres", "redis")
KEY = ModelKey(id="store-model")


def _name(location: Path) -> str:
    return "agms_" + hashlib.sha256(str(location).encode()).hexdigest()[:16]


@pytest.fixture
def memory_factory() -> StoreFactory:
    stores: dict[Path, InMemoryMetadataStore] = {}
    return lambda location: stores.setdefault(location, InMemoryMetadataStore())


@pytest.fixture
def sqlite_factory() -> StoreFactory:
    return lambda location: SQLiteMetadataStore(
        SQLiteStoreConfig(path=location / "registry.sqlite3")
    )


@pytest.fixture
def postgres_factory() -> Iterator[StoreFactory]:
    if POSTGRES_URL is None:
        pytest.skip("AGMODELSELECT_TEST_POSTGRES_URL is not set")
    postgres = pytest.importorskip("agmodelselect.stores.postgres")
    psycopg = pytest.importorskip("psycopg")
    url = POSTGRES_URL
    tables: set[str] = set()

    def create(location: Path) -> MetadataStore:
        tables.add(_name(location))
        config = postgres.PostgresStoreConfig(
            conninfo=SecretStr(url), table=_name(location), max_connections=8
        )
        return postgres.PostgresMetadataStore(config)

    yield create
    with psycopg.connect(url, autocommit=True) as connection:
        for table in tables:
            drop = psycopg.sql.SQL("DROP TABLE IF EXISTS {}")
            connection.execute(drop.format(psycopg.sql.Identifier(table)))


@pytest.fixture
def redis_factory() -> Iterator[StoreFactory]:
    if REDIS_URL is None:
        pytest.skip("AGMODELSELECT_TEST_REDIS_URL is not set")
    store = pytest.importorskip("agmodelselect.stores.redis")
    redis = pytest.importorskip("redis")
    url = REDIS_URL
    namespaces: set[str] = set()

    def create(location: Path) -> MetadataStore:
        namespaces.add(_name(location))
        config = store.RedisStoreConfig(url=SecretStr(url), namespace=_name(location))
        return store.RedisMetadataStore(config)

    yield create
    with redis.Redis.from_url(url) as client:
        for namespace in namespaces:
            client.delete(f"{{{namespace}}}:records", f"{{{namespace}}}:revisions")


@pytest.fixture(params=BACKENDS)
def factory(request: pytest.FixtureRequest) -> StoreFactory:
    return request.getfixturevalue(f"{request.param}_factory")


@pytest.mark.parametrize("promise", PROMISES, ids=lambda promise: promise.__name__)
def test_builtin_stores_keep_every_contract_promise(
    promise: Callable[[StoreFactory, Path], None], factory: StoreFactory, tmp_path: Path
) -> None:
    check_promise(promise, factory, tmp_path)


def _stored(revision: str) -> StoredModel:
    descriptor = ModelDescriptor(key=KEY, name="Store", category=Category.LANGUAGE)
    return StoredModel(
        model=ModelRecord(descriptor=descriptor, lifecycle=Lifecycle.REGISTERED),
        revision=revision,
    )


def test_unconditional_delete_only_succeeds_when_absent(
    factory: StoreFactory, tmp_path: Path
) -> None:
    with factory(tmp_path) as store:
        store.write(StorageWriteRequest(key=KEY))
        store.write(StorageWriteRequest(key=KEY, replacement=_stored("r1")))
        with pytest.raises(AGModelSelectError) as conflict:
            store.write(StorageWriteRequest(key=KEY))
        assert conflict.value.info.code == ErrorCode.CONFLICT
        assert store.read(ModelGetRequest(key=KEY)) == _stored("r1")


def test_write_requests_reject_a_replacement_for_another_key() -> None:
    with pytest.raises(ValidationError, match="replacement descriptor key"):
        StorageWriteRequest(key=ModelKey(id="other"), replacement=_stored("r1"))


def test_store_base_class_requires_every_operation() -> None:
    class ReadOnly(MetadataStore):
        def read(self, request: ModelGetRequest, /) -> StoredModel | None:
            return None

    with pytest.raises(TypeError, match="abstract"):
        ReadOnly()  # pyrefly: ignore[bad-instantiation]


def test_sqlite_store_closes_with_its_context(tmp_path: Path) -> None:
    config = SQLiteStoreConfig(path=tmp_path / "registry.sqlite3")
    with SQLiteMetadataStore(config) as store:
        assert store.read(ModelGetRequest(key=KEY)) is None
    with pytest.raises(sqlite3.ProgrammingError):
        store.read(ModelGetRequest(key=KEY))


def test_sqlite_store_rejects_a_file_that_is_not_a_database(tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_bytes(b"not a database" * 100)
    with pytest.raises(sqlite3.DatabaseError):
        SQLiteMetadataStore(SQLiteStoreConfig(path=path))


@pytest.mark.parametrize("table", ["", "1table", "models; DROP TABLE x", "a" * 64])
def test_store_configs_reject_unsafe_table_names(tmp_path: Path, table: str) -> None:
    with pytest.raises(ValidationError):
        SQLiteStoreConfig(path=tmp_path / "registry.sqlite3", table=table)


def test_postgres_store_hides_connection_details_when_unreachable() -> None:
    postgres = pytest.importorskip("agmodelselect.stores.postgres")
    config = postgres.PostgresStoreConfig(
        conninfo=SecretStr("postgresql://agms:credential-secret@127.0.0.1:1/agms"), timeout=0.5
    )
    assert "credential-secret" not in repr(config)
    with pytest.raises(AGModelSelectError) as error:
        postgres.PostgresMetadataStore(config)
    assert error.value.info.code == ErrorCode.BACKEND_FAILURE
    assert error.value.info.message == "PostgreSQL metadata store is unreachable"
    assert error.value.__cause__ is None


def test_redis_store_hides_connection_details_when_unreachable() -> None:
    store = pytest.importorskip("agmodelselect.stores.redis")
    config = store.RedisStoreConfig(
        url=SecretStr("redis://:credential-secret@127.0.0.1:1/0"), timeout=0.5
    )
    assert "credential-secret" not in repr(config)
    with pytest.raises(AGModelSelectError) as error:
        store.RedisMetadataStore(config)
    assert error.value.info.code == ErrorCode.BACKEND_FAILURE
    assert error.value.info.message == "Redis metadata store is unreachable"
    assert error.value.__cause__ is None
