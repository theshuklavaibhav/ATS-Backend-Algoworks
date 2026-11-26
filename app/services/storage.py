from abc import ABC, abstractmethod

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import StoredFile


class Storage(ABC):
    @abstractmethod
    async def save(
        self,
        storage_key: str,
        filename: str,
        content_type: str,
        data: bytes,
    ) -> str:
        """Persist file bytes and return a storage URI."""

    @abstractmethod
    async def get(self, storage_key: str) -> bytes | None:
        """Retrieve file bytes by storage key."""

    @abstractmethod
    async def delete(self, storage_key: str) -> None:
        """Remove stored file bytes."""


class DatabaseStorage(Storage):
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def save(
        self,
        storage_key: str,
        filename: str,
        content_type: str,
        data: bytes,
    ) -> str:
        record = StoredFile(
            storage_key=storage_key,
            filename=filename,
            content_type=content_type,
            size_bytes=len(data),
            data=data,
        )
        self._db.add(record)
        await self._db.flush()
        return f"db://{storage_key}"

    async def get(self, storage_key: str) -> bytes | None:
        return await self._db.scalar(
            select(StoredFile.data).where(StoredFile.storage_key == storage_key)
        )

    async def delete(self, storage_key: str) -> None:
        await self._db.execute(delete(StoredFile).where(StoredFile.storage_key == storage_key))
        await self._db.flush()