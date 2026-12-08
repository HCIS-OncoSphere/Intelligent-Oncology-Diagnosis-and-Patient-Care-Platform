from rest_framework.routers import SimpleRouter

from .views import AIModelViewSet, MyReportViewSet, ReportViewSet

router = SimpleRouter()
router.register("cdss/models", AIModelViewSet, basename="ai-model")
router.register("cdss/reports", ReportViewSet, basename="ai-report")
router.register("cdss/my-reports", MyReportViewSet, basename="ai-my-report")
urlpatterns = router.urls
