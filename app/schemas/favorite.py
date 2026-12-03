from pydantic import BaseModel, ConfigDict


class FavoriteToggleOut(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    public_id: str
    favorited: bool


class FavoriteListOut(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    items: list[str]
