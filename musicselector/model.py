"""Пакет Model."""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class User:
    id: int = 0
    name: str = ""
    email: str = ""
    registeredAt: Optional[datetime] = None


@dataclass
class Tag:
    id: int = 0
    name: str = ""
    category: str = ""


@dataclass
class RequestTag:
    tag: Tag
    weight: float = 1.0
    id: int = 0


@dataclass
class TrackTag:
    tag: Tag
    weight: float = 1.0
    id: int = 0


@dataclass
class Artist:
    id: int = 0
    name: str = ""
    country: str = ""


@dataclass
class Track:
    title: str
    artist: Artist
    tags: list = field(default_factory=list)  # композиция TrackTag
    id: int = 0
    duration: int = 0
    year: Optional[int] = None
    tempo: Optional[int] = None
    externalId: str = ""


@dataclass
class Recommendation:
    track: Track
    position: int = 0
    score: float = 0.0
    id: int = 0
    rating: Optional[int] = None


@dataclass
class Request:
    text: str = ""
    id: int = 0
    createdAt: Optional[datetime] = None
    tracksCount: int = 5
    tags: list = field(default_factory=list)             # композиция RequestTag
    recommendations: list = field(default_factory=list)  # агрегация Recommendation
    clarified: bool = False


@dataclass
class SelectionContext:
    user: User
    request: Optional[Request] = None
    tags: list = field(default_factory=list)
    recommendations: list = field(default_factory=list)
    currentStage: int = 0
