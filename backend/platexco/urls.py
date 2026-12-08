from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("annonces", views.AnnonceViewSet, basename="platexco-annonce")
router.register("echanges", views.EchangeViewSet, basename="platexco-echange")

urlpatterns = [
    path("moi/", views.MoiView.as_view(), name="platexco-moi"),
    path("photos/<uuid:photo_id>/", views.PhotoView.as_view(), name="platexco-photo"),
    path("contacts/", views.ContactsView.as_view(), name="platexco-contacts"),
    path("lieux-stockage/", views.LieuxStockageView.as_view(), name="platexco-lieux-stockage"),
    path("collectivites/", views.CollectivitesView.as_view(), name="platexco-collectivites"),
    path("referents/", views.ReferentsView.as_view(), name="platexco-referents"),
    path("recap/", views.RecapView.as_view(), name="platexco-recap"),
    path("recap/pdf/", views.RecapPdfView.as_view(), name="platexco-recap-pdf"),
    path("reseau/", views.ReseauView.as_view(), name="platexco-reseau"),
    path("entraide-crise/", views.EntraideCriseView.as_view(), name="platexco-entraide-crise"),
    path("", include(router.urls)),
]
