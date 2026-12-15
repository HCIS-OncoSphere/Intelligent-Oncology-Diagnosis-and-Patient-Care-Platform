from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import (
    DicomWebProxyView,
    DicomWebRootView,
    OrthancAutoSyncView,
    OrthancLinkView,
    OrthancStudiesView,
    OrthancStudyDeleteView,
    OrthancUploadView,
    StudyViewSet,
)

router = SimpleRouter()
router.register("imaging/studies", StudyViewSet, basename="imaging-study")
urlpatterns = router.urls + [
    path("imaging/orthanc-studies/", OrthancStudiesView.as_view(), name="orthanc-studies"),
    path("imaging/orthanc-studies/link/", OrthancLinkView.as_view(), name="orthanc-studies-link"),
    path("imaging/orthanc-studies/auto-sync/", OrthancAutoSyncView.as_view(), name="orthanc-studies-auto-sync"),
    path("imaging/orthanc-studies/upload/", OrthancUploadView.as_view(), name="orthanc-studies-upload"),
    path("imaging/orthanc-studies/<str:orthanc_id>/", OrthancStudyDeleteView.as_view(), name="orthanc-studies-delete"),
    path("imaging/dicom-web/<path:subpath>", DicomWebProxyView.as_view(), name="dicomweb-proxy"),
    path("imaging/dicom-web", DicomWebRootView.as_view(), name="dicomweb-root"),
    path("imaging/dicom-web/", DicomWebRootView.as_view()),
]
