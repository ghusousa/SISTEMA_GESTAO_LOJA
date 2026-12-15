from pydantic import BaseModel, EmailStr, Field

from app.modules.usuarios.schemas import UsuarioOut


class LoginIn(BaseModel):
    email: EmailStr
    senha: str = Field(min_length=1, max_length=72)


class RefreshIn(BaseModel):
    refresh_token: str


class TokenOut(BaseModel):
    access_token: str
    #: Só para o app do celular, que o guarda no cofre do sistema. No navegador ele viaja
    #: no cookie httpOnly e NÃO sai no JSON: JSON o JavaScript lê, e um XSS levaria a
    #: sessão de 30 dias junto com a de 30 minutos.
    refresh_token: str | None = None
    token_type: str = "bearer"
    expires_in: int  # segundos de validade do access token
    usuario: UsuarioOut
