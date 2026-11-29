class AppError(Exception):
    """Domain error that maps to a controlled HTTP response."""

    def __init__(self, message: str, status_code: int = 400, code: str = "bad_request"):
        self.message = message
        self.status_code = status_code
        self.code = code
        super().__init__(message)


class NotFoundError(AppError):
    def __init__(self, message: str = "El recurso no existe."):
        super().__init__(message, status_code=404, code="not_found")


class UnauthorizedError(AppError):
    def __init__(self, message: str = "Tu sesión expiró. Inicia sesión de nuevo."):
        super().__init__(message, status_code=401, code="unauthorized")


class ForbiddenError(AppError):
    def __init__(self, message: str = "No tienes permiso para esta acción."):
        super().__init__(message, status_code=403, code="forbidden")


class ConflictError(AppError):
    def __init__(self, message: str, code: str = "conflict"):
        super().__init__(message, status_code=409, code=code)
