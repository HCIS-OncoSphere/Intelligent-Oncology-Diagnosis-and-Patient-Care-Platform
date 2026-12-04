from .models import AuditLog


class AuditMiddleware:
    """Logs every successful write (POST/PUT/PATCH/DELETE) to /api/ with the acting user."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if (
            request.path.startswith("/api/")
            and request.method in ("POST", "PUT", "PATCH", "DELETE")
            and response.status_code < 400
            and not request.path.startswith("/api/auth/login")
            and not request.path.startswith("/api/auth/refresh")
        ):
            user_id = None
            req_user = getattr(request, "user", None)
            if req_user and req_user.is_authenticated:
                user_id = req_user.pk
            else:
                auth = request.META.get("HTTP_AUTHORIZATION", "")
                if auth.startswith("Bearer "):
                    try:
                        from rest_framework_simplejwt.authentication import JWTAuthentication
                        from rest_framework_simplejwt.settings import api_settings

                        token = JWTAuthentication().get_validated_token(auth[7:].encode())
                        user_id = token.get(api_settings.USER_ID_CLAIM)
                    except Exception:
                        pass

            AuditLog.objects.create(
                user_id=user_id,
                action=request.method,
                path=request.path[:255],
                status_code=response.status_code,
                ip_address=request.META.get("REMOTE_ADDR", ""),
            )
        return response
