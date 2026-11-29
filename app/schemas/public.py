from pydantic import BaseModel, ConfigDict

from app.schemas.business import PublicBusinessOut
from app.schemas.offer import OfferPublic
from app.schemas.common import Page


class PublicBusinessPage(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    business: PublicBusinessOut
    offers: Page[OfferPublic]
