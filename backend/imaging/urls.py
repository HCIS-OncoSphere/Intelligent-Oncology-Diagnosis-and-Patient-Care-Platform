from django.urls import re_path
from rest_framework.routers import SimpleRouter

from .views import DicomWebProxyView, StudyViewSet

router = SimpleRouter()
router.register("imaging/studies", StudyViewSet, basename="imaging-study")
urlpatterns = router.urls + [
    re_path(r"^imaging/dicom-web(?:/(?P<subpath>.*))?$", DicomWebProxyView.as_view(), name="dicomweb-proxy"),
]
