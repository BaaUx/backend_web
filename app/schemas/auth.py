from pydantic import BaseModel, EmailStr, Field, field_validator, ConfigDict

from app.schemas.business import BusinessOut


class RegisterRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=2, max_length=180)
    business_name: str = Field(min_length=2, max_length=150)
    category: str = Field(default="Frutería", max_length=60)
    colony: str = Field(default="Centro", min_length=2, max_length=100)
    phone: str | None = Field(default=None, max_length=10)

    @field_validator("password")
    @classmethod
    def password_strength(cls, value: str) -> str:
        if value.isdigit() or value.isalpha():
            raise ValueError("La contraseña debe combinar letras y números.")
        return value


class LoginRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=1, max_length=72)


class UserOut(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: int
    email: EmailStr
    full_name: str


class TokenResponse(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    access_token: str
    token_type: str = "bearer"
    user: UserOut
    business: BusinessOut


class MeResponse(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    user: UserOut
    business: BusinessOut
