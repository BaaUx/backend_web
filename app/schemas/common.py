from typing import Generic, TypeVar

from pydantic import BaseModel, Field, ConfigDict

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    pages: int = Field(ge=0)


class Message(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    message: str
