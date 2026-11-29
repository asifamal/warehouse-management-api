from django.urls import path

from warehouse.views import (
    DashboardHistoryView,
    DashboardView,
    LoadPalletView,
    ShuttleStatusView,
    UnloadPalletView,
    WarehouseMapView,
)


urlpatterns = [
    path("map/", WarehouseMapView.as_view(), name="warehouse_map"),
    path("shuttle/", ShuttleStatusView.as_view(), name="warehouse_shuttle"),
    path("dashboard/", DashboardView.as_view(), name="warehouse_dashboard"),
    path(
        "dashboard/history/",
        DashboardHistoryView.as_view(),
        name="warehouse_dashboard_history",
    ),
    path("pallets/load/", LoadPalletView.as_view(), name="warehouse_load"),
    path("pallets/unload/", UnloadPalletView.as_view(), name="warehouse_unload"),
]
