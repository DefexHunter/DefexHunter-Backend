from pydantic import BaseModel, EmailStr


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class SignupRequest(BaseModel):
    email: EmailStr
    password: str
    first_name: str
    last_name: str


class OTPVerifyRequest(BaseModel):
    email: EmailStr
    otp: str


class OTPSentResponse(BaseModel):
    detail: str
    email: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: str


class AuthMessage(BaseModel):
    detail: str


class AccessTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


