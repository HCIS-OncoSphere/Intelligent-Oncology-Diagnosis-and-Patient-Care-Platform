from rest_framework.routers import SimpleRouter

from .views import AIModelViewSet, ReportViewSet

router = SimpleRouter()
router.register("cdss/models", AIModelViewSet, basename="ai-model")
router.register("cdss/reports", ReportViewSet, basename="ai-report")
urlpatterns = router.urls
