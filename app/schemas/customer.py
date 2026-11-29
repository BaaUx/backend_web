from pydantic import BaseModel, EmailStr, Field, ConfigDict

from app.core.security import verify_password


class CustomerRegisterRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=2, max_length=180)
    phone: str | None = Field(default=None, max_length=10)
    address: str | None = Field(default=None, max_length=250)
    city: str | None = Field(default=None, max_length=100)


class CustomerProfileUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    full_name: str = Field(min_length=2, max_length=180)
    phone: str | None = Field(default=None, max_length=10)
    address: str | None = Field(default=None, max_length=250)
    city: str | None = Field(default=None, max_length=100)


class CustomerLoginRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=1, max_length=72)


class CustomerOut(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: int
    email: EmailStr
    full_name: str
    phone: str | None = None
    address: str | None = None
    city: str | None = None


class CustomerTokenResponse(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    access_token: str
    token_type: str = "bearer"
    customer: CustomerOut