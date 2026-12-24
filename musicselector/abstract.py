"""Пакет Abstract."""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional


@dataclass
class Event:
    """Событие от интерфейса сервиса: запрос на подбор или оценка подборки."""
    type: str  # "request" | "rating"
    userId: int
    text: str = ""
    requestId: int = 0
    rating: int = 0
    clarified: bool = False
    context: Optional[object] = None


class IAiProvider(ABC):
    @abstractmethod
    def ExtractTags(self, text): ...


class ICatalogProvider(ABC):
    @abstractmethod
    def FindTracks(self, tags, count): ...

    @abstractmethod
    def GetTags(self): ...

    @abstractmethod
    def SaveRequest(self, request): ...

    @abstractmethod
    def SaveRating(self, recommendationId, rating): ...

    @abstractmethod
    def AddTrack(self, track): ...


class IMessageController(ABC):
    @abstractmethod
    def SendMessage(self, userId, text): ...

    @abstractmethod
    def Poll(self): ...


class ISelectionStage(ABC):
    @abstractmethod
    def Execute(self, context): ...

    @abstractmethod
    def IsCompleted(self, context): ...


class ISelectionTask(ABC):
    @abstractmethod
    def Iteration(self, event): ...
