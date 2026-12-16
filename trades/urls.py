
from django.urls import path

from .views import (
    TradeListCreateView,
    TradeDetailView,
    ExnessCSVPreviewView,
    ExnessCSVImportView,
)

urlpatterns = [
    path(
        "",
        TradeListCreateView.as_view(),
        name="trade-list-create",
    ),

    path(
        "<int:pk>/",
        TradeDetailView.as_view(),
        name="trade-detail",
    ),

    path(
        "import/preview/",
        ExnessCSVPreviewView.as_view(),
        name="trade-import-preview",
    ),

    path(
        "import/",
        ExnessCSVImportView.as_view(),
        name="trade-import",
    ),
]
